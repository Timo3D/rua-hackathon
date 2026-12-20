"""Offline same-spot tests with fake state, cameras, projection and jobs."""

import asyncio
import math
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from same_spot import arc_plan, job, prepare, select_arc
from test_wrench import FakeArm
from vision import ARM, TOP, WRIST, Feed
from wrench import cycle


class TestArc(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start = {
            "joints_degrees": [5, 50, -58, 96, -87],
            "tool_position_mm": [309, -24, 22],
            "opening": 0.99,
            "revision": 4,
            "degrees_from_down": 1,
        }
        self.setpoint = [5, 49, -59, 96.5, -87]
        self.projection = NS(
            joints=list(map(math.radians, [5, 43, -54, 96, -87])),
            position=[0.309, -0.024, 0.042],
            position_error_meters=0.0002,
            orientation_error_radians=0.00001,
        )
        self.label = (168, 136)
        self.plan = arc_plan(self.start, self.setpoint, self.projection, self.label)
        self.feeds = {k: Feed(k) for k in [WRIST, TOP]}
        self.arm = FakeArm()
        self.arm.width = 0.99
        self.arm.pose = self.start
        self.drift = 0
        self.commands = []
        self.pause_until = 0
        self.sample_delay = 0

        async def state():
            s = await FakeArm.state(self.arm)
            s.active_command = None
            s.tool.orientation = NS(radians_from_down=math.radians(1))
            s.commanded_joints = list(map(math.radians, self.setpoint))
            if self.arm.actions and self.arm.actions[-1] == "lower":
                s.tool.position[2] += self.drift
            if self.sample_delay:
                old = time.time_ns() - int(self.sample_delay * 1e9)
                s.sampled_unix_nano = NS(root=str(old))
            return s

        async def execute(steps, purpose, expected_revision):
            self.commands.extend(steps)
            result = await FakeArm.run_job(self.arm, steps, purpose, expected_revision)
            self.arm.pose = (
                self.plan["hover"] if self.arm.actions[-1] == "lift" else self.start
            )
            return result

        self.arm.state = state
        self.arm.run_job = execute
        self.tick()
        self.task = asyncio.create_task(self.publish())

    def tick(self):
        for k, f in self.feeds.items():
            f.history.extend(
                (time.monotonic(), self.label if k == WRIST else None) for _ in range(4)
            )

    async def publish(self):
        while True:
            await asyncio.sleep(0.02)
            if time.monotonic() >= self.pause_until:
                self.tick()

    async def asyncTearDown(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def test_short_arc_reverses_to_original_setpoint(self):
        await cycle(self.arm, self.feeds, self.plan)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower", "release"])
        self.assertEqual(self.commands, [s.arms[ARM] for s in job(self.plan).steps])
        self.assertEqual(
            self.commands[2].goal.joints, list(map(math.radians, self.setpoint))
        )
        self.assertEqual(self.arm.width, 0.99)

    def full_plan(self):
        self.projection.position = [0.309, -0.024, 0.096]
        self.projection.joints = list(map(math.radians, [5, 25, -47, 96, -87]))
        return arc_plan(
            self.start, self.setpoint, self.projection, self.label, rise=74, degrees=14
        )

    async def test_full_arc_one_close_and_reverse(self):
        self.plan = self.full_plan()
        await cycle(self.arm, self.feeds, self.plan)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower", "release"])
        self.assertEqual(
            self.commands, [step.arms[ARM] for step in job(self.plan).steps]
        )

    async def test_full_arc_cannot_resume_stopped_grip(self):
        self.plan = self.full_plan()
        self.arm.width = 0.132
        with self.assertRaisesRegex(RuntimeError, "moved since teaching"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertFalse(self.arm.actions)

    async def test_full_arc_rejects_old_target_at_return(self):
        self.plan = self.full_plan()
        self.drift = 0.009
        with self.assertRaisesRegex(RuntimeError, "Missed lower"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertTrue(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower"])

    async def test_projection_selection_follows_id_and_wrist_limit(self):
        s = await self.arm.state()
        s.tool.quaternion = [0.0, 0.0, 0.0, 1.0]
        self.full_plan()

        async def preview(arm_id, choices):
            self.assertEqual(arm_id, ARM)
            self.assertEqual(len(choices), 16)
            answers = []
            for i in [15, 14, 13]:
                p = NS(**vars(self.projection))
                if i == 13:
                    p.joints = [*p.joints[:3], math.radians(99), p.joints[-1]]
                outcome = NS(kind="projected", within_tolerance=True, pose=p)
                answer = NS(status="projected", projection=NS(outcome=outcome))
                answers.append(NS(id=choices[i].id, answer=answer))
            return NS(results=answers)

        plan = await select_arc(
            NS(preview_poses=preview), s, self.start, self.label, True
        )
        self.assertEqual(plan["tilt_degrees"], 14)
        self.assertEqual(plan["rise_mm"], 74)

    async def test_no_wrench_under_wrist(self):
        self.label = None
        self.tick()
        server = NS(preview_poses=AsyncMock())
        with self.assertRaisesRegex(RuntimeError, "wrist label"):
            await prepare(server, self.arm, self.feeds)
        server.preview_poses.assert_not_awaited()
        self.assertFalse(self.arm.actions)

    async def test_bad_return_leaves_jaws_closed(self):
        self.drift = 0.005
        with self.assertRaisesRegex(RuntimeError, "Return uncertain"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower"])

    async def test_departure_from_path_stops_arm(self):
        self.drift = -0.005
        with self.assertRaisesRegex(RuntimeError, "checked path"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertTrue(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower"])

    async def test_changed_reference_blocks_start(self):
        self.label = (185, 150)
        self.tick()
        with self.assertRaisesRegex(RuntimeError, "label hidden"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertFalse(self.arm.actions)

    async def test_changed_holding_target_blocks_start(self):
        self.setpoint = [5, 50, -59, 96.5, -87]
        with self.assertRaisesRegex(RuntimeError, "Starting pose changed"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertFalse(self.arm.actions)

    def test_excessive_sag(self):
        with self.assertRaisesRegex(RuntimeError, "offset"):
            arc_plan(self.start, [5, 47, -59, 96.5, -87], self.projection, self.label)

    def test_projection_miss(self):
        self.projection.position_error_meters = 0.006
        with self.assertRaisesRegex(RuntimeError, "Projection missed"):
            arc_plan(self.start, self.setpoint, self.projection, self.label)

    def during_lift(self, seconds, event):
        """Hold the lift open for a while and trigger one event as it starts."""
        self.plan = self.full_plan()
        run = self.arm.run_job

        async def slow(steps, purpose, expected_revision):
            if purpose.endswith("lift"):
                self.arm.actions.append("lift started")
                event()
                await asyncio.sleep(seconds)
                self.arm.actions.pop()
                self.sample_delay = 0
            return await run(steps, purpose, expected_revision)

        self.arm.run_job = slow

    def pause_video(self, seconds):
        self.pause_until = time.monotonic() + seconds

    async def test_video_gap_during_lift_stops_without_tolerance(self):
        self.during_lift(1.0, lambda: self.pause_video(0.7))
        with self.assertRaisesRegex(RuntimeError, "stalled|recent wrist frames"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertTrue(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift started"])

    async def test_gap_tolerance_rides_through_a_short_video_gap(self):
        self.during_lift(1.0, lambda: self.pause_video(0.7))
        await cycle(self.arm, self.feeds, self.plan, 1.0)
        self.assertFalse(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower", "release"])

    async def test_gap_tolerance_still_stops_on_a_long_video_gap(self):
        self.during_lift(2.0, lambda: self.pause_video(1.8))
        with self.assertRaisesRegex(RuntimeError, "stalled|recent wrist frames"):
            await cycle(self.arm, self.feeds, self.plan, 1.0)
        self.assertTrue(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift started"])

    async def test_gap_tolerance_keeps_the_slip_check(self):
        def slip():
            self.label = (168, 190)

        self.during_lift(1.0, slip)
        with self.assertRaisesRegex(RuntimeError, "moved relative to the jaws"):
            await cycle(self.arm, self.feeds, self.plan, 1.0)
        self.assertTrue(self.arm.stopped)

    async def test_stale_feedback_during_lift(self):
        def stale():
            self.sample_delay = 0.9

        self.during_lift(0.5, stale)
        with self.assertRaisesRegex(RuntimeError, "feedback is stale"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertTrue(self.arm.stopped)

    async def test_gap_tolerance_rides_through_briefly_stale_feedback(self):
        def stale():
            self.sample_delay = 0.9

        self.during_lift(0.5, stale)
        await cycle(self.arm, self.feeds, self.plan, 1.0)
        self.assertFalse(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower", "release"])

    async def test_gap_tolerance_is_bounded(self):
        with self.assertRaisesRegex(RuntimeError, "Gap tolerance"):
            await cycle(self.arm, self.feeds, self.plan, 2.0)
        self.assertFalse(self.arm.actions)
        self.assertFalse(self.arm.stopped)

    def test_grasp_must_be_near_vertical(self):
        self.start["degrees_from_down"] = 3.2
        arc_plan(self.start, self.setpoint, self.projection, self.label)
        self.start["degrees_from_down"] = 6
        with self.assertRaisesRegex(RuntimeError, "vertical grasp"):
            arc_plan(self.start, self.setpoint, self.projection, self.label)

    def light_plan(self):
        self.label = None
        for feed in self.feeds.values():
            feed.history.clear()
        self.tick()
        self.projection.position = [0.309, -0.024, 0.096]
        self.projection.joints = list(map(math.radians, [5, 25, -47, 96, -87]))
        return arc_plan(
            self.start,
            self.setpoint,
            self.projection,
            None,
            rise=74,
            degrees=14,
            spot="light",
        )

    async def test_light_lifts_and_returns_without_a_badge(self):
        self.plan = self.light_plan()
        self.assertIsNone(self.plan["wrist_label"])
        await cycle(self.arm, self.feeds, self.plan)
        self.assertFalse(self.arm.stopped)
        self.assertEqual(self.arm.actions, ["close", "lift", "lower", "release"])
        self.assertEqual(self.arm.width, 0.99)

    async def test_light_still_stops_when_video_stalls(self):
        self.during_lift(1.0, lambda: self.pause_video(0.7))
        self.plan = self.light_plan()
        with self.assertRaisesRegex(RuntimeError, "stalled|recent wrist frames"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertTrue(self.arm.stopped)

    async def test_light_still_stops_when_the_jaws_change(self):
        self.plan = self.light_plan()
        self.arm.problem = "slip"
        with self.assertRaisesRegex(RuntimeError, "Jaw opening changed"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertTrue(self.arm.stopped)

    async def test_light_needs_something_between_the_jaws(self):
        self.plan = self.light_plan()
        self.arm.problem = "empty"
        with self.assertRaisesRegex(RuntimeError, "grasp is uncertain"):
            await cycle(self.arm, self.feeds, self.plan)
        self.assertEqual(self.arm.actions, ["close"])

    def test_wrench_cannot_drop_its_badge_check(self):
        with self.assertRaisesRegex(RuntimeError, "needs its badge"):
            arc_plan(self.start, self.setpoint, self.projection, None)

    def test_unknown_target_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "Wrong arm or object"):
            arc_plan(self.start, self.setpoint, self.projection, self.label, spot="cup")
