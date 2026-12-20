"""Prepare a short arc from the driver-aligned grasp. Only a driver can start it."""

import argparse
import asyncio
import json
import math
import sys
import uuid
from datetime import datetime

from hebbian_rua.client.contract.server_api import (
    Job,
    JobCompiled,
    JobGripper,
    JobJointsGoal,
    JobMove,
    JobStep,
    PosePreviewCandidate,
    PreviewPose,
    QuaternionOrientation,
)

from vision import ARM, ROBOT, WRIST
from wrench import (
    POSES,
    TARGETS,
    capture,
    check_connection,
    confirm_lift,
    cycle,
    feedback,
    observations,
    prompt,
    reference_visible,
    require,
    same_spot_start,
    validate,
    watching,
)


def tilt(s, degrees):
    # Rotate about the horizontal axis perpendicular to the arm's reach.
    a = s.measured_joints[0]
    t = math.radians(degrees) * 0.5
    i, j, k, w = s.tool.quaternion
    x, y, c = -math.sin(a) * math.sin(t), -math.cos(a) * math.sin(t), math.cos(t)
    return [
        c * i + x * w + y * k,
        c * j + y * w - x * k,
        c * k + x * j - y * i,
        c * w - x * i - y * j,
    ]


def choice(s, dz, angle):
    p = list(s.tool.position)
    p[2] += dz / 1000
    return PosePreviewCandidate(
        id=str(uuid.uuid4()),
        label=f"{dz}mm {angle}deg",
        pose=PreviewPose(
            position=p,
            orientation=QuaternionOrientation(quaternion=tilt(s, angle)),
            max_joint_speed=math.radians(10),
        ),
    )


def arc_plan(grasp, setpoint, projected, label, *, rise=20, degrees=3, spot="wrench"):
    # Preserve the small tracking offset observed at rest. The return requests
    # the exact same holding target, while all endpoint checks use measurements.
    q = grasp["joints_degrees"]
    h = list(map(math.degrees, projected.joints))
    bias = [c - m for c, m in zip(setpoint, q, strict=True)]
    require(
        len(h) == len(q) == 5 and max(map(abs, bias)) < 1.5, "Unexpected holding offset"
    )
    require(
        (rise == 20 and degrees == 3) or (rise == 74 and 0 <= degrees <= 15),
        "Unknown lift profile",
    )
    require(
        max(abs(i - j) for i, j in zip(q, h)) < (30 if rise == 74 else 9),
        "Large joint change",
    )
    # The tilt search works from the measured orientation, so a few degrees
    # off vertical at the grasp is fine. The driver's pose read 3.2 degrees.
    require(
        grasp["degrees_from_down"] < 5 and grasp["opening"] > 0.9,
        "Check the vertical grasp and open jaws",
    )
    require(
        projected.position_error_meters < 0.0005
        and projected.orientation_error_radians is not None
        and projected.orientation_error_radians < math.radians(0.25),
        "Projection missed target",
    )
    hover = {
        "joints_degrees": h,
        "tool_position_mm": [1000 * v for v in projected.position],
        "opening": grasp["opening"],
        "setpoint_degrees": [j + b for j, b in zip(h, bias)],
        "source": f"RUA preview from measured pose, {rise} mm higher with {degrees} degrees of wrist tilt",
    }
    plan = {
        "robot": ROBOT,
        "arm": ARM,
        "spot": spot,
        "grasp": dict(grasp, setpoint_degrees=setpoint),
        "hover": hover,
        "wrist_label": list(label) if label is not None else None,
        "rise_mm": rise,
        "tilt_degrees": degrees,
    }
    validate(plan)
    target = list(grasp["tool_position_mm"])
    target[2] += rise
    require(
        math.dist(hover["tool_position_mm"], target) < 1.2,
        "Projection changed the lift",
    )
    return plan


def job(plan):
    def move(pose):
        return JobMove(
            goal=JobJointsGoal(
                joints=list(map(math.radians, pose["setpoint_degrees"]))
            ),
            max_joint_speed=math.radians(10),
        )

    actions = [
        JobGripper(gripper_opening=0.0, max_joint_speed=0.65),
        move(plan["hover"]),
        move(plan["grasp"]),
        JobGripper(gripper_opening=plan["grasp"]["opening"], max_joint_speed=0.65),
    ]
    return Job(steps=[JobStep(arms={ARM: a}) for a in actions])


