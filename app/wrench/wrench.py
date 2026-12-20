"""Observe by default. A human driver can teach and initiate one lift and return."""

import argparse
import asyncio
import json
import math
import os
import sys
import termios
import time
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path

from hebbian_rua import RuaClient
from hebbian_rua.client.contract.server_api import JobGripper, JobJointsGoal, JobMove

from vision import API, ARM, ROBOT, STALE, TOP, WRIST, login, video

POSES = Path(__file__).resolve().parents[2] / "poses"

# Targets a driver can teach. True means the wrist camera can follow a red badge
# on it. An unmarked target is checked by arm feedback and jaw width only.
TARGETS = {"wrench": True, "light": False}


def marked(plan):
    return plan.get("wrist_label", True) is not None


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sample_age(state):
    sample = state.sampled_unix_nano
    return time.time() - int(sample.root) / 1e9 if sample else math.inf


def feedback(state, revision, moving=False, grace=0.0):
    require(-0.15 < sample_age(state) < 0.6 + grace, "Arm feedback is stale")
    require(
        state.arm == ARM
        and state.revision == revision
        and not state.interlocks
        and not state.fault
        and not state.active_trip,
        "Arm status changed",
    )
    require(
        state.mode == "holding" or (moving and state.mode == "moving"),
        "Driver must have the arm enabled and holding",
    )


async def check_connection(arm, feeds, seconds, *, recover=False, revision=None):
    """A fixed diagnostic reports every interruption. A driver waits for a clean window."""
    require(math.isfinite(seconds) and seconds > 0, "Provide a positive check duration")
    goal = "continuous " if recover else ""
    print(
        f"Checking feedback and both cameras for {seconds:g} {goal}seconds. No motion.",
        flush=True,
    )
    start = clean_since = previous = time.monotonic()
    stale = faults = 0
    last_fault = None
    gaps = {name: 0 for name in feeds}
    last_frame = {name: start for name in feeds}
    last_notice = -math.inf
    last_revision = None
    while True:
        try:
            state = await asyncio.wait_for(arm.state(), timeout=2)
        except OSError:
            if not recover:
                raise
            state = None
        now = time.monotonic()
        issue = None
        if state is None or not -0.15 < sample_age(state) < 0.6:
            stale += 1
            issue = "Waiting for current arm feedback"
        if state is not None:
            require(state.arm == ARM, "Wrong arm")
            if (
                state.fault
                or state.mode == "faulted"
                or state.interlocks
                or state.active_trip
            ):
                faults += 1
                last_fault = (
                    state.fault or state.active_trip or "Controller fault or interlock"
                )
                issue = str(last_fault)
            if recover:
                require(
                    not state.interlocks and not state.active_trip,
                    "Driver inspection required",
                )
                if revision is not None:
                    require(
                        state.revision == revision, "Arm revision changed. Teach again."
                    )
                if last_revision is not None and state.revision != last_revision:
                    issue = "Arm revision changed"
                last_revision = state.revision
                if state.mode not in ("holding", "disabled") and not issue:
                    issue = f"Waiting for stationary arm ({state.mode})"
        if now - previous >= STALE and not issue:
            issue = "Observation delayed"
        previous = now
        for name, feed in feeds.items():
            for stamp, _ in feed.history:
                if stamp <= last_frame[name]:
                    continue
                if stamp - last_frame[name] >= STALE:
                    gaps[name] += 1
                    issue = issue or f"Gap in {name}"
                last_frame[name] = stamp
            if not feed.fresh():
                issue = issue or f"Waiting for {name}"
        if recover and issue:
            clean_since = None
            if now - last_notice >= 4:
                print(f"{issue}. Restarting the read-only check.", flush=True)
                last_notice = now
        elif clean_since is None:
            clean_since = now
        elif now - clean_since >= seconds:
            break
        await asyncio.sleep(0.1)
    if recover:
        print(f"Fresh readings for {seconds:g} s. Arm is {state.mode}.", flush=True)
        return state
    print(f"{ARM} • {state.mode} • {stale} stale samples • {faults} fault samples")
    if last_fault:
        print(last_fault)
    for name, feed in feeds.items():
        gaps[name] += int(not feed.fresh())
        print(f"{feed.report()} • {gaps[name]} gaps of {STALE * 1000:g} ms or longer")
    require(
        not (stale or faults or any(gaps.values())),
        "Connection interrupted. Check controller and video before a physical run.",
    )
    return state


