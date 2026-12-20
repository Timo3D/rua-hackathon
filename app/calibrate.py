"""Read-only RUA calibration for one fixed camera view of a flat work surface."""

import argparse
import json
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from app.feeds import API, ARM, CLI, ROBOT, TOP, WRIST

BASE = Path(__file__).resolve().parents[1] / "obs/calibration"
CAMERAS = {"wrist": WRIST, "overhead": TOP}


def rua(*args):
    data = subprocess.check_output(
        [CLI, *args, "--api-url", API, "--robot", ROBOT], timeout=15
    )
    return json.loads(data)


def state():
    (arm,) = rua("state", "--raw")["arms"]
    if (
        arm["arm"] != ARM
        or arm["mode"] not in ("holding", "disabled")
        or arm.get("fault")
    ):
        raise ValueError("Expected stationary robot 20 with no fault")
    stamp = int(arm["sampled_unix_nano"])
    if abs(time.time_ns() - stamp) > 3_000_000_000:
        raise ValueError("Stale feedback or clock mismatch")
    return {
        "timestamp": stamp,
        "joints": arm["measured_joints"],
        "xyz_mm": (np.asarray(arm["tool"]["position"]) * 1000).tolist(),
        "revision": arm["revision"],
        "opening": arm["gripper_opening"],
    }


def stationary(first, last):
    if (
        first["revision"] != last["revision"]
        or first["timestamp"] >= last["timestamp"]
        or np.max(np.abs(np.subtract(first["joints"], last["joints"]))) > 0.003
        or np.linalg.norm(np.subtract(first["xyz_mm"], last["xyz_mm"])) > 1.5
    ):
        raise ValueError("Arm moved, revision changed or feedback stalled")


def capture(folder, camera):
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / "view.jpg"
    before = state()
    info = rua("camera", "snapshot", CAMERAS[camera], "--out", str(path))
    after = state()
    stationary(before, after)
    when = int(info["captured_at_unix_ns"])
    if not before["timestamp"] <= when <= after["timestamp"]:
        raise ValueError("Frame outside stationary sample interval. Recapture.")
    frame = cv2.imread(str(path))
    if frame is None:
        raise ValueError("Unreadable camera frame")
    record = {
        "robot": ROBOT,
        "arm": ARM,
        "camera": CAMERAS[camera],
        "view": after,
        "captured_ns": when,
        "size": list(frame.shape[1::-1]),
    }
    (folder / "view.json").write_text(json.dumps(record, indent=2))
    (folder / "points.html").write_bytes(
        Path(__file__).with_name("points.html").read_bytes()
    )
    print(path, record["size"], "tool mm", np.round(after["xyz_mm"], 2))


def measure(folder, number):
    first = state()
    time.sleep(0.35)
    last = state()
    stationary(first, last)
    with (folder / f"point-{number}.json").open("x") as out:
        json.dump(last, out, indent=2)
    print(number, "measured mm", np.round(last["xyz_mm"], 2))


def transform(matrix, points):
    p = np.column_stack([points, np.ones(len(points))]) @ matrix.T
    if not np.isfinite(p).all() or np.min(p[:, 2]) * np.max(p[:, 2]) <= 0:
        raise ValueError("Invalid projection")
    return p[:, :2] / p[:, 2, None]


def fit(pixels, xyz, size):
    """Fit four corners of a 3x3 grid. Validate the five remaining landmarks."""
    uv, xyz = np.asarray(pixels, float), np.asarray(xyz, float)
    if (
        uv.shape != (9, 2)
        or xyz.shape != (9, 3)
        or not np.isfinite(uv).all()
        or not np.isfinite(xyz).all()
    ):
        raise ValueError("Need nine finite image and tool measurements")
    if (uv < 0).any() or (uv >= size).any():
        raise ValueError("Point outside camera image")
    if np.ptp(xyz[:, 2]) > 3:
        raise ValueError("Tool readings vary by more than 3 mm in height")
    xy = xyz[:, :2]
    for pts, minimum in [(uv, 8), (xy, 10)]:
        if any(
            np.linalg.norm(a - b) < minimum for i, a in enumerate(pts) for b in pts[:i]
        ):
            raise ValueError("Landmarks too close together")
        corners = pts[[0, 2, 8, 6]].astype(np.float32)
        if (
            not cv2.isContourConvex(corners)
            or cv2.pointPolygonTest(corners, tuple(pts[4]), False) <= 0
        ):
            raise ValueError("Check grid order and spread")
    # Four corners define a plane. Keep all five other readings out of the fit.
    ids = [0, 2, 8, 6]
    matrix, _ = cv2.findHomography(uv[ids], xy[ids], 0)
    if matrix is None or np.linalg.matrix_rank(matrix) != 3:
        raise ValueError("Degenerate calibration")
    errors = np.linalg.norm(transform(matrix, uv) - xy, axis=1)[[1, 3, 4, 5, 7]]
    if errors.max() > 3:
        raise ValueError(f"Validation failed. Held-out errors in mm: {errors.round(2)}")
    return {
        "pixel_to_xy_mm": matrix.tolist(),
        "boundary_px": uv[ids].tolist(),
        "validation_errors_mm": errors.tolist(),
        "tool_z_mm": float(np.median(xyz[:, 2])),
    }


def locate(cal, pixel):
    if (
        not np.isfinite(pixel).all()
        or cv2.pointPolygonTest(
            np.float32(cal["boundary_px"]), tuple(map(float, pixel)), False
        )
        < 0
    ):
        raise ValueError("Outside calibrated area")
    return transform(np.asarray(cal["pixel_to_xy_mm"]), [pixel])[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", help="New folder name under obs/calibration")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--capture", choices=CAMERAS)
    actions.add_argument("--measure", type=int, choices=range(1, 10))
    actions.add_argument("--fit", type=Path, metavar="PIXELS.json")
    actions.add_argument("--check", nargs=2, type=float, metavar=("U", "V"))
    args = parser.parse_args()
    if not args.session.replace("-", "").replace("_", "").isalnum():
        parser.error("Use a simple session name")
    folder = BASE / args.session
    if args.capture:
        capture(folder, args.capture)
        return
    view = json.loads((folder / "view.json").read_text())
    if args.measure:
        measure(folder, args.measure)
    elif args.fit:
        pixels = json.loads(args.fit.read_text())
        if pixels["session"] != args.session:
            parser.error("Points from a different session")
        xyz = [
            json.loads((folder / f"point-{i}.json").read_text())["xyz_mm"]
            for i in range(1, 10)
        ]
        calibration = fit(pixels["points"], xyz, view["size"])
        calibration.update(survey_pixels=pixels["points"], survey_xyz_mm=xyz)
        with (folder / "mapping.json").open("x") as out:
            json.dump(view | calibration, out, indent=2)
        print("Held-out errors (mm)", np.round(calibration["validation_errors_mm"], 2))
    else:
        print(
            "Reference image XY (mm)",
            locate(json.loads((folder / "mapping.json").read_text()), args.check),
        )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError, KeyError) as exc:
        raise SystemExit(f"Calibration stopped: {exc}") from None
