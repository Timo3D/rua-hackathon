#!/usr/bin/env python3
"""Work out the helper positions that scripts/pick-place.sh needs. Offline: it sends nothing to the arm.

For every item with a recorded new place (<item>-drop in poses/positions.json) this adds:
  <item>-place       5 mm above where the item is gripped on its first spot, for letting go of it
  <item>-drop-place  the same above its new place
  <item>-drop-up     70 mm above its new place
  <item>-drop-grip   only if <item>-grip exists: the new place raised by the same amount
A position is worked out again only when the recorded one it comes from has been recorded again.

To grip an item higher or lower than it was recorded, at both of its places:
  scripts/derive-places.py --raise light 10    makes light-grip, 10 mm above light
It needs numpy and the arm's URDF (SO101_URDF, or ../rua/robots/so101/robot-soft-gripper-camera.urdf).
"""
import json, math, os, sys, time
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    import numpy as np
except ImportError:
    sys.exit("Stopped: derive-places.py needs numpy (python3 -m pip install numpy).")

REPO = Path(__file__).resolve().parent.parent
FILE = Path(os.environ.get("POSITIONS_FILE") or REPO / "poses/positions.json")
URDF = Path(os.environ.get("SO101_URDF") or REPO.parent / "rua/robots/so101/robot-soft-gripper-camera.urdf")
CHAIN = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper_frame_joint"]
RISE, DROP, CLEAR = 70.0, 5.0, 60.0
LIMIT = {1: 100.0, 2: 96.8, 3: 97.0}   # shoulder lift, elbow, wrist: the largest angles to ask for
LOW_SAG = np.array([0, -0.2, -0.35, -0.25, 0])   # average measured on 20 December at table height


def rpy(r, p, y):
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                     [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                     [-sp, cp * sr, cp * cr]])


def load(path):
    joints = {}
    for j in ET.parse(path).getroot().findall("joint"):
        o = j.find("origin")
        if o is None:
            continue
        T = np.eye(4)
        T[:3, :3] = rpy(*map(float, o.get("rpy").split()))
        T[:3, 3] = list(map(float, o.get("xyz").split()))
        joints[j.get("name")] = T
    return [joints[n] for n in CHAIN]


def pose(q):
    T = np.eye(4)
    for i, origin in enumerate(chain):
        T = T @ origin
        if i < 5:
            a = math.radians(q[i]); c, s = math.cos(a), math.sin(a)
            R = np.eye(4); R[:2, :2] = [[c, -s], [s, c]]
            T = T @ R
    return 1000 * T[:3, 3], T[:3, 2]


def tilt_of(q):
    p, a = pose(q); d = p[:2] / np.hypot(*p[:2])
    return math.degrees(math.atan2(float(np.dot(a[:2], d)), -a[2]))


def solve(q0, radius, z, tilt):
    q = np.array(q0, float)

    def err(q):
        p, a = pose(q); d = p[:2] / np.hypot(*p[:2]); t = math.radians(tilt)
        want = np.array([d[0] * math.sin(t), d[1] * math.sin(t), -math.cos(t)])
        return np.array([np.hypot(p[0], p[1]) - radius, p[2] - z, 200 * float(np.dot(np.cross(a, want), [d[1], -d[0], 0]))])

    for _ in range(80):
        e = err(q)
        if np.abs(e).max() < 1e-4:
            break
        J = np.zeros((3, 3))
        for i, j in enumerate((1, 2, 3)):
            d = q.copy(); d[j] += 1e-4
            J[:, i] = (err(d) - e) / 1e-4
        q[[1, 2, 3]] += np.clip(np.linalg.lstsq(J, -e, rcond=None)[0], -8, 8)
    return q, float(np.abs(err(q)).max())


def ok(q):
    return all(abs(q[j]) <= lim for j, lim in LIMIT.items())


