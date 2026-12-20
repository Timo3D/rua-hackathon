"""Camera-only displacement checks, with no network or access to robot coordinates."""

import unittest
from concurrent.futures import Future

import cv2
from camera_watch import CameraWatch, changes, masks
from monitor import HERE, Monitor, mj
from test_monitor import InstantPicker
from test_vision import assessment
from vision import Vision


class CameraTests(unittest.TestCase):
    def setUp(self):
        self.ref = (HERE / "reference.jpg").read_bytes()
        self.view = masks(self.ref)
        self.current = self.view.copy()
        self.calls = []

        def capture():
            future = Future()
            future.set_result((b"current", self.current.copy()))
            return future

        def submit(*args):
            self.calls.append(args)
            return Future()

        self.camera = CameraWatch(self.ref, capture)
        self.vision = Vision(submit)
        model = mj.MjModel.from_xml_path(str(HERE / "objects.xml"))
        self.desk = Monitor(
            model, mj.MjData(model), InstantPicker(), self.vision, self.camera
        )
        self.desk.move({"vision": "auto"})

    def frames(self, *times):
        for t in times:
            self.desk.tick(t)
            self.desk.tick(t + 0.01)

    def test_coordinates_cannot_start_timer(self):
        self.desk.move({"name": "small_box", "sample": True})
        self.frames(0, 1, 2, 65)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.desk.timers)
        with self.assertRaises(ValueError):
            self.desk.move({"name": "small_box", "home": True})

    def test_identify_reset_and_cancel_without_pose_change(self):
        self.current["small_box"] = self.view["small_box"] * 0
        self.frames(0, 1, 2)
        self.assertFalse(self.desk.timers)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1], b"current")
        self.vision.pending.set_result(assessment())
        self.frames(3)
        self.assertEqual(self.desk.state["small_box"]["seconds"], 60)
        self.current["long_box"] = self.view["long_box"] * 0
        self.frames(5, 6)
        self.vision.pending.set_result(assessment(long_box="displaced"))
        self.frames(7)
        self.assertEqual(self.desk.state["small_box"]["seconds"], 56)
        self.current["small_box"] = cv2.flip(self.view["small_box"], 1)
        self.frames(9, 10)
        self.vision.pending.set_result(assessment(long_box="displaced"))
        self.frames(11)
        self.assertEqual(self.desk.state["small_box"]["seconds"], 60)
        self.assertEqual(self.desk.state["long_box"]["seconds"], 56)
        self.current = self.view.copy()
        self.frames(20, 21)
        self.vision.pending.set_result(assessment(small_box="home"))
        self.frames(22, 90)
        self.assertFalse(self.desk.timers)
        self.assertEqual(len(self.calls), 4)

    def test_one_return_uses_three_calls(self):
        self.desk.move({"name": "small_box", "sample": True})
        self.current["small_box"] = cv2.flip(self.view["small_box"], 1)
        self.frames(0, 1)
        self.vision.pending.set_result(assessment(pick="wait", grip="none"))
        self.frames(2, 61)
        self.assertEqual(len(self.calls), 1)
        self.frames(63)
        self.vision.pending.set_result(assessment())
        self.frames(64)
        self.assertEqual(self.desk.picker.name, "small_box")
        self.desk.place("small_box", self.desk.home["small_box"])
        self.current = self.view.copy()
        self.frames(65, 66)
        self.assertEqual(self.vision.kind, "verify")
        self.vision.pending.set_result(
            assessment(small_box="home", pick="wait", grip="none")
        )
        self.frames(67, 68, 120)
        self.assertFalse(self.desk.timers)
        self.assertFalse(self.vision.paused)
        self.assertEqual(len(self.calls), 3)

    def test_uncertainty_stops_calls(self):
        self.current["small_box"] = self.view["small_box"] * 0
        self.frames(0, 1)
        self.vision.pending.set_result(assessment(small_box="unclear"))
        self.frames(2, 3, 5, 80)
        self.assertTrue(self.vision.paused)
        self.assertFalse(self.desk.timers)
        self.assertEqual(len(self.calls), 1)

    def test_jitter_and_stability(self):
        for name in self.current:
            self.assertGreater(cv2.countNonZero(self.view[name]), 100)
            self.current[name] = cv2.dilate(self.view[name], None)
        self.assertFalse(changes(self.view, self.current))
        self.frames(0, 1)
        self.current["t_piece"] = self.view["t_piece"] * 0
        self.frames(2)
        self.current = self.view.copy()
        self.frames(3, 4)
        self.assertFalse(self.calls)