async def prompt(text):
    # Discard answers entered before the prompt, especially during a reconnect.
    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    print(text, flush=True)
    # Driver terminals run on macOS/Linux. Don't leave a blocking input thread on Ctrl+C.
    loop = asyncio.get_running_loop()
    ready = asyncio.Event()
    loop.add_reader(sys.stdin.fileno(), ready.set)
    try:
        await ready.wait()
        return os.read(sys.stdin.fileno(), 4096).decode(errors="replace").strip()
    finally:
        loop.remove_reader(sys.stdin.fileno())


async def capture(arm, revision=None):
    first = await asyncio.wait_for(arm.state(), timeout=2)
    feedback(first, first.revision if revision is None else revision)
    await asyncio.sleep(0.32)
    s = await asyncio.wait_for(arm.state(), timeout=2)
    feedback(s, first.revision)
    require(
        s.sampled_unix_nano != first.sampled_unix_nano
        and max(abs(a - b) for a, b in zip(first.measured_joints, s.measured_joints))
        < 0.012,
        "Wait for fresh, stationary feedback",
    )
    require(
        s.gripper_opening > 0.40 and s.tool, "Start with open jaws and tool feedback"
    )
    return {
        "revision": s.revision,
        "joints_degrees": list(map(math.degrees, s.measured_joints)),
        "tool_position_mm": [m * 1000 for m in s.tool.position],
        "degrees_from_down": math.degrees(s.tool.orientation.radians_from_down),
        "opening": s.gripper_opening,
        "taught_at": datetime.now().astimezone().isoformat(),
        "taught_by": "Skyfall driver",
    }


async def teach(arm, feeds, label, revision=None):
    while True:
        require(
            await prompt(
                f"Hold at {label} and release Skyfall control. Type {label} to save."
            )
            == label,
            "Capture cancelled",
        )
        try:
            pose = await capture(arm, revision)
            watching(feeds)
            if label == "hover":
                require(
                    feeds[TOP].stable(),
                    "Need a clear view of the red wrench label from above",
                )
            return pose
        except (RuntimeError, OSError) as error:
            reason = str(error) or "Timed out waiting for arm feedback"
            print(
                f"{label} was not saved. {reason}. Check the pose before retrying.",
                flush=True,
            )
            await check_connection(arm, feeds, 1, recover=True, revision=revision)


def validate(plan):
    require(not plan.get("retired"), "Pose retired after inspection. Teach again.")
    require(plan["arm"] == ARM and plan["spot"] in TARGETS, "Wrong arm or object")
    require(marked(plan) or not TARGETS[plan["spot"]], "This target needs its badge")
    hover, grasp = plan["hover"], plan["grasp"]
    x, y, z = hover["tool_position_mm"]
    a, b, c = grasp["tool_position_mm"]
    require(
        15 <= z - c <= 100 and math.hypot(x - a, y - b) <= 12,
        "Teach a short lift directly above the grasp",
    )
    require(
        abs(grasp["opening"] - hover["opening"]) < 0.05,
        "Keep the jaws equally open while teaching",
    )
    for point in (hover, grasp):
        joints = point["joints_degrees"]
        require(
            len(joints) == 5 and all(math.isfinite(j) for j in joints), "Invalid joints"
        )
    require(
        max(
            abs(i - j) for i, j in zip(hover["joints_degrees"], grasp["joints_degrees"])
        )
        <= 45,
        "Large joint change between poses",
    )


def at_pose(state, pose):
    return (
        max(
            abs(math.degrees(x) - y)
            for x, y in zip(state.measured_joints, pose["joints_degrees"])
        )
        <= 3
        and state.tool
        and math.dist([1000 * v for v in state.tool.position], pose["tool_position_mm"])
        < 8
    )


def held(state, width):
    require(
        0.10 < state.gripper_opening < 0.90
        and abs(state.gripper_opening - width) < 0.05,
        "Jaw opening changed or grasp is uncertain",
    )


def watching(feeds, grace=0.0):
    for feed in feeds.values():
        require(feed.fresh(grace), f"Video stalled on {feed.name}")


def check_wrist(feed, reference, grace=0.0):
    """Reject a wrench that moves relative to the fingers even at constant jaw width."""
    require(feed.fresh(grace), "Wrist video stalled")
    latest = list(feed.history)[-3:]
    require(
        len(latest) == 3 and latest[-1][0] - latest[0][0] < STALE + grace,
        "Insufficient recent wrist frames",
    )
    if reference is None:
        # An unmarked target has no badge to follow. The view must still be live.
        return
    # In the 320 px wrist view, a failed grasp moved the label by over 80 px.
    scale = feed.image.shape[1] / 320 if feed.image is not None else 1
    require(
        any(p is not None and math.dist(p, reference) < 16 * scale for _, p in latest),
        "Wrench moved relative to the jaws or the wrist label was lost",
    )