def above(q0, rise, what, steps=None):
    """The same spot `rise` mm higher, keeping the gripper's tilt if the arm can."""
    p, _ = pose(q0); t0 = tilt_of(q0)
    for extra in steps or [0] + [s * k for k in range(1, 41) for s in (1, -1)]:
        q, e = solve(q0, float(np.hypot(p[0], p[1])), p[2] + rise, t0 + extra)
        if e < 1e-3 and ok(q):
            return q
    sys.exit(f"Stopped: the arm cannot reach {what}. Record that place again, closer in or less tilted.")


def lowest(a, b):
    """Lowest tool height on the way from a to b, whether or not the joints move in step."""
    a, b = np.array(a, float), np.array(b, float)
    turn_first = a.copy(); turn_first[0] = b[0]
    turn_last = b.copy(); turn_last[0] = a[0]
    legs = ((a, b), (a, turn_first), (turn_first, b), (a, turn_last), (turn_last, b))
    return min(pose(x + s * (y - x))[0][2] for x, y in legs for s in np.linspace(0, 1, 41))


if not URDF.exists():
    sys.exit(f"Stopped: no arm model at {URDF}. Set SO101_URDF to robot-soft-gripper-camera.urdf.")
chain = load(URDF)
saved = json.loads(FILE.read_text())
items = sorted(k[:-5] for k in saved if k.endswith("-drop") and k[:-5] in saved)
if not items:
    print("No new places recorded yet (record <item>-drop with scripts/record-poses.sh).")
    sys.exit(0)

measured = [v for v in saved.values() if v.get("setpoint_source") == "measured on first replay" and v["tool_position_mm"][2] < 40]


def low_target(q, ref):
    """A holding target for a computed position near the table, without a correcting move on arrival."""
    if ref.get("setpoint_degrees"):
        return np.array(ref["setpoint_degrees"]) + (q - np.array(ref["joints_degrees"])), "its recorded position's target, shifted by the model's change"
    if not measured:
        return q + LOW_SAG, "estimated from the usual sag at table height"
    p, _ = pose(q)
    near = min(measured, key=lambda v: np.hypot(v["tool_position_mm"][0] - p[0], v["tool_position_mm"][1] - p[1]))
    sag = np.array(near["setpoint_degrees"]) - np.array(near["joints_degrees"]); sag[[0, 4]] = 0
    return q + sag, "estimated from the sag measured at the nearest replayed position"


changed = {}


def fresh(name, parent):
    old = saved.get(name, {})
    return old.get("derived_from") == parent and old.get("derived_stamp") == saved[parent]["taught_at"]


def put(name, parent, q, target, how, why, **more):
    p, _ = pose(q)
    changed[name] = {"arm": saved[parent]["arm"], "joints_degrees": [round(float(v), 3) for v in q],
                     "setpoint_degrees": None if target is None else [round(float(v), 3) for v in target],
                     "setpoint_source": how, "tool_position_mm": [round(float(v), 1) for v in p],
                     "degrees_from_down": round(abs(tilt_of(q)), 1), "gripper_opening": 1.0,
                     "taught_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "taught_by": "computed", "source": why,
                     "derived_from": parent, "derived_stamp": saved[parent]["taught_at"], **more}
    saved[name] = changed[name]


if len(sys.argv) == 4 and sys.argv[1] == "--raise":
    item, mm = sys.argv[2], float(sys.argv[3])
    if item not in saved:
        sys.exit(f"Stopped: no position saved as '{item}'.")
    q = above(np.array(saved[item]["joints_degrees"], float), mm, f"{mm:g} mm above {item}")
    t, how = low_target(q, saved[item])
    put(f"{item}-grip", item, q, t, how, f"{mm:g} mm above {item}: where the jaws close on it")
    print(f"{item}-grip: {mm:g} mm above {item}, tool height {changed[f'{item}-grip']['tool_position_mm'][2]:.0f} mm")
elif len(sys.argv) > 1:
    sys.exit("usage: derive-places.py [--raise <item> <mm>]")

