"""Offline physics tests using the simulator's resolved arm description."""

import unittest
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

import run
from monitor import HERE, HOME, Monitor, Picker, mj
from overhead import Overhead
from vision import GRIPS, Assessment, PickAction, PlaceAction, Vision


class PickTests(unittest.TestCase):
    def setUp(self):
        config = run.load_server_arms(Path("/tmp/hebbian-server"))
        scene = ET.parse(run.MujocoSettings().environment)
        ET.SubElement(scene.getroot(), "include", file=str(HERE / "objects.xml"))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.xml"
            scene.write(path)
            model, data = run.build_scene(config, run.MujocoSettings(environment=path))
        model.actuator_gainprm[:] = 0
        model.actuator_biasprm[:] = 0
        self.arm = Picker(model, data)
        self.desk = Monitor(model, data, self.arm)
        mj.set_mjcb_control(self.arm.control)
        self.addCleanup(mj.set_mjcb_control, None)
        mj.mj_step(model, data, nstep=120)

    def drain(self, now):
        picks = []
        self.desk.tick(now)
        for _ in range(2500):
            if not self.arm.name:
                break
            if self.arm.phase == "Carry" and (not picks or self.arm.name != picks[-1]):
                picks.append(self.arm.name)
                self.assertGreater(self.desk.state[self.arm.name]["height"], 35)
            mj.mj_step(self.desk.model, self.desk.data, nstep=4)
            self.desk.tick(now)
        self.assertFalse(self.desk.errors)
        self.assertFalse(self.desk.timers)
        return picks

    def test_soft_limit_after_idle(self):
        self.arm.data.qpos[-5] = self.arm.model.jnt_range[-5, 0] - 0.0001
        self.desk.move({"name": "small_box", "sample": True})
        self.desk.tick(0)
        self.assertEqual(self.drain(60), ["small_box"])

    def test_each_grasp(self):
        for name in HOME:
            with self.subTest(name=name):
                self.desk.move({"name": name, "sample": True})
                self.desk.tick(0)
                self.assertEqual(self.drain(60), [name])

    def lift_from_marker(self):
        # Use an unsaved position and check that IK receives the camera estimate.
        top = Overhead(self.arm.model, self.arm.data)
        self.addCleanup(top.close)
        desk = self.desk
        desk.move({"name": "long_box", "x": 218, "y": 33})
        mj.mj_step(desk.model, desk.data, nstep=20)
        vision = Vision(lambda task: Future(), top)
        desk.vision = vision
        vision.command("auto")
        desk.tick(0)
        desk.tick(61)
        marker = next(
            k for k, (obj, _) in vision.view.markers.items() if obj == "long_box"
        )
        labels = {n: "displaced" if n == "long_box" else "home" for n in HOME}
        vision.pending.set_result(
            PickAction(
                **labels,
                pick="long_box",
                grip=GRIPS["long_box"],
                action="pick_and_lift",
                marker=marker,
            )
        )

        with patch.object(self.arm, "plan", wraps=self.arm.plan) as plan:
            desk.tick(62)
            self.assertIs(plan.call_args.args[1], vision.source[1])
        for _ in range(2500):
            mj.mj_step(desk.model, desk.data, nstep=4)
            desk.tick(63)
            if self.arm.holding:
                break
        self.assertTrue(self.arm.holding)
        self.assertEqual(vision.kind, "place")
        mj.mj_step(desk.model, desk.data, nstep=300)
        desk.tick(64)
        self.assertGreater(desk.state["long_box"]["height"], 35)
        self.assertLess(abs(desk.state["long_box"]["x"] - 218), 3)
        return vision

    def test_overhead_pick_waits_for_place(self):
        vision = self.lift_from_marker()
        vision.pending.set_result(PlaceAction(action="place_home", held="long_box"))
        self.assertEqual(self.drain(65), ["long_box"])
        self.desk.tick(66)
        self.assertEqual(vision.kind, "verify")

    def test_refused_transfer_can_be_put_back(self):
        vision = self.lift_from_marker()
        vision.pending.set_result(PlaceAction(action="wait", held="unclear"))
        self.desk.tick(65)
        self.assertTrue(vision.paused and self.arm.holding)
        self.desk.move({"vision": "put_back"})
        for _ in range(2500):
            mj.mj_step(self.arm.model, self.arm.data, nstep=4)
            self.desk.tick(66)
            if not self.arm.name:
                break
        self.assertIsNone(self.arm.name)
        self.assertTrue(vision.paused)
        self.assertEqual(vision.calls, 2)
        box = self.desk.state["long_box"]
        self.assertLess(abs(box["x"] - 218), 4)
        self.assertLess(abs(box["y"] - 33), 4)
        self.assertEqual(box["height"], 10)

    def test_overhead_localizes_all_four_shapes(self):
        top = Overhead(self.arm.model, self.arm.data)
        self.addCleanup(top.close)
        positions = {
            "small_box": (183, 152),
            "long_box": (218, 33),
            "tape_roll": (140, -151),
            "t_piece": (240, -105),
        }
        for name, (x, y) in positions.items():
            self.desk.move({"name": name, "x": x, "y": y})
        mj.mj_step(self.arm.model, self.arm.data, nstep=20)
        view = top()
        self.assertEqual(len(view.markers), 4)
        for name, xy in view.markers.values():
            self.assertLess(max(abs(xy * 1000 - positions[name])), 1)

    def test_vision_pick_and_verify(self):
        calls = []

        def submit(task):
            calls.append(task)
            plan = len(calls) == 1
            future = Future()
            future.set_result(
                Assessment(
                    small_box="displaced" if plan else "home",
                    long_box="home",
                    tape_roll="home",
                    t_piece="home",
                    grip="short_sides" if plan else "none",
                    pick="small_box" if plan else "wait",
                )
            )
            return future

        self.desk.vision = Vision(submit)
        self.desk.vision.command("auto")
        self.desk.move({"name": "small_box", "sample": True})
        self.desk.tick(0)
        self.desk.tick(60)
        self.assertIsNone(self.arm.name)
        self.assertEqual(self.drain(61), ["small_box"])
        self.desk.tick(62)
        self.assertEqual(len(calls), 2)
        self.assertIsNone(self.desk.vision.verify)
        self.assertFalse(self.desk.vision.paused)

    def test_four_expired_timers(self):
        for name in HOME:
            self.desk.move({"name": name, "sample": True})
        self.desk.tick(0)
        self.assertEqual(self.drain(60), list(HOME))

    def test_swap_uses_buffer(self):
        self.desk.move({"name": "small_box", "sample": True})
        self.desk.move({"name": "long_box", "x": 130, "y": 100})
        self.desk.move({"name": "small_box", "x": 250, "y": 90})
        self.desk.tick(0)
        self.assertEqual(self.drain(60), ["long_box", "small_box", "long_box"])

    def test_unreachable_stays_put(self):
        self.desk.move({"name": "small_box", "x": 360, "y": 200})
        self.desk.tick(0)
        self.desk.tick(60)
        self.assertEqual(self.desk.errors["small_box"], "Out of reach")
        self.assertEqual(self.desk.state["small_box"]["x"], 360)
        self.assertIsNone(self.arm.name)


if __name__ == "__main__":
    unittest.main()
