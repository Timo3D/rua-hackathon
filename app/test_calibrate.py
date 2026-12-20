"""Synthetic geometry and mocked read-only CLI checks."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from app import calibrate as c


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.pixels = np.array(
            [[x, y] for y in [30, 110, 190] for x in [40, 150, 260]], float
        )
        self.h = np.array([[0.7, 0.01, 100], [0.2, -0.6, 85], [0.001, -0.0002, 1]])
        self.xyz = np.column_stack([c.transform(self.h, self.pixels), np.ones(9)])

    def test_projection(self):
        model = c.fit(self.pixels, self.xyz, [320, 240])
        test = [121, 109]
        np.testing.assert_allclose(
            c.locate(model, test), c.transform(self.h, [test])[0], atol=1e-4
        )
        with self.assertRaises(ValueError):
            c.locate(model, [10, 10])

    def test_validation_point_mismatch(self):
        self.xyz[4, 0] += 5
        with self.assertRaisesRegex(ValueError, "Validation failed"):
            c.fit(self.pixels, self.xyz, [320, 240])

    def test_bad_data(self):
        for point in ([40, 30], [999, 22], [np.nan, 11]):
            self.pixels[4] = point
            with self.assertRaises(ValueError):
                c.fit(self.pixels, self.xyz, [320, 240])

    def test_tilted_plane(self):
        self.xyz[5, 2] += 10
        with self.assertRaises(ValueError):
            c.fit(self.pixels, self.xyz, [320, 240])

    def test_stability(self):
        start = {"revision": 1, "timestamp": 1, "joints": [0] * 5, "xyz_mm": [1, 2, 3]}
        end = start | {"timestamp": 2}
        c.stationary(start, end)
        for change in [
            {"revision": 2},
            {"joints": [0.02] * 5},
            {"timestamp": 1},
            {"xyz_mm": [2, 4, 6]},
        ]:
            with self.assertRaises(ValueError):
                c.stationary(start, end | change)

    def test_capture(self):
        def snapshot(command, action, name, flag, path):
            self.assertEqual(
                (command, action, name, flag), ("camera", "snapshot", c.WRIST, "--out")
            )
            c.cv2.imwrite(path, np.zeros((240, 320, 3), np.uint8))
            return {"captured_at_unix_ns": 2}

        first = {"revision": 1, "timestamp": 1, "joints": [0] * 5, "xyz_mm": [1, 2, 3]}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(c, "state", side_effect=[first, first | {"timestamp": 3}]),
            patch.object(c, "rua", side_effect=snapshot),
        ):
            folder = Path(tmp) / "sample"
            c.capture(folder, "wrist")
            for name in ["view.json", "points.html", "view.jpg"]:
                self.assertTrue((folder / name).is_file())
