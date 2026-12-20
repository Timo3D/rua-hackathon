"""Register tool features from a single home photograph to current wrist images."""

import json
import math
from dataclasses import dataclass

import cv2 as cv
import numpy as np

from app.calibrate import BASE
from app.feeds import ARM, ROBOT, WRIST
from app.restore import Pause
from app.wrist_geometry import Wrist

TAGS = {"light": 20, "screwdriver": 21, "tape": 22}


@dataclass
class Target:
    xy: np.ndarray
    rotation: float
    pixel: np.ndarray
    support: int

    def agrees(self, other, mm=3, degrees=5):
        return np.linalg.norm(self.xy - other.xy) <= mm and abs(
            math.remainder(self.rotation - other.rotation, 2 * math.pi)
        ) <= math.radians(degrees)


class Camera:
    def __init__(self, survey=None, plane_z=None):
        self.robot = Wrist()
        self.intrinsics = json.loads((BASE / "wrist-intrinsics.json").read_text())
        if self.intrinsics["camera"] != WRIST:
            raise Pause("Wrong wrist intrinsics")
        self.k = np.asarray(self.intrinsics["camera_matrix"], float)
        self.d = np.asarray(self.intrinsics["distortion"], float)
        self.boundary = None
        if survey:
            if (
                not survey.replace("_", "").replace("-", "").isalnum()
                or plane_z is None
                or not math.isfinite(plane_z)
            ):
                raise Pause("Supply a wrist survey name and measured landmark plane Z")
            self.register(
                json.loads((BASE / survey / "mapping.json").read_text()), plane_z
            )

    def register(self, mapping, z):
        """Solve the wrist mounting transform from surveyed base-frame landmarks."""
        if (mapping["arm"], mapping["robot"], mapping["camera"], mapping["size"]) != (
            ARM,
            ROBOT,
            WRIST,
            self.intrinsics["size"],
        ):
            raise Pause("Survey belongs to another camera or arm")
        pix = np.asarray(mapping["survey_pixels"], float)
        xy = np.asarray(mapping["survey_xyz_mm"], float)[:, :2]
        if (
            pix.shape != (9, 2)
            or xy.shape != (9, 2)
            or not np.isfinite([pix, xy]).all()
        ):
            raise Pause("Need nine surveyed landmarks")
        corners = [0, 2, 8, 6]
        world = np.c_[xy, np.full(9, z)]
        ok, rot, trans = cv.solvePnP(
            world[corners], pix[corners], self.k, self.d, flags=cv.SOLVEPNP_IPPE
        )
        if not ok:
            raise Pause("Wrist survey solve failed")
        camera_from_base = np.eye(4)
        camera_from_base[:3, :3] = cv.Rodrigues(rot)[0]
        camera_from_base[:3, 3] = trans.ravel()
        joints = mapping["view"]["joints"]
        measured = np.linalg.inv(camera_from_base @ self.robot.base_from_tool(joints))
        delta = np.linalg.inv(self.robot.tool_from_camera) @ measured
        if np.linalg.norm(delta[:3, 3]) > 30 or np.linalg.norm(
            cv.Rodrigues(delta[:3, :3])[0]
        ) > math.radians(15):
            raise Pause(
                "Survey disagrees with the camera mount. Check axes, height and point order."
            )
        self.robot.tool_from_camera = measured
        errors = np.linalg.norm(self.project(joints, pix, z) - xy, axis=1)
        if not np.isfinite(errors).all() or max(errors) > 3:
            raise Pause(f"Wrist survey exceeds 3 mm: {errors.round(2)}")
        self.boundary = xy[corners].astype(np.float32)

    def check_area(self, xy):
        if (
            self.boundary is not None
            and cv.pointPolygonTest(self.boundary, tuple(map(float, xy)), True) < 3
        ):
            raise Pause("Grasp outside measured workspace")

    def project(self, joints, pixels, z):
        return np.array(
            [
                self.robot.estimate_on_plane(joints, self.intrinsics, p, z)[:2]
                for p in pixels
            ]
        )

    def pixel(self, joints, xyz):
        t = np.linalg.inv(
            self.robot.base_from_tool(joints) @ self.robot.tool_from_camera
        )
        p = t[:3, :3] @ np.asarray(xyz) + t[:3, 3]
        if p[2] <= 0:
            raise Pause("Point behind camera")
        return cv.projectPoints(
            p.reshape(1, 3), np.zeros(3), np.zeros(3), self.k, self.d
        )[0].reshape(2)

    def validate(self, frame):
        if list(frame.shape[1::-1]) != self.intrinsics["size"]:
            raise Pause("Stream size differs from wrist calibration")