def contact(run):
    if run.phase.state != "stopped" or len(run.steps) != 1 or len(run.steps[0]) != 1:
        return False
    record = run.steps[0][0]
    phase = record.record.phase
    return (
        record.arm == ARM
        and phase.kind == "finished"
        and phase.completion.outcome == "stopped_short"
        and phase.completion.gripper is not None
        and phase.completion.gripper.kind == "stopped_short"
    )


def reference_visible(feeds, plan):
    # With the camera board directly over the new spot the logo is visible
    # only at the wrist. This mode is explicit and never a fallback for dropout.
    name = WRIST if "wrist_label" in plan else TOP
    key = "wrist_label" if name == WRIST else "label"
    if plan[key] is None:
        # An unmarked target has no badge to compare. The view must still be live.
        return feeds[name].fresh()
    return feeds[name].stable() and math.dist(feeds[name].point, plan[key]) <= 5


def same_spot_start(state, plan):
    if "wrist_label" not in plan:
        return
    grasp = plan["grasp"]
    require(
        state.tool and not state.active_command and state.commanded_joints,
        "Release control and wait for the arm",
    )
    require(
        math.dist([1000 * v for v in state.tool.position], grasp["tool_position_mm"])
        < 2
        and abs(state.gripper_opening - grasp["opening"]) < 0.025
        and max(
            abs(math.degrees(x) - y)
            for x, y in zip(
                state.commanded_joints, grasp["setpoint_degrees"], strict=True
            )
        )
        < 0.3,
        "Starting pose changed. Capture again.",
    )


async def guarded_step(
    arm,
    feeds,
    plan,
    current,
    name,
    action,
    pose,
    width=None,
    wrist_reference=None,
    *,
    high_point=None,
    grace=0.0,
):
    # A stop in mid-air can cost the grip, so the driver may allow short gaps in
    # feedback and video while a step runs. Zero keeps every check immediate.
    require(0 <= grace <= 1.5, "Gap tolerance must be between 0 and 1.5 seconds")
    grasp = plan["grasp"]
    rev = grasp.get("revision", current.revision)
    same_spot = "wrist_label" in plan
    carrying = width is not None
    ceiling = grasp["tool_position_mm"][2] + 30
    if high_point is not None:
        require(same_spot and carrying and name in ("lift", "lower"), "Invalid arc")
        top = high_point["tool_position_mm"]
        require(
            math.dist(top[:2], grasp["tool_position_mm"][:2]) < 2
            and 70 < top[2] - grasp["tool_position_mm"][2] < 78,
            "High point outside preview",
        )
        ceiling = top[2] + 10
    print(name, flush=True)

    def guard(s, moving):
        feedback(s, rev, moving, grace)
        watching(feeds, grace)
        if same_spot:
            require(s.tool, "No tool position")
            x, y, z = [1000 * v for v in s.tool.position]
            a, b, c = grasp["tool_position_mm"]
            require(
                math.hypot(x - a, y - b) < 8 and c - 4 < z < ceiling,
                "Tool left the checked path",
            )
        if carrying:
            held(s, width)
            check_wrist(feeds[WRIST], wrist_reference, grace)

    async def read():
        return await asyncio.wait_for(arm.state(), timeout=0.4 + grace)

    def seen(since):
        feed = feeds[WRIST]
        if marked(plan):
            return feed.stable(since)
        return feed.fresh() and feed.history[-1][0] > since

    guard(current, False)
    try:
        async with asyncio.timeout(10):
            job = asyncio.create_task(
                arm.run_job([action], purpose="Wrench " + name, expected_revision=rev)
            )
            try:
                while not job.done():
                    await asyncio.wait({job}, timeout=0.035)
                    guard(await read(), True)
                result = job.result()
                require(
                    result.phase.state == "completed"
                    or (name == "close" and contact(result)),
                    f"{name} ended with {result.phase.state}",
                )
                # Require a new sample after completion, even if the cached state looks fine.
                last = (await read()).sampled_unix_nano
                while True:
                    current = await read()
                    guard(current, True)
                    if current.sampled_unix_nano != last and current.mode == "holding":
                        break
                    await asyncio.sleep(0.025)
                require(at_pose(current, pose), f"Missed {name} endpoint")
                if name in ("close", "lift", "lower"):
                    # Require frames from after the motors have stopped. Reusing
                    # a pre-lift image can hide a tool that slid out of the jaws.
                    since = time.monotonic()
                    while not seen(since):
                        require(
                            time.monotonic() - since < 1.5 + grace,
                            f"Wrist label unconfirmed after {name}",
                        )
                        await asyncio.sleep(0.04)
                        current = await read()
                        guard(current, False)
                        require(at_pose(current, pose), f"Drift after {name}")
                    if carrying:
                        check_wrist(feeds[WRIST], wrist_reference, grace)
            finally:
                if not job.done():
                    job.cancel()
                    await asyncio.gather(job, return_exceptions=True)
    except BaseException:
        print(
            "Requesting stop. Stay clear of the arm and the drop area. "
            "The jaws can lose grip even if the opening stays constant.",
            file=sys.stderr,
        )
        try:
            stop = await asyncio.wait_for(asyncio.shield(arm.stop()), timeout=2)
            require(stop.completed, "Stop was not confirmed")
        except Exception as error:
            raise RuntimeError(
                "STOP UNCONFIRMED. Driver must check the arm and use the cutoff if needed."
            ) from error
        raise
    return current


