"""Measure the 5 by 7 ChArUco screen in a saved wrist view. No motion."""

import argparse
import json

import cv2 as cv
import numpy as np

from app.calibrate import BASE, transform
from app.feeds import WRIST


def detect(frame):
    # At 320x240 the markers span only about 18 pixels each.
    p = cv.aruco.DetectorParameters()
    p.perspectiveRemovePixelPerCell = 8
    p.perspectiveRemoveIgnoredMarginPerCell = 0.25
    p.errorCorrectionRate = 1
    dictionary = cv.aruco.getPredefinedDictionary(cv.aruco.DICT_4X4_50)
    board = cv.aruco.CharucoBoard((5, 7), 1, 0.75, dictionary)
    detector = cv.aruco.CharucoDetector(board, detectorParams=p)
    large = cv.resize(frame, None, fx=3, fy=3, interpolation=cv.INTER_CUBIC)
    pts, ids, _, markers = detector.detectBoard(large)
    if ids is None or len(ids) < 12 or not set(markers.flatten()).issubset(range(17)):
        raise ValueError("No usable 5 by 7 board")
    xy = board.getChessboardCorners()[ids.flatten(), :2]
    uv = (pts.reshape(-1, 2) + 0.5) / 3 - 0.5
    matrix, _ = cv.findHomography(xy, uv, 0)
    if matrix is None:
        raise ValueError("Degenerate view")
    errors = np.linalg.norm(transform(matrix, xy) - uv, axis=1)
    if errors.max() > 2:
        raise ValueError("Board not consistent with a plane within 2 pixels")
    return {
        "marker_ids": sorted(markers.flatten().tolist()),
        "corner_ids": ids.flatten().tolist(),
        "pixels": uv.tolist(),
        "board_squares": xy.tolist(),
        "fit_rms_px": float(np.sqrt(np.mean(errors**2))),
        "max_error_px": float(errors.max()),
        "board_squares_to_pixels": matrix.tolist(),
    }


def measure(result, width, height):
    """OpenCV board X spans five squares, Y spans seven in the rotated image."""
    if not np.isfinite([width, height]).all() or min(width, height) <= 0:
        raise ValueError("Expected positive physical dimensions")
    pitch = np.array([height / 5, width / 7])
    matrix = np.diag([*pitch, 1]) @ np.linalg.inv(result["board_squares_to_pixels"])
    return {
        "display_mm": {"width": width, "height": height},
        "board_pitch_xy_mm": pitch.tolist(),
        "board_xy_mm": (np.asarray(result["board_squares"]) * pitch).tolist(),
        "pixels_to_board_mm": (matrix / matrix[2, 2]).tolist(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session")
    parser.add_argument(
        "--width-mm", type=float, help="Physical width of seven squares without margins"
    )
    parser.add_argument(
        "--height-mm",
        type=float,
        help="Physical height of five squares without margins",
    )
    args = parser.parse_args()
    if args.height_mm is not None and args.width_mm is None:
        parser.error("Provide width with height")
    if not args.session.replace("-", "").replace("_", "").isalnum():
        parser.error("Invalid session")
    folder = BASE / args.session
    view = json.loads((folder / "view.json").read_text())
    frame = cv.imread(str(folder / "view.jpg"), cv.IMREAD_GRAYSCALE)
    if (
        view["camera"] != WRIST
        or frame is None
        or list(frame.shape[::-1]) != view["size"]
    ):
        parser.error("Need an original wrist capture")
    result = detect(frame)
    if args.width_mm is not None:
        if not np.isfinite(args.width_mm) or args.width_mm <= 0:
            parser.error("Expected positive width")
        if args.height_mm is None:
            result["square_mm"] = args.width_mm / 7
        else:
            result.update(measure(result, args.width_mm, args.height_mm))
    (folder / "charuco.json").write_text(json.dumps(result, indent=2))
    print(len(result["marker_ids"]), "markers,", len(result["corner_ids"]), "corners")
    print(
        "Planar fit in pixels, RMS {:.3f}, maximum {:.3f}".format(
            result["fit_rms_px"], result["max_error_px"]
        )
    )


if __name__ == "__main__":
    main()