async def select_arc(server, s, g, label, full, spot="wrench"):
    rise = 74 if full else 20
    # Pick a feasible pitch before capturing a plan. Never search or retry
    # during motion. The user can review the selected path before starting it.
    angles = range(16) if full else [3]
    choices = {a: choice(s, rise, a) for a in angles}
    results = await server.preview_poses(ARM, list(choices.values()))
    answers = {r.id: r.answer for r in results.results}
    for angle, candidate in choices.items():
        preview = answers.get(candidate.id)
        if preview is None or preview.status != "projected":
            continue
        outcome = preview.projection.outcome
        if outcome.kind != "projected" or not outcome.within_tolerance:
            continue
        if full and abs(math.degrees(outcome.pose.joints[3])) >= 98:
            continue
        plan = arc_plan(
            g,
            list(map(math.degrees, s.commanded_joints)),
            outcome.pose,
            label,
            rise=rise,
            degrees=angle,
            spot=spot,
        )
        if full and abs(plan["hover"]["setpoint_degrees"][3]) >= 98.5:
            continue
        return plan
    raise RuntimeError("No reachable arc with sufficient wrist travel")


async def prepare(server, arm, feeds, *, full=False, spot="wrench"):
    tracked = TARGETS[spot]
    g = await capture(arm)
    s = await asyncio.wait_for(arm.state(), timeout=0.4)
    feedback(s, g["revision"])
    watching(feeds)
    require(
        s.tool and not s.active_command and (feeds[WRIST].stable() or not tracked),
        "Release control and check wrist label",
    )
    require(
        math.dist([1000 * v for v in s.tool.position], g["tool_position_mm"]) < 0.7,
        "Tool not settled",
    )
    label = feeds[WRIST].point if tracked else None
    plan = await select_arc(server, s, g, label, full, spot)
    require(
        isinstance(await server.compile_job(job(plan)), JobCompiled),
        "RUA rejected job preview",
    )
    current = await asyncio.wait_for(arm.state(), timeout=0.4)
    feedback(current, g["revision"])
    watching(feeds)
    same_spot_start(current, plan)
    require(reference_visible(feeds, plan), "Check the label again")
    return plan


HOW_TO_GRIP = {
    "wrench": "around the black handle, clear of the stem",
    "light": "around the middle of the light, flat sides facing the fingers",
}


async def main(drive, full=False, grace=0.0, spot="wrench"):
    require(0 <= grace <= 1.5, "Gap tolerance must be between 0 and 1.5 seconds")
    require(spot in TARGETS, "Unknown target")
    if drive:
        require(sys.stdin.isatty(), "Use the driver terminal")
    async with observations(drive) as (server, arm, feeds):
        await check_connection(arm, feeds, 6 if drive else 1, recover=drive)
        if drive:
            print(
                f"Driver only. Use Skyfall to put the open jaws {HOW_TO_GRIP[spot]}. Keep hands clear."
            )
            print(
                "The red badge must be visible at the wrist. Release control before teaching."
                if TARGETS[spot]
                else "This target has no badge, so no camera checks its grip. Watch it. Release control before teaching."
            )
            while True:
                require(
                    await prompt(
                        "Type grasp to check and save this pose without motion. Return cancels."
                    )
                    == "grasp",
                    "Cancelled",
                )
                try:
                    plan = await prepare(server, arm, feeds, full=full, spot=spot)
                    break
                except (RuntimeError, OSError) as exc:
                    print(
                        "No movement requested.", str(exc) or "Connection interrupted."
                    )
                    await check_connection(arm, feeds, 1, recover=True)
        else:
            plan = await prepare(server, arm, feeds, full=full, spot=spot)
        print("Arc compiled. No motion sent.", flush=True)
        print(
            "Measured start",
            plan["grasp"]["tool_position_mm"],
            "projected lift",
            plan["hover"]["tool_position_mm"],
            flush=True,
        )
        if not drive:
            print(json.dumps(plan))
            return
        path = POSES / datetime.now().strftime(f"{spot}-%Y%m%d-%H%M%S.json")
        with path.open("x") as out:
            json.dump(plan, out, indent=2)
        print("Saved", path.name, flush=True)
        print(
            "Driver only. Check hands, both fingers, cable slack and tape clearance. Keep the cutoff in reach."
        )
        print(
            f"One {plan['rise_mm']} mm lift with {plan['tilt_degrees']} degrees of tilt, then back to this spot. Finishes open without retreat. Return alone cancels."
        )
        if grace:
            print(
                f"During motion, feedback or video gaps up to {grace:g} s are tolerated. Longer gaps still stop the arm."
            )
        await confirm_lift(arm, feeds, plan)
        async with server.session(client="Wrench driver"):
            await cycle(arm, feeds, plan, grace)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--drive", action="store_true")
    parser.add_argument(
        "--full", action="store_true", help="Preview a 74 mm rise from a fresh grasp"
    )
    parser.add_argument(
        "--gap-tolerance",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="Driver choice. Ride through feedback or video gaps this short during motion (0 to 1.5).",
    )
    parser.add_argument(
        "--target",
        choices=sorted(TARGETS),
        default="wrench",
        help="What to pick up. The light has no badge for the wrist camera to follow.",
    )
    args = parser.parse_args()
    try:
        asyncio.run(main(args.drive, args.full, args.gap_tolerance, args.target))
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc) or "Connection interrupted. Check arm before proceeding.")
