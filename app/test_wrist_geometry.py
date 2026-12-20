import unittest

import numpy as np

from app.wrist_geometry import Wrist


class WristTests(unittest.TestCase):
    def setUp(self):
        self.model = Wrist()
        self.q = [0.03771748, -1.18542224, 0.63920365, 1.72690102, -1.10874557]
        self.intrinsics = {
            "size": [320, 240],
            "camera_matrix": [[242.0, 0, 157], [0, 243.0, 125], [0, 0, 1]],
            "distortion": [0.077, -0.029, 0.0, 0.0, 0.0],
        }

    def test_recorded_tool_position(self):
        xyz = self.model.base_from_tool(self.q)[:3, 3]
        np.testing.assert_allclose(xyz, [152.206, -3.402, 104.380], atol=0.001)

    def test_board_offset_and_tilt(self):
        np.testing.assert_allclose(
            self.model.tool_from_board[:3, 3], [-3.49, 70.57, -108.9], atol=0.01
        )
        self.assertAlmostEqual(
            np.degrees(np.arccos(self.model.tool_from_camera[2, 2])), 25, places=3
        )

    def test_nominal_tip_round_trip(self):
        uv = self.model.tip_pixel(self.intrinsics)
        tip = self.model.base_from_tool(self.q)[:3, 3]
        result = self.model.estimate_on_plane(self.q, self.intrinsics, uv, tip[2])
        np.testing.assert_allclose(result, tip, atol=1e-5)

    def test_invalid_projection(self):
        for uv, z in [([320, 240], 0), ([100, 120], 1000), ([np.nan, 80], 0)]:
            with self.assertRaises(ValueError):
                self.model.estimate_on_plane(self.q, self.intrinsics, uv, z)