for item in items:
    drop = f"{item}-drop"
    pick = f"{item}-grip" if f"{item}-grip" in saved else item
    if not ok(saved[drop]["joints_degrees"]):   # recorded with a joint past what the arm will hold: same spot, a little more tilt
        q = above(saved[drop]["joints_degrees"], 0.0, drop, [x / 2 for x in range(0, 31)])
        saved[drop] = changed[drop] = {**saved[drop], "taught_joints_degrees": saved[drop]["joints_degrees"],
                                       "joints_degrees": [round(float(v), 3) for v in q], "setpoint_degrees": None}
    qP, qD = np.array(saved[pick]["joints_degrees"], float), np.array(saved[drop]["joints_degrees"], float)
    if saved[drop].get("setpoint_degrees") is None:
        # Give the recorded place a holding target now, so the arm does not make a correcting move
        # there with its fingertips at the table.
        t, how = low_target(qD, {})
        saved[drop] = changed[drop] = {**saved[drop], "setpoint_degrees": [round(float(v), 3) for v in t], "setpoint_source": how}
    if not fresh(f"{item}-place", pick):
        q = above(qP, DROP, f"{DROP:g} mm above {pick}")
        t, how = low_target(q, saved[pick])
        put(f"{item}-place", pick, q, t, how, f"{DROP:g} mm above {pick}, to let go of the item without pressing it into the table")
    if f"{item}-up" not in saved:
        put(f"{item}-up", item, above(np.array(saved[item]["joints_degrees"], float), RISE, f"{RISE:g} mm above {item}"), None, None, f"{RISE:g} mm above {item}")
    grip_drop = drop
    if pick != item:
        grip_drop = f"{drop}-grip"
        extra = float(saved[pick]["tool_position_mm"][2] - saved[item]["tool_position_mm"][2])
        if not (fresh(grip_drop, drop) and abs(saved[grip_drop].get("raised_mm", 1e9) - extra) < 0.05):
            q = above(qD, extra, f"{extra:g} mm above {drop}")
            t, how = low_target(q, saved[drop])
            put(grip_drop, drop, q, t, how, f"{extra:g} mm above {drop}, the same amount as {pick} is above {item}", raised_mm=round(extra, 1))
    qG = np.array(saved[grip_drop]["joints_degrees"], float)
    if not fresh(f"{drop}-place", grip_drop):
        q = above(qG, DROP, f"{DROP:g} mm above {grip_drop}")
        t, how = low_target(q, saved[grip_drop])
        put(f"{drop}-place", grip_drop, q, t, how, f"{DROP:g} mm above {grip_drop}, to let go of the item without pressing it into the table")
    if not fresh(f"{drop}-up", drop):
        up = above(qD, RISE, f"{RISE:g} mm above {drop}")
        direct = lowest(saved[f"{item}-up"]["joints_degrees"], up)
        more = {}
        if direct < CLEAR:
            by_home = min(lowest(saved[f"{item}-up"]["joints_degrees"], saved["home"]["joints_degrees"]), lowest(saved["home"]["joints_degrees"], up)) if "home" in saved else 0
            if by_home < CLEAR:
                sys.exit(f"Stopped: carrying the {item} to {drop} would dip to {direct:.0f} mm above the table. Record that place again nearer its first spot.")
            more = {"carry_via": "home"}
        put(f"{drop}-up", drop, up, None, None, f"{RISE:g} mm above {drop}", **more)
    p = saved[drop]["tool_position_mm"]
    via = " (carried by way of home)" if saved[f"{drop}-up"].get("carry_via") else ""
    print(f"{item}: new place at {p[0]:.0f}, {p[1]:.0f} mm, recorded {saved[drop]['taught_at'][11:19]}{via}")

if changed:
    latest = json.loads(FILE.read_text())   # read again so a position recorded meanwhile is kept
    latest.update(changed)
    tmp = FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(latest, indent=2) + "\n")
    os.replace(tmp, FILE)
    print(f"Worked out {len(changed)} helper positions.")
