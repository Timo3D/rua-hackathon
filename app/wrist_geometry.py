"""SO-101 wrist geometry. All translations in mm, joint angles in radians."""

import argparse
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
URDF = Path(
    os.environ.get("SO101_URDF")
    or ROOT.parent / "rua/robots/so101/robot-soft-gripper-camera.urdf"
)
CHAIN = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")


def origin(joint):
    node = joint.find("origin")
    t = np.eye(4)
    if node is not None:
        t[:3, 3] = 1000 * np.fromstring(node.get("xyz", "0 0 0"), sep=" ")
        angles = np.fromstring(node.get("rpy", "0 0 0"), sep=" ")
        for axis, angle in zip(np.eye(3), angles, strict=True):
            t[:3, :3] = cv.Rodrigues(axis * angle)[0] @ t[:3, :3]
    return t


class Wrist:
    def __init__(self, path=URDF, lens_mm=16.0):
        joints = {j.get("name"): j for j in ET.parse(path).findall("joint")}
        self.chain = []
        self.limits = []
        for name in CHAIN:
            joint = joints[name]
            axis = np.fromstring(joint.find("axis").get("xyz"), sep=" ")
            self.chain.append((origin(joint), axis))
            self.limits.append(
                [float(joint.find("limit").get(k)) for k in ("lower", "upper")]
            )
        tool = joints["gripper_frame_joint"]
        board = joints["wrist_camera_board_joint"]
        if any(
            j.find("parent").get("link") != "gripper_link" or j.get("type") != "fixed"
            for j in (tool, board)
        ):
            raise ValueError("Expected tool and board fixed to the same gripper")
        self.gripper_from_tool = origin(tool)
        self.tool_from_board = np.linalg.inv(self.gripper_from_tool) @ origin(board)
        # Nominal RUA simulator lens offset. Board +Z forward, +Y toward jaws.
        self.tool_from_camera = self.tool_from_board.copy()
        self.tool_from_camera[:3, 3] += lens_mm * self.tool_from_board[:3, 2]

    def base_from_tool(self, radians):
        pose = np.eye(4)
        for (offset, axis), angle in zip(self.chain, radians, strict=True):
            pose = pose @ offset
            pose[:3, :3] = pose[:3, :3] @ cv.Rodrigues(axis * angle)[0]
        return pose @ self.gripper_from_tool

    def estimate_on_plane(self, radians, intrinsics, pixel, z_mm):
        """Nominal base coordinates for a point at known height. Diagnostic only."""
        uv = np.asarray(pixel, dtype=float)
        if (
            uv.shape != (2,)
            or not np.isfinite(uv).all()
            or (uv < 0).any()
            or (uv >= intrinsics["size"]).any()
            or not np.isfinite(z_mm)
        ):
            raise ValueError(
                "Need a valid original image pixel and finite plane height"
            )
        xy = cv.undistortPoints(
            uv.reshape(1, 1, 2),
            np.asarray(intrinsics["camera_matrix"]),
            np.asarray(intrinsics["distortion"]),
        ).reshape(2)
        camera = self.base_from_tool(radians) @ self.tool_from_camera
        ray = camera[:3, :3] @ np.r_[xy, 1.0]
        if ray[2] >= -1e-6 or camera[2, 3] <= z_mm:
            raise ValueError("Expected a downward ray and a plane below the camera")
        return camera[:3, 3] + ray * ((z_mm - camera[2, 3]) / ray[2])

    def tip_pixel(self, intrinsics):
        tip = np.linalg.inv(self.tool_from_camera)[:3, 3]
        if tip[2] <= 0:
            raise ValueError("Tool behind camera")
        pixels, _ = cv.projectPoints(
            tip.reshape(1, 3),
            np.zeros(3),
            np.zeros(3),
            np.asarray(intrinsics["camera_matrix"]),
            np.asarray(intrinsics["distortion"]),
        )
        return pixels.reshape(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sessions", nargs="*")
    parser.add_argument(
        "--plane",
        type=float,
        nargs=3,
        metavar=("U", "V", "Z_MM"),
        help="Estimate a pixel on a known horizontal plane in the saved view",
    )
    args = parser.parse_args()
    if args.plane and not args.sessions:
        parser.error("Specify a wrist session with --plane")
    base = ROOT / "obs/calibration"
    model = Wrist()
    print("Camera board in tool frame (mm)", model.tool_from_board[:3, 3].round(2))
    print("Nominal lens in tool frame (mm)", model.tool_from_camera[:3, 3].round(2))
    print("Nominal optical axis in tool frame", model.tool_from_camera[:3, 2].round(5))
    intrinsics = json.loads((base / "wrist-intrinsics.json").read_text())
    print("Predicted closed tip pixel", model.tip_pixel(intrinsics).round(1))
    for session in args.sessions:
        record = json.loads((base / session / "view.json").read_text())
        if any(record[k] != intrinsics[k] for k in ("camera", "size")):
            raise ValueError("Capture and intrinsics do not match")
        view = record["view"]
        tool = model.base_from_tool(view["joints"])
        if args.plane:
            u, v, z = args.plane
            estimate = model.estimate_on_plane(view["joints"], intrinsics, (u, v), z)
            print(session, "Unverified nominal XYZ (mm)", estimate.round(2))
        print(
            session,
            "RUA tool position difference (mm)",
            round(float(np.linalg.norm(tool[:3, 3] - view["xyz_mm"])), 4),
        )


if __name__ == "__main__":
    main()