async def cycle(arm, feeds, plan, grace=0.0):
    validate(plan)
    grasp, hover = plan["grasp"], plan["hover"]
    current = await asyncio.wait_for(arm.state(), timeout=0.4)
    rev = grasp.get("revision", current.revision)
    feedback(current, rev)
    watching(feeds)
    require(
        at_pose(current, grasp)
        and abs(current.gripper_opening - grasp["opening"]) < 0.04,
        "Gripper has moved since teaching",
    )
    same_spot = "wrist_label" in plan
    same_spot_start(current, plan)
    require(reference_visible(feeds, plan), "Red label hidden or displaced.")
    width = wrist_reference = None

    async def step(name, action, pose, carrying=False):
        nonlocal current
        current = await guarded_step(
            arm,
            feeds,
            plan,
            current,
            name,
            action,
            pose,
            width if carrying else None,
            wrist_reference,
            high_point=hover if carrying and plan.get("rise_mm") == 74 else None,
            grace=grace,
        )

    def move(pose):
        joints = pose["setpoint_degrees"] if same_spot else pose["joints_degrees"]
        return JobMove(
            goal=JobJointsGoal(joints=list(map(math.radians, joints))),
            max_joint_speed=math.radians(10 if same_spot else 15),
        )

    tracked = marked(plan)
    require(
        feeds[WRIST].stable() if tracked else feeds[WRIST].fresh(),
        "Need a stable wrist view before closing",
    )
    await step("close", JobGripper(gripper_opening=0.0, max_joint_speed=0.65), grasp)
    wrist_reference = feeds[WRIST].point if tracked else None
    width = current.gripper_opening
    held(current, width)
    require(grasp["opening"] - width > 0.07, "Jaws did not close far enough")
    await step("lift", move(hover), hover, True)
    await step("lower", move(grasp), grasp, True)
    if same_spot:
        require(
            math.dist(
                [1000 * v for v in current.tool.position], grasp["tool_position_mm"]
            )
            < 4,
            "Return uncertain. Check support before opening.",
        )
        # The target is back on the table here. With a gap tolerance, wait out a
        # short video gap before deciding the view is unusable.
        since = time.monotonic()
        while (
            tracked and not feeds[WRIST].stable() and time.monotonic() - since < grace
        ):
            await asyncio.sleep(0.04)
        if tracked:
            require(feeds[WRIST].stable(), "Check the wrench before opening.")
            check_wrist(feeds[WRIST], wrist_reference)
    await step(
        "release",
        JobGripper(gripper_opening=grasp["opening"], max_joint_speed=0.65),
        grasp,
    )
    require(
        abs(current.gripper_opening - grasp["opening"]) < 0.05, "Release unconfirmed"
    )
    if same_spot:
        since = time.monotonic()
        while tracked and not feeds[WRIST].stable(since):
            require(
                time.monotonic() - since < 2,
                "Opened. Verify the final position by eye.",
            )
            await asyncio.sleep(0.05)
        require(
            not tracked or math.dist(feeds[WRIST].point, plan["wrist_label"]) <= 10,
            "Opened. Check the final wrench position.",
        )
        print(
            "Jaws open at the return pose. Driver must verify the lift and placement."
        )
        return
    await step("retreat", move(hover), hover)
    # All motion has ended. Allow the overhead feed to recover without replaying the job.
    end = time.monotonic()
    while not feeds[TOP].stable(end):
        require(
            time.monotonic() - end < 3,
            "Return position unconfirmed. Inspect the wrench.",
        )
        await asyncio.sleep(0.05)
    require(
        math.dist(feeds[TOP].point, plan["label"]) <= 6,
        "Return position unconfirmed. Inspect the wrench.",
    )
    print(
        "Sequence ended at hover. Label back in place. Driver must verify the lift and release."
    )


