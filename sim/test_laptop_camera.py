"""Synthetic-only checks for the IPU6 adapter. No camera access required."""

import unittest
from unittest.mock import Mock, patch

import cv2
import laptop_camera as camera
import numpy as np


class LaptopCameraTests(unittest.TestCase):
    def test_raw_padding_and_black_level(self):
        raw = np.full((camera.HEIGHT, camera.STRIDE), 64, dtype="<u2")
        raw[:, camera.WIDTH :] = 1023
        result = cv2.imdecode(
            np.frombuffer(camera.jpeg(raw), np.uint8), cv2.IMREAD_COLOR
        )
        self.assertEqual(result.shape, (604, 964, 3))
        self.assertFalse(result.any())

    def test_grbg_channel_order(self):
        raw = np.full((camera.HEIGHT, camera.STRIDE), 300, dtype="<u2")
        raw[:100:2, 1:101:2] = 1000
        raw[1:101:2, :100:2] = 64
        result = cv2.imdecode(
            np.frombuffer(camera.jpeg(raw), np.uint8), cv2.IMREAD_COLOR
        )
        blue, _, red = result[20, 20]
        self.assertGreater(red, 220)
        self.assertLess(blue, 10)

    @patch.object(camera, "available", return_value=True)
    def test_disconnect_closes_feed_and_unlocks_camera(self, _available):
        feed = Mock()
        feed.__iter__ = Mock(return_value=iter([b"test"]))
        handler = Mock()
        handler.wfile.write.side_effect = BrokenPipeError
        with patch.object(camera, "frames", return_value=feed):
            camera.preview(handler)
        handler.wfile.write.assert_called_once_with(b"\x00\x00\x00\x04test")
        feed.close.assert_called_once()
        self.assertFalse(camera.CAMERA_LOCK.locked())

    @patch.object(camera, "available", return_value=True)
    def test_second_preview_cannot_start_capture(self, _available):
        handler = Mock()
        with camera.CAMERA_LOCK, patch.object(camera, "frames") as frames:
            camera.preview(handler)
        handler.send_error.assert_called_once_with(409)
        frames.assert_not_called()
