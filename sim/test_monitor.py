"""Run with the RUA checkout's Python and examples/mujoco_sim on PYTHONPATH."""

import unittest

from monitor import HERE, HOME, Monitor, mj


class InstantPicker:
    """Scheduler test double. The full arm runs in test_pick.py."""

    name = phase = None
    path = ()
    external = False

    def plan(self, name, source, dest):
        self.name = name
        self.destination = dest.copy()

    def finish(self):
        self.name = None


class ReturnTests(unittest.TestCase):
    def setUp(self):
        model = mj.MjModel.from_xml_path(str(HERE / "objects.xml"))
        self.desk = Monitor(model, mj.MjData(model), InstantPicker())

    def advance(self, now):
        desk = self.desk
        for _ in range(8):
            desk.tick(now)
            if not desk.picker.name:
                return
            desk.place(desk.picker.name, desk.picker.destination)
        self.fail("Return queue did not drain")

    def test_gesture_requires_current_displaced_target(self):
        desk = self.desk
        with self.assertRaises(ValueError):
            desk.move({"name": "small_box", "home": True, "gesture": [130, 100]})
        desk.move({"name": "small_box", "sample": True})
        self.advance(0)
        with self.assertRaises(ValueError):
            desk.move({"name": "small_box", "home": True, "gesture": [130, 100]})
        desk.move({"name": "small_box", "home": True, "gesture": [175, 170]})
        self.advance(1)
        self.assertIsNone(desk.state["small_box"]["seconds"])

    def test_independent_timers(self):
        desk = self.desk
        for name, x, y in [
            ("small_box", 175, 170),
            ("long_box", 255, 15),
            ("tape_roll", 220, -170),
            ("t_piece", 335, -80),
        ]:
            desk.move({"name": name, "x": x, "y": y})
        self.advance(0)
        desk.move({"name": "small_box", "x": 190, "y": 160})
        desk.move({"name": "t_piece", "home": True})
        self.advance(20)
        self.assertIsNone(desk.state["t_piece"]["seconds"])
        self.advance(60)
        self.assertEqual(desk.state["small_box"]["seconds"], 20)
        for name in ("long_box", "tape_roll"):
            self.assertIsNone(desk.state[name]["seconds"])
        self.advance(80)
        for name in HOME:
            self.assertIsNone(desk.state[name]["seconds"])

    def block_red(self):
        desk = self.desk
        desk.move({"name": "small_box", "x": 190, "y": 170})
        self.advance(0)
        desk.move({"name": "long_box", "x": 130, "y": 100})
        self.advance(30)
        self.assertEqual(desk.state["small_box"]["waiting_for"], ["long_box"])
        return desk

    def test_blocker_returns_before_dependent(self):
        desk = self.block_red()
        self.advance(60)
        self.assertEqual(desk.state["small_box"]["seconds"], 0)
        self.assertEqual(desk.state["long_box"]["seconds"], 30)
        self.advance(90)
        for name in HOME:
            self.assertIsNone(desk.state[name]["seconds"])

    def test_blocker_leaves_early(self):
        desk = self.block_red()
        desk.move({"name": "long_box", "x": 255, "y": 15})
        self.advance(45)
        self.assertEqual(desk.state["small_box"]["waiting_for"], [])
        self.assertEqual(desk.state["small_box"]["seconds"], 15)
        self.advance(60)
        self.assertIsNone(desk.state["small_box"]["seconds"])

    def test_blocker_leaves_after_deadline(self):
        desk = self.block_red()
        self.advance(60)
        self.assertEqual(desk.state["small_box"]["seconds"], 0)
        self.assertEqual(desk.state["small_box"]["x"], 190)
        desk.move({"name": "long_box", "x": 255, "y": 15})
        self.advance(61)
        self.assertIsNone(desk.state["small_box"]["seconds"])

    def test_swap_waits_for_both_timers(self):
        desk = self.block_red()
        desk.move({"name": "small_box", "x": 250, "y": 90})
        self.advance(40)
        self.advance(90)
        self.assertEqual(desk.state["long_box"]["waiting_for"], ["small_box"])
        self.assertEqual(desk.state["small_box"]["seconds"], 10)
        self.advance(100)
        for name in HOME:
            self.assertIsNone(desk.state[name]["seconds"])

    def test_manual_home_queues_but_overlap_is_rejected(self):
        desk = self.block_red()
        with self.assertRaises(ValueError):
            desk.move({"name": "small_box", "x": 130, "y": 100})
        desk.move({"name": "small_box", "home": True})
        self.advance(35)
        self.assertEqual(desk.state["small_box"]["seconds"], 0)
        desk.move({"name": "long_box", "home": True})
        self.advance(36)
        self.assertIsNone(desk.state["small_box"]["seconds"])


if __name__ == "__main__":
    unittest.main()