@asynccontextmanager
async def observations(recover):
    # Only retry opening read-only resources. Never retry the body containing a job.
    while True:
        async with AsyncExitStack() as stack:
            try:
                token = login()
                feeds = await stack.enter_async_context(video(token))
                server = await stack.enter_async_context(
                    RuaClient(API, robot=ROBOT, bearer_token=token)
                )
            except OSError as error:
                if not recover or 400 <= getattr(error, "code", 0) < 500:
                    raise
                print("Waiting for the camera connection. No motion.", flush=True)
            else:
                yield server, server.arm(ARM, required_cameras=(TOP, WRIST)), feeds
                return
        await asyncio.sleep(2)


async def confirm_lift(arm, feeds, plan):
    """Invalidate the prompt if feedback changes while the driver is deciding."""
    rev = plan["grasp"]["revision"]
    while True:
        current = await check_connection(arm, feeds, 6, recover=True, revision=rev)
        feedback(current, rev)
        require(at_pose(current, plan["grasp"]), "Gripper moved. Teach again.")
        same_spot_start(current, plan)
        require(reference_visible(feeds, plan), "Wrench label hidden or displaced.")
        answer = asyncio.create_task(
            prompt(
                "Check both views, clearance and open jaws around the target. Type LIFT to close, lift, return and release."
            )
        )
        interrupted = False
        try:
            while not answer.done():
                await asyncio.wait({answer}, timeout=0.08)
                try:
                    state = await asyncio.wait_for(arm.state(), timeout=0.4)
                    feedback(state, rev)
                    watching(feeds)
                    require(at_pose(state, plan["grasp"]), "Gripper moved")
                    same_spot_start(state, plan)
                    if "wrist_label" in plan:
                        require(reference_visible(feeds, plan), "Wrist view changed")
                except RuntimeError, OSError:
                    if not interrupted:
                        print(
                            "Readings changed. LIFT is cancelled. Type RETRY for a new check, or Return to quit.",
                            flush=True,
                        )
                    interrupted = True
            response = answer.result()
        finally:
            if not answer.done():
                answer.cancel()
                with suppress(asyncio.CancelledError):
                    await answer
        if interrupted:
            require(response in ("RETRY", "LIFT"), "No motion requested")
            continue
        require(response == "LIFT", "No motion requested")
        return


async def main(drive, seconds, wait=False):
    async with observations(drive or wait) as (server, arm, feeds):
        if not drive:
            await check_connection(arm, feeds, seconds, recover=wait)
            return
        require(sys.stdin.isatty(), "Driver terminal required")
        state = await check_connection(arm, feeds, 6, recover=True)
        if state.mode == "disabled":
            require(
                await prompt(
                    "Motors off. Driver only. Check clearance and cutoff. When holding in Skyfall, type CHECK. Enter cancels."
                )
                == "CHECK",
                "No motion requested",
            )
            state = await check_connection(arm, feeds, 6, recover=True)
        feedback(state, state.revision)
        hover = await teach(arm, feeds, "hover")
        label = feeds[TOP].point
        grasp = await teach(arm, feeds, "grasp", hover["revision"])
        plan = {
            "spot": "wrench",
            "arm": ARM,
            "hover": hover,
            "grasp": grasp,
            "label": label,
        }
        validate(plan)
        path = POSES / datetime.now().strftime("wrench-%Y%m%d-%H%M%S.json")
        with path.open("x") as out:
            json.dump(plan, out, indent=2)
        print("Saved", path)
        await confirm_lift(arm, feeds, plan)
        async with server.session(client="Wrench driver"):
            await cycle(arm, feeds, plan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--wait",
        action="store_true",
        help="Read only. Wait for a continuous interval of fresh feedback and video.",
    )
    mode.add_argument(
        "--drive",
        action="store_true",
        help="Driver only. Teach, then confirm one physical lift and return.",
    )
    parser.add_argument("--seconds", type=float, default=6)
    args = parser.parse_args()
    try:
        asyncio.run(main(args.drive, args.seconds, args.wait))
    except (RuntimeError, OSError) as e:
        sys.exit(str(e) or "Timed out. Check camera and arm status.")
