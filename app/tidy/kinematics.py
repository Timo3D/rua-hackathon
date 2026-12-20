"""Arm geometry from the SO-101 URDF: where the gripper is for given joints, and the joints that
put it at a point above the table. Offline arithmetic only; nothing here talks to the arm."""
import math
import xml.etree.ElementTree as ET

import numpy as np

CHAIN = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper_frame_joint"]
LIMIT = {1: 100.0, 2: 96.8, 3: 97.0}   # shoulder lift, elbow, wrist: the largest angles to ask for


def _rpy(r, p, y):
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                     [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                     [-sp, cp * sr, cp * cr]])


class Arm:
    def __init__(self, urdf):
        joints = {}
        for j in ET.parse(urdf).getroot().findall("joint"):
            o = j.find("origin")
            if o is None:
                continue
            T = np.eye(4)
            T[:3, :3] = _rpy(*map(float, o.get("rpy").split()))
            T[:3, 3] = list(map(float, o.get("xyz").split()))
            joints[j.get("name")] = T
        self.chain = [joints[n] for n in CHAIN]
        self.axis_x = 1000 * float(self.chain[0][0, 3])   # the base turns about a vertical line here

    def pose(self, q):
        """Gripper point in mm and the direction the gripper points, for joint angles in degrees."""
        T = np.eye(4)
        for i, origin in enumerate(self.chain):
            T = T @ origin
            if i < 5:
                a = math.radians(q[i]); c, s = math.cos(a), math.sin(a)
                R = np.eye(4); R[:2, :2] = [[c, -s], [s, c]]
                T = T @ R
        return 1000 * T[:3, 3], T[:3, 2]

    def tilt(self, q):
        """Degrees the gripper leans away from straight down, positive when leaning outwards."""
        p, a = self.pose(q); d = p[:2] / np.hypot(*p[:2])
        return math.degrees(math.atan2(float(np.dot(a[:2], d)), -a[2]))

    def _solve(self, q0, radius, z, tilt):
        q = np.array(q0, float)

        def err(q):
            p, a = self.pose(q); d = p[:2] / np.hypot(*p[:2]); t = math.radians(tilt)
            want = np.array([d[0] * math.sin(t), d[1] * math.sin(t), -math.cos(t)])
            return np.array([np.hypot(p[0], p[1]) - radius, p[2] - z, 200 * float(np.dot(np.cross(a, want), [d[1], -d[0], 0]))])

        for _ in range(60):
            e = err(q)
            if np.abs(e).max() < 1e-4:
                break
            J = np.zeros((3, 3))
            for i, j in enumerate((1, 2, 3)):
                d = q.copy(); d[j] += 1e-4
                J[:, i] = (err(d) - e) / 1e-4
            q[[1, 2, 3]] += np.clip(np.linalg.lstsq(J, -e, rcond=None)[0], -8, 8)
        return q, float(np.abs(err(q)).max())

    def reach(self, x, y, z, tilt, seed):
        """Joint angles that put the gripper point at (x, y, z) mm, leaning `tilt` degrees if the arm
        can and as close to that as it can otherwise. None if the point is out of reach."""
        want = math.atan2(y, x - self.axis_x)
        for extra in [0] + [s * k for k in range(1, 26) for s in (1, -1)]:
            q = np.array(seed, float)
            q[0] = -math.degrees(want)
            for _ in range(4):
                q, e = self._solve(q, math.hypot(x, y), z, tilt + extra)
                p, _ = self.pose(q)
                q[0] += math.degrees(math.atan2(p[1], p[0] - self.axis_x) - want)
            q, e = self._solve(q, math.hypot(x, y), z, tilt + extra)
            p, _ = self.pose(q)
            if e < 1e-3 and math.hypot(p[0] - x, p[1] - y) < 0.5 and all(abs(q[j]) <= lim for j, lim in LIMIT.items()) and abs(q[0]) <= 100:
                return q
        return None
