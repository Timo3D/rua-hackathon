"""MuJoCo-only SO-101 controller. No network, camera or hardware commands."""

import json
import math
from pathlib import Path

import numpy as np

SETUP = json.loads(
    (Path(__file__).resolve().parents[1] / "poses/sim-workspace.json").read_text()
)


def ik(x, y, z, yaw, grip):
    # RUA v0.2.7 soft gripper URDF. Keep the last link vertical. Remove
    # the gripper frame offset, then solve the two-link shoulder triangle.
    x -= 0.0388353
    x -= -0.000734 * math.cos(yaw) - 0.000886 * math.sin(yaw)
    y -= -0.000734 * math.sin(yaw) + 0.000886 * math.cos(yaw)
    azimuth = math.atan2(y, x) + 0.000177 / math.hypot(x, y)
    r = math.hypot(x, y) - 0.030399
    h = z + 0.167783 - 0.1166
    a, b = math.hypot(0.028, 0.11257), math.hypot(0.1349, 0.0052)
    cosine = (r * r + h * h - a * a - b * b) / (2 * a * b)
    if abs(cosine) > 1:
        raise ValueError("Out of reach")
    bend = math.acos(cosine)
    upper = math.atan2(h, r) + math.atan2(b * math.sin(bend), a + b * cosine)
    lift = math.atan2(0.11257, 0.028) - upper
    elbow = bend - math.atan2(0.11257, 0.028) + math.atan2(0.0052, 0.1349)
    return np.array(
        [
            -azimuth,
            lift,
            elbow,
            math.pi / 2 - lift - elbow,
            math.remainder(yaw - azimuth, 2 * math.pi),
            grip,
        ]
    )


class Picker:
    def __init__(self, model, data):
        if model.nu != 6 or [
            model.joint(i).name for i in range(model.njnt - 6, model.njnt)
        ] != [
            "arm_" + n
            for n in (
                "shoulder_pan",
                "shoulder_lift",
                "elbow_flex",
                "wrist_flex",
                "wrist_roll",
                "gripper",
            )
        ]:
            raise ValueError("Desk reset needs the single SO-101 simulation profile")
        self.model, self.data = model, data
        self.target = None
        self.phase = None
        self.name = None
        self.path = []
        self.transfer_path = []
        self.return_path = []
        self.rate = np.zeros(6)

    def plan(self, name, source, dest, *, wait_for_place=False):
        ox, oy, deg, width = SETUP["grasp"][name]
        yaw = math.radians(deg)
        direction = np.array([math.cos(yaw), math.sin(yaw)])
        # Calibrated from the simulated finger meshes, including the moving
        # finger's arc. The 2 mm tape rim needs negative hinge travel in MJCF.
        opened = (width + 5) / 72
        closed = (width - 12) / 72

        def goal(pos, z, g, extra=0):
            xy = (
                pos[:2]
                + (np.array([ox, oy]) - (width / 2 - 4.8 + extra) * direction) / 1000
            )
            return ik(*xy, z, yaw, g)

        path = []
        current = self.data.qpos[-6:].copy()

        def add(phase, q, duration):
            nonlocal current
            lo, hi = self.model.jnt_range[-6:].T
            if np.any(q < lo) or np.any(q > hi):
                raise ValueError("Joint limit")
            duration = max(duration, np.max(abs(q - current)) / 1.5)
            path.append((phase, current, q, duration))
            current = q

        if self.target is None:
            # Passive joints can settle just beyond a soft MuJoCo stop.
            # Project only the initial hold target. Keep all IK limits strict.
            q = np.clip(current, *self.model.jnt_range[-6:].T)
            if np.max(abs(q - current)) > 0.005:
                raise ValueError("Rest pose outside joint limits")
            q[3] -= 0.55
            add("Raise", q, 0.65)
        high = 0.055
        low = 0.006
        add("Approach", goal(source, high, opened, 3), 1)
        add("Lower", goal(source, low, opened, 3), 0.75)
        add("Align", goal(source, low, opened), 0.25)
        add("Grip", goal(source, low, closed), 0.55)
        add("Hold", current, 0.25)
        add("Lift", goal(source, high, closed), 0.85)
        split = len(path)
        add("Carry", goal(dest, high, closed), 1.1)
        add("Place", goal(dest, low, closed), 0.85)
        add("Release", goal(dest, low, opened), 0.55)
        add("Clear", goal(dest, low, opened, 3), 0.3)
        add("Retreat", goal(dest, high, opened, 3), 0.8)
        self.peak = 0
        self.destination = dest.copy()
        self.phase = path[0][0]
        self.name = name
        # Validate reach and joint limits for the whole route before grasping.
        # In OpenAI mode only the pickup is authorized so far.
        if wait_for_place:
            self.transfer_path = path[split:]
            self.return_path = [
                ("Put back", end, begin, duration)
                for _, begin, end, duration in reversed(path[split - 6 : split])
            ]
            path = path[:split]
        self.path = path
        self.start = self.data.time

    @property
    def holding(self):
        return bool(self.transfer_path) and not self.path

    def proceed(self, *, put_back=False):
        if not self.holding:
            raise ValueError("No pending transfer")
        self.path = self.return_path if put_back else self.transfer_path
        self.transfer_path = self.return_path = []
        self.start = self.data.time
        self.phase = self.path[0][0]

    def step(self):
        d = self.data
        if self.path:
            self.phase, a, b, t = self.path[0]
            u = min(1, (d.time - self.start) / t)
            self.target = a + (b - a) * u * u * (3 - 2 * u)
            self.rate = (b - a) * 6 * u * (1 - u) / t
            if u >= 1:
                self.path.pop(0)
                self.start = d.time
        if self.target is not None:
            err = self.target - d.qpos[-6:]
            vel = d.qvel[-6:]
            # Gravity compensation and damped joint tracking, bounded by the
            # model's torque range. The objects are moved by friction alone.
            torque = (
                d.qfrc_bias[-6:] + 240 * err + 5 * (self.rate - vel) + 0.6 * self.rate
            )
            torque[-1] = np.clip(torque[-1], -0.24, 0.24)
            d.qfrc_applied[-6:] = np.clip(torque, *self.model.actuator_forcerange.T)

    def control(self, model, data):
        # Called on every physics substep, including forward passes on copies.
        if data is not self.data:
            return
        if self.external:
            data.qfrc_applied[-6:] = 0
            self.target = None
            self.path.clear()
            self.transfer_path = self.return_path = []
            return
        if self.name:
            self.peak = max(self.peak, data.body(self.name).xpos[2])
        self.step()

    @property
    def external(self):
        # RUA's plant zeros the gains when it has no powered job. Never
        # superimpose dashboard torque on the RUA motor controller.
        return bool(self.model.actuator_gainprm[:, 0].any())

    def finish(self):
        self.name = None
        self.phase = None
        if self.target is None:
            return "RUA took control"
        if self.peak < 0.035:
            return "Missed grasp"
        return None
