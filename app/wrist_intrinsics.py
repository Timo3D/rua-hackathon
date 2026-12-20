"""Estimate wrist camera intrinsics from saved ChArUco detections, offline."""

import argparse
import json

import cv2 as cv
import numpy as np

from app.calibrate import BASE
from app.feeds import WRIST


def fit(sessions):
    if len(set(sessions)) < 5 or len(set(sessions)) != len(sessions):
        raise ValueError("Use at least five distinct views")
    objects, pixels = [], []
    for session in sessions:
        view = json.loads((BASE / session / "view.json").read_text())
        board = json.loads((BASE / session / "charuco.json").read_text())
        if view["camera"] != WRIST or view["size"] != [320, 240]:
            raise ValueError("Expected the same 320x240 wrist camera")
        if board["display_mm"] != {"width": 139, "height": 99}:
            raise ValueError("Expected the 139 by 99 mm screen pattern")
        pixels.append(np.float32(board["pixels"]))
        objects.append(
            np.float32(np.c_[board["board_xy_mm"], np.zeros(len(pixels[-1]))])
        )

    def solve(indices):
        return cv.calibrateCamera(
            [objects[i] for i in indices],
            [pixels[i] for i in indices],
            (320, 240),
            None,
            None,
            flags=cv.CALIB_FIX_K3 | cv.CALIB_ZERO_TANGENT_DIST,
        )[:3]

    indices = range(len(sessions))
    rms, matrix, distortion = solve(indices)
    checks = {}
    for i in indices:
        _, k, d = solve([j for j in indices if j != i])
        ok, rotation, translation = cv.solvePnP(objects[i], pixels[i], k, d)
        if not ok:
            raise ValueError(f"Cannot recover board pose in {sessions[i]}")
        projected, _ = cv.projectPoints(objects[i], rotation, translation, k, d)
        delta = projected.reshape(-1, 2) - pixels[i]
        checks[sessions[i]] = {
            "rms_px": float(np.sqrt(np.mean(np.sum(delta**2, axis=1)))),
            "focal_px": [float(k[0, 0]), float(k[1, 1])],
        }
    return {
        "camera": WRIST,
        "size": [320, 240],
        "camera_matrix": matrix.tolist(),
        "distortion": distortion.ravel().tolist(),
        "rms_px": rms,
        "leave_one_view_out": checks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sessions", nargs="+")
    result = fit(parser.parse_args().sessions)
    output = BASE / "wrist-intrinsics.json"
    output.write_text(json.dumps(result, indent=2, allow_nan=False))
    print(output)
