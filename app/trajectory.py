"""Plan a rigid transfer from an observed grasp to the taught release."""

import math
from dataclasses import dataclass

import numpy as np

from app.feeds import ARM
from app.restore import Pause


@dataclass
class Plan:
    approach: list
    descend: list
    lift: list
    carry: list
    release: list
    retreat: list


def yaw(pose):
    return math.atan2(pose[1, 0], pose[0, 0])


def tilt(pose):
    x, y = pose[:2, 3]
    direction = np.array([x - 38.8353, y])
    return math.atan2(pose[:2, 2] @ direction / np.linalg.norm(direction), -pose[2, 2])


def move(q):
    return {
        "goal": {"joints_degrees": np.degrees(q).round(4).tolist()},
        "max_joint_speed_degrees_per_second": 12,
    }


def jaws(value):
    return {"gripper_opening": value}


class Planner:
    def __init__(self, robot, poses):
        self.robot = robot
        self.poses = poses
        lower, upper = np.array(robot.limits).T
        self.lo, self.hi = lower + 0.002, upper - 0.002

    def taught(self, name):
        pose = self.poses[name]
        if pose["arm"] != ARM:
            raise Pause("Wrong arm for taught pose")
        q = np.radians(pose["joints_degrees"])
        if q.shape != (5,) or not np.isfinite(q).all():
            raise Pause("Invalid taught joints")
        return q

    def grip(self, name):
        return self.robot.base_from_tool(
            self.taught(name + "-grip" if name + "-grip" in self.poses else name)
        )

    def solve(self, seed, xyz, angle, lean):
        """Bounded damped least squares for XYZ, closing axis and radial tilt."""

        def residual(q):
            p = self.robot.base_from_tool(q)
            return np.r_[
                p[:3, 3] - xyz,
                60 * math.remainder(yaw(p) - angle, 2 * math.pi),
                80 * (tilt(p) - lean),
            ]

        q = np.clip(seed, self.lo, self.hi)
        for _ in range(45):
            err = residual(q)
            if np.linalg.norm(err) < 0.35:
                return q
            jac = np.column_stack(
                [(residual(q + d) - err) / 1e-5 for d in np.eye(5) * 1e-5]
            )
            dq = np.linalg.solve(jac.T @ jac + 0.1 * np.eye(5), jac.T @ err)
            q = np.clip(q - np.clip(dq, -0.18, 0.18), self.lo, self.hi)
        raise Pause("No reachable grasp at this position and orientation")

    def column(self, seed, xyz, angle, lean):
        # Solve bottom to top. Keep the tool lateral position and roll fixed.
        column = []
        for dz in (0, 15, 35, 55, 70):
            for adjustment in (0, 2, -2, 5, -5, 9, -9, 13, -13):
                candidate = lean + math.radians(adjustment)
                if abs(candidate) > math.radians(18):
                    continue
                try:
                    q = self.solve(seed, xyz + np.array([0, 0, dz]), angle, candidate)
                except Pause:
                    continue
                if column and max(abs(q - column[-1])) > math.radians(28):
                    continue
                seed = q
                column.append(q)
                break
            else:
                raise Pause(
                    "Cannot plan a continuous vertical approach within joint limits"
                )
        for a, b in zip(column, column[1:]):
            for q in np.linspace(a, b, 9):
                p = self.robot.base_from_tool(q)[:3, 3]
                if p[2] < xyz[2] - 1 or np.linalg.norm(p[:2] - xyz[:2]) > 2:
                    raise Pause("Descent strays from the grasp column")
        return column

    def clear(self, a, b):
        for q in np.linspace(a, b, 41):
            if self.robot.base_from_tool(q)[2, 3] < 60:
                return False
        return True

    def travel(self, a, b):
        if self.clear(a, b):
            return [move(b)]
        home = self.home()
        if not self.clear(a, home) or not self.clear(home, b):
            raise Pause("Transfer dips below clearance height")
        return [move(home), move(b)]

    def home(self):
        q = np.radians(self.poses["home"]["setpoint_degrees"])
        if not np.isfinite(q).all() or (q < self.lo).any() or (q > self.hi).any():
            raise Pause("Observation pose exceeds URDF limits")
        return q

    def plan(self, name, target, start):
        grip = self.grip(name)
        xyz = np.r_[target.xy, grip[2, 3]]
        if not np.isfinite(xyz).all() or not 0 < xyz[2] < 45:
            raise Pause("Invalid grasp height")
        angle = yaw(grip) + target.rotation
        seed = self.taught(name).copy()
        seed[0] = -math.atan2(xyz[1], xyz[0] - 38.8353)
        seed[4] = math.remainder(
            seed[4] + target.rotation + self.taught(name)[0] - seed[0], 2 * math.pi
        )
        pickup = self.column(seed, xyz, angle, tilt(grip))
        release = self.taught(name + "-place")
        dest = self.robot.base_from_tool(release)
        home = self.column(release, dest[:3, 3], yaw(dest), tilt(dest))
        opening = 0.70 if name == "light" else 0.50
        return Plan(
            self.travel(start, pickup[-1]) + [jaws(opening)],
            [move(q) for q in reversed(pickup[:-1])],
            [move(q) for q in pickup[1:]],
            self.travel(pickup[-1], home[-1]),
            [move(q) for q in reversed(home[:-1])] + [jaws(opening)],
            [move(q) for q in home[1:]] + self.travel(home[-1], self.home()),
        )
