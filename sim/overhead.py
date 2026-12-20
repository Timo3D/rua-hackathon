"""Calibrated top camera for this simulated table only. No object pose queries."""

from dataclasses import dataclass

import cv2
import numpy as np
from mujoco_runtime import mujoco as mj

# Bounds of the upright props in the overhead view (horizontal, vertical).
FOOTPRINTS = {"small_box": (30, 40), "long_box": (25, 90), "t_piece": (80, 80)}
COLORS = {
    "small_box": ((0, 110, 95), (10, 255, 255)),
    "long_box": ((50, 95, 95), (94, 255, 255)),
    "t_piece": ((134, 70, 90), (170, 255, 255)),
}


@dataclass
class View:
    jpeg: bytes
    # Each label refers to one visible object in THIS frame only.
    markers: dict[str, tuple[str, np.ndarray]]


def solid_center(mask, name, scale):
    w, h = np.array(FOOTPRINTS[name]) / scale
    candidates = []
    for x, y, width, height, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if abs(width - w) > 2 or abs(height - h) > 2:
            continue
        if (
            x == 0
            or y == 0
            or x + width >= mask.shape[1]
            or y + height >= mask.shape[0]
        ):
            continue
        if name == "t_piece":
            # Its crossbar points left in this camera. A centroid would
            # systematically miss the stem, so match the silhouette instead.
            row, col = np.ogrid[:height, :width]
            template = (col < width / 4) | (abs(row + 0.5 - height / 2) <= height / 8)
            if np.mean(template != (mask[y : y + height, x : x + width] > 0)) > 0.06:
                continue
        elif area < 0.92 * width * height:
            continue
        candidates.append((x + width / 2, y + height / 2))
    return candidates[0] if len(candidates) == 1 else None


def ring_center(hsv, scale):
    # A 2 mm cream rim is easily lost to JPEG or erosion. Match both edges
    # on the original RGB render and reject solid whites and floor lines.
    mask = cv2.inRange(hsv, (0, 0, 175), (179, 75, 255))
    r = int(np.ceil(40 / scale)) + 2
    y, x = np.ogrid[-r : r + 1, -r : r + 1]
    distance = np.hypot(x, y) * scale
    template = ((distance >= 38) & (distance <= 40)).astype(np.uint8) * 255
    score = cv2.matchTemplate(mask, template, cv2.TM_CCORR_NORMED)
    _, best, _, (a, b) = cv2.minMaxLoc(score)
    if best < 0.61:
        return None
    score[max(b - r, 0) : b + r + 1, max(a - r, 0) : a + r + 1] = 0
    if score.max() >= 0.61:
        return None
    return a + r + 0.5, b + r + 0.5


def locate(bgr, center, span):
    height, width = bgr.shape[:2]
    scale = span * 1000 / height
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    points = {
        n: solid_center(cv2.inRange(hsv, *bounds), n, scale)
        for n, bounds in COLORS.items()
    }
    points["tape_roll"] = ring_center(hsv, scale)
    visible = sorted((p, n) for n, p in points.items() if p is not None)
    markers = {}
    annotated = bgr.copy()
    for letter, ((u, v), name) in zip("ABCD", visible, strict=False):
        xy = center + np.array([height / 2 - v, width / 2 - u]) * scale / 1000
        markers[letter] = (name, xy)
        pt = (int(u), int(v))
        cv2.circle(annotated, pt, 13, (25, 30, 34), -1, cv2.LINE_AA)
        cv2.circle(annotated, pt, 13, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(
            annotated,
            letter,
            (pt[0] - 7, pt[1] + 7),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
    ok, jpeg = cv2.imencode(".jpg", annotated)
    if not ok:
        raise ValueError("No overhead frame")
    return View(jpeg.tobytes(), markers)


class Overhead:
    def __init__(self, model, data):
        self.model, self.data = model, data
        camera = model.camera("desk_top")
        if model.cam_projection[camera.id] != 1 or not np.allclose(
            camera.quat, [2**-0.5, 0, 0, -(2**-0.5)]
        ):
            raise ValueError("Unexpected overhead camera calibration")
        self.center = camera.pos[:2].copy()
        self.span = float(camera.fovy[0])
        self.renderer = None

    def __call__(self):
        if self.renderer is None:
            self.renderer = mj.Renderer(self.model, 480, 640)
        self.renderer.update_scene(self.data, camera="desk_top")
        return locate(
            cv2.cvtColor(self.renderer.render(), cv2.COLOR_RGB2BGR),
            self.center,
            self.span,
        )

    def close(self):
        if self.renderer:
            self.renderer.close()