def tag(gray, number):
    params = cv.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv.aruco.CORNER_REFINE_SUBPIX
    detector = cv.aruco.ArucoDetector(
        cv.aruco.getPredefinedDictionary(cv.aruco.DICT_4X4_50), params
    )
    corners, ids, _ = detector.detectMarkers(
        cv.resize(gray, None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)
    )
    if ids is None:
        return None
    matches = [c for c, i in zip(corners, ids.flatten(), strict=True) if i == number]
    if len(matches) > 1:
        raise Pause("Duplicate tool tag")
    return (matches[0].reshape(4, 2) + 0.5) / 2 - 0.5 if matches else None


def features(gray):
    keys, desc = cv.SIFT_create(contrastThreshold=0.018).detectAndCompute(gray, None)
    if desc is None or len(keys) < 6:
        raise Pause("Too little texture for registration")
    return np.array([k.pt for k in keys]), desc


class Locator:
    def __init__(self, camera, name, reference, joints, grip, z):
        self.camera, self.name, self.z = camera, name, z
        camera.validate(reference)
        self.home = np.asarray(grip[:2], float)
        camera.check_area(self.home)
        gray = cv.cvtColor(reference, cv.COLOR_BGR2GRAY)
        self.marker = tag(gray, TAGS[name])
        if self.marker is not None:
            self.source = camera.project(joints, self.marker, z)
            if np.linalg.norm(self.source.mean(0) - self.home) > 65:
                raise Pause(f"{name} tag is too far from its taught home grasp")
        else:
            points, desc = features(gray)
            center = camera.pixel(joints, [*self.home, z])
            nearby = np.linalg.norm(points - center, axis=1) < 110
            xy = camera.project(joints, points[nearby], z)
            keep = np.linalg.norm(xy - self.home, axis=1) < 42
            self.source, self.desc = xy[keep], desc[nearby][keep]
            if len(self.source) < 6:
                raise Pause(
                    f"Too few features at {name} home. Add tag {TAGS[name]} and recapture."
                )

    def locate(self, frame, joints):
        self.camera.validate(frame)
        gray = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
        if self.marker is not None:
            corners = tag(gray, TAGS[self.name])
            if corners is None:
                raise Pause(f"{self.name} tag missing")
            src = self.source
            dst = self.camera.project(joints, corners, self.z)
        else:
            pixels, desc = features(gray)
            pairs = cv.BFMatcher().knnMatch(self.desc, desc, k=2)
            hits = {
                a.trainIdx: a.queryIdx
                for a, b in pairs
                if a.distance < 0.72 * b.distance
            }
            if len(hits) < 6:
                raise Pause(f"Missing reliable {self.name} matches")
            src = self.source[list(hits.values())]
            dst = self.camera.project(joints, pixels[list(hits)], self.z)
        affine, mask = cv.estimateAffinePartial2D(
            src, dst, method=cv.RANSAC, ransacReprojThreshold=2.0
        )
        if affine is None:
            raise Pause("No rigid tool match")
        keep = mask.ravel().astype(bool)
        if keep.sum() < (4 if self.marker is not None else max(6, 0.7 * len(src))):
            raise Pause("Ambiguous tool match")
        src, dst = src[keep], dst[keep]
        if np.linalg.norm(np.ptp(src, axis=0)) < 10:
            raise Pause("Matched features too close together")
        scale = np.linalg.norm(affine[:, 0])
        if not 0.93 < scale < 1.07:
            raise Pause("Inconsistent feature height or scale")
        r = affine[:, :2] / scale
        shift = dst.mean(0) - r @ src.mean(0)
        if np.max(np.linalg.norm(src @ r.T + shift - dst, axis=1)) > 2.5:
            raise Pause("Tool match residual too large")
        goal = r @ self.home + shift
        self.camera.check_area(goal)
        uv = self.camera.pixel(joints, [*goal, self.z])
        if (
            not np.isfinite(uv).all()
            or (uv < 0).any()
            or (uv >= self.camera.intrinsics["size"]).any()
        ):
            raise Pause("Grip point outside camera")
        return Target(goal, math.atan2(r[1, 0], r[0, 0]), uv, len(src))
