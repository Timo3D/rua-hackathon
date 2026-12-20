"""Offline tests. No server, camera or physical arm."""

import asyncio
import copy
import math
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import cv2
import numpy as np
from hebbian_rua.client.contract.server_api import JobGripper

from vision import ARM, TOP, WRIST, Feed, marker
from wrench import check_connection, check_wrist, confirm_lift, cycle, teach

PLAN = {
    "arm": ARM,
    "spot": "wrench",
    "label": (470, 650),
    "hover": {
        "joints_degrees": [1, 2, 3, 4, 5],
        "tool_position_mm": [200, 0, 85],
        "opening": 0.7,
    },
    "grasp": {
        "joints_degrees": [1, 2, 13, 4, 5],
        "tool_position_mm": [200, 0, 35],
        "opening": 0.7,
    },
}


class FakeArm:
    def __init__(self):
        self.pose = PLAN["grasp"]
        self.width = 0.7
        self.actions = []
        self.problem = None
        self.stopped = False

    async def state(self):
        now = time.time_ns()
        return NS(
            sampled_unix_nano=NS(root=str(now)),
            arm=ARM,
            revision=4,
            interlocks=[],
            fault=None,
            active_trip=None,
            mode="holding",
            gripper_opening=self.width,
            measured_joints=list(map(math.radians, self.pose["joints_degrees"])),
            tool=NS(position=[v / 1000 for v in self.pose["tool_position_mm"]]),
        )

    async def run_job(self, steps, purpose, expected_revision):
        assert expected_revision == 4
        action = steps[0]
        self.actions.append(purpose.split()[-1])
        if isinstance(action, JobGripper):
            if self.problem != "blocked_release" or action.gripper_opening == 0:
                self.width = action.gripper_opening
            if self.width == 0:
                if self.problem == "empty":
                    return NS(phase=NS(state="completed"))
                self.width = 0.32
                outcome = "faulted" if self.problem == "fault" else "stopped_short"
                completion = NS(outcome=outcome, gripper=NS(kind="stopped_short"))
                record = NS(phase=NS(kind="finished", completion=completion))
                return NS(
                    phase=NS(state="stopped"), steps=[[NS(arm=ARM, record=record)]]
                )
        else:
            self.pose = PLAN["hover" if action.goal.joints[2] < 0.1 else "grasp"]
            if self.problem == "slip":
                self.width = 0.05
            if self.problem == "stall":
                await asyncio.sleep(3)
        return NS(phase=NS(state="completed"))

    async def stop(self):
        self.stopped = True
        return NS(completed=True)


class WrenchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.feeds = {name: Feed(name) for name in [TOP, WRIST]}
        self.arm = FakeArm()
        self.tick()
        self.task = asyncio.create_task(self.publish())

    def tick(self):
        for feed in self.feeds.values():
            point = PLAN["label"]
            if feed.name == WRIST:
                point = (156, 98)
                if self.arm.problem == "visual_slip" and "lift" in self.arm.actions:
                    point = (148, 182)
            feed.history.extend((time.monotonic(), point) for _ in range(4))
            feed.cost.extend([1.0] * 4)

    async def publish(self):
        while True:
            await asyncio.sleep(0.02)
            if self.arm.problem == "video_gap":
                continue
            if self.arm.problem != "stall" or "lift" not in self.arm.actions:
                self.tick()

    async def asyncTearDown(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def test_return(self):
        await cycle(self.arm, self.feeds, PLAN)
        self.assertEqual(
            self.arm.actions, ["close", "lift", "lower", "release", "retreat"]
        )
        self.assertEqual(self.arm.pose, PLAN["hover"])
        self.assertEqual(self.arm.width, 0.7)

    async def test_sliding_out_at_constant_width_blocks_lowering(self):
        self.arm.problem = "visual_slip"
        with self.assertRaisesRegex(RuntimeError, "relative to the jaws"):
            await cycle(self.arm, self.feeds, PLAN)
        self.assertTrue(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift"])
        self.assertEqual(self.arm.width, 0.32)

    async def test_retired_pose_never_moves(self):
        with self.assertRaisesRegex(RuntimeError, "retired"):
            await cycle(self.arm, self.feeds, dict(PLAN, retired=True))
        self.assertFalse(self.arm.actions)

    async def test_wrist_label_missing_before_close(self):
        self.feeds[WRIST].history.clear()
        self.feeds[WRIST].history.extend((time.monotonic(), None) for _ in range(4))
        with self.assertRaisesRegex(RuntimeError, "stable wrist"):
            await cycle(self.arm, self.feeds, PLAN)
        self.assertFalse(self.arm.actions)

    def test_wrist_label_loss(self):
        feed = self.feeds[WRIST]
        reference = feed.point
        feed.history.append((time.monotonic(), None))
        check_wrist(feed, reference)
        feed.history.extend((time.monotonic(), None) for _ in range(2))
        with self.assertRaisesRegex(RuntimeError, "wrist label was lost"):
            check_wrist(feed, reference)

    async def test_blocked_release_prevents_retreat(self):
        self.arm.problem = "blocked_release"
        with self.assertRaisesRegex(RuntimeError, "Release unconfirmed"):
            await cycle(self.arm, self.feeds, PLAN)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower", "release"])

    async def test_disabled_connection_check_is_read_only(self):
        state = await self.arm.state()
        state.mode = "disabled"
        self.arm.state = AsyncMock(return_value=state)
        result = await check_connection(self.arm, self.feeds, 0.05)
        self.assertEqual(result.mode, "disabled")
        self.assertFalse(self.arm.actions)

    async def test_recovered_feedback_fault_is_reported(self):
        fault = await self.arm.state()
        fault.mode = "faulted"
        fault.fault = "No feedback"
        self.arm.state = AsyncMock(side_effect=[fault, await self.arm.state()])
        with self.assertRaisesRegex(RuntimeError, "Connection interrupted"):
            await check_connection(self.arm, self.feeds, 0.05)
        self.assertFalse(self.arm.actions)

    async def test_read_only_wait_starts_over_after_timeout_and_fault(self):
        bad = await self.arm.state()
        bad.mode = "faulted"
        ok = await self.arm.state()
        self.arm.state = AsyncMock(side_effect=[TimeoutError(), bad, ok, ok])
        result = await check_connection(self.arm, self.feeds, 0.05, recover=True)
        self.assertIs(result, ok)
        self.assertEqual(self.arm.state.await_count, 4)
        self.assertFalse(self.arm.actions)

    async def test_wait_handles_camera_recovery_and_keeps_interlocks(self):
        self.feeds[WRIST].history.clear()
        await check_connection(self.arm, self.feeds, 0.05, recover=True)
        bad = await self.arm.state()
        bad.interlocks = ["recovery needed"]
        self.arm.state = AsyncMock(return_value=bad)
        with self.assertRaisesRegex(RuntimeError, "inspection"):
            await check_connection(self.arm, self.feeds, 0.05, recover=True)
        self.assertFalse(self.arm.actions)

    async def test_retry_pose_only_after_new_driver_input(self):
        with (
            patch("wrench.prompt", side_effect=["grasp", "grasp"]) as prompt,
            patch("wrench.capture", side_effect=[TimeoutError(), PLAN["grasp"]]),
            patch("wrench.check_connection") as check,
        ):
            self.assertEqual(
                await teach(self.arm, self.feeds, "grasp", 4), PLAN["grasp"]
            )
            self.assertEqual(prompt.await_count, 2)
            check.assert_awaited_once()
        self.assertFalse(self.arm.actions)

    async def test_connection_loss_invalidates_lift(self):
        plan = copy.deepcopy(PLAN)
        plan["grasp"]["revision"] = 4
        good = await self.arm.state()
        self.arm.state = AsyncMock(side_effect=[TimeoutError(), good, good])
        with (
            patch("wrench.prompt", side_effect=["LIFT", ""]) as prompt,
            patch("wrench.check_connection", return_value=good) as check,
        ):
            with self.assertRaisesRegex(RuntimeError, "No motion"):
                await confirm_lift(self.arm, self.feeds, plan)
            self.assertEqual(check.await_count, 2)
            self.assertEqual(prompt.await_count, 2)
        self.assertFalse(self.arm.actions)

    async def test_changed_revision_blocks_motion(self):
        plan = copy.deepcopy(PLAN)
        plan["grasp"]["revision"] = 1
        with self.assertRaisesRegex(RuntimeError, "status changed"):
            await cycle(self.arm, self.feeds, plan)
        self.assertFalse(self.arm.actions)

    async def test_failed_stop_is_reported_and_motion_is_not_retried(self):
        self.arm.problem = "slip"
        self.arm.stop = AsyncMock(return_value=NS(completed=False))
        with self.assertRaisesRegex(RuntimeError, "STOP UNCONFIRMED"):
            await cycle(self.arm, self.feeds, PLAN)
        self.arm.stop.assert_awaited_once()
        self.assertEqual(self.arm.actions, ["close", "lift"])

    async def test_feed_that_stalls_then_recovers_is_reported(self):
        self.arm.problem = "video_gap"

        async def resume():
            await asyncio.sleep(0.45)
            self.tick()

        publisher = asyncio.create_task(resume())
        with self.assertRaisesRegex(RuntimeError, "Connection interrupted"):
            await check_connection(self.arm, self.feeds, 0.55)
        await publisher
        self.assertTrue(self.feeds[TOP].fresh())
        self.assertFalse(self.arm.actions)

    async def test_uncertain_close(self):
        for issue in ("empty", "fault"):
            arm = FakeArm()
            arm.problem = issue
            with self.assertRaises(RuntimeError):
                await cycle(arm, self.feeds, PLAN)
            self.assertEqual(arm.actions, ["close"])

    async def test_slip_and_stall_stop(self):
        for problem in ("slip", "stall"):
            arm = FakeArm()
            arm.problem = problem
            self.arm = arm
            with self.assertRaises(RuntimeError):
                await cycle(arm, self.feeds, PLAN)
            self.assertTrue(arm.stopped)
            self.assertEqual(arm.actions, ["close", "lift"])

    async def test_refuse_before_motion(self):
        for bad in ("label", "pose", "video"):
            plan = copy.deepcopy(PLAN)
            if bad == "label":
                plan["label"] = (520, 640)
            if bad == "pose":
                plan["hover"]["tool_position_mm"][2] = 0
            if bad == "video":
                self.feeds[WRIST].history.clear()
            with self.assertRaises(RuntimeError):
                await cycle(self.arm, self.feeds, plan)
            self.assertFalse(self.arm.actions)

    def test_diagonal_badge_without_table_tape(self):
        image = np.full((1280, 720, 3), 245, np.uint8)
        for shape, color in [((85, 32), (20, 20, 20)), ((26, 14), (0, 0, 220))]:
            corners = cv2.boxPoints(((510, 585), shape, 45))
            cv2.fillConvexPoly(image, corners.round().astype(np.int32), color)
        self.assertLess(math.dist(marker(image, TOP), (510, 585)), 2)
        image[567:604, 492:529] = [20, 20, 20]
        image[575:596, 500:521] = [0, 0, 220]
        self.assertIsNone(marker(image, TOP))

    def test_logo(self):
        image = np.zeros((1280, 720, 3), np.uint8)
        self.assertIsNone(marker(image, TOP))
        image[638:662, 462:478, 2] = 230
        self.assertEqual(marker(image, TOP), (470, 650))
        image[638:662, 492:508, 2] = 230
        self.assertIsNone(marker(image, TOP))
