# Taught poses for table cleanup

Owned by the robot lead. Poses taught by hand on the real arm are more reliable than poses worked out from camera images: the arm sags 4 to 10 mm, and camera-to-millimetre mapping drifts when a camera is bumped.

- Use one JSON file per table layout, such as `table-cleanup.json`. Name the two pickup spots and the tray consistently with the demo screen.
- Record the **measured** pose from `rua state` after positioning, not the commanded one.
- Include the date and time, and re-teach after anything is bumped. Note re-teaches in `logs/runs.csv`.
- Units: millimetres and degrees, as the CLI uses.

Example structure only. Replace the placeholder with the position measured for each spot.

```json
{
  "taught_at": "2026-12-20T11:15",
  "taught_by": "name",
  "note": "Two pickup spots and the clearing tray marked on the table",
  "poses": {
    "pickup_left": {"position_mm": null, "orientation": {"approach": "down", "jaw_yaw_degrees": 0}}
  }
}
```

## Teach and pick with the scripts

With the arm online and its torque off (disabled), move it by hand:

```sh
# 1. Put the open jaws around the item where it should be gripped
scripts/teach-pose.sh wrench grasp
# 2. Lift the gripper straight up about 8 cm
scripts/teach-pose.sh wrench hover
# 3. For a drop-off point, hold the gripper above the tray
scripts/teach-pose.sh tray hover

scripts/pick.sh wrench          # pick it up and hold it
scripts/pick.sh wrench tray     # pick it up, carry it to the tray and let go
```

`teach-pose.sh` only reads the arm's position. `pick.sh` moves the arm, so only the driver runs it. It replays the taught joint angles, so it needs no camera calibration, and it saves a wrist-camera frame to `obs/` after the lift.

Re-teach a spot whenever its tape, the arm base or the item's resting position changes.
