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

## Record positions for a demo

Move the arm to each position and save it under a name. Neither script uses a camera. It works with the motors on (driving in Skyfall) or off (someone moving the arm by hand).

```sh
scripts/record-poses.sh        # leave it running. Type a name and press Enter to save where the arm is now
scripts/record-poses.sh --list
```

Saving reads the arm and never moves it. The arm must be held still for the moment it saves. Positions go to `poses/positions.json`, and saving a name again replaces it. Save a position above each spot as well as at it, because replay moves each joint straight to its saved angle and the gripper travels on a curve.

```sh
scripts/goto.sh --dry-run open above-a spot-a close above-a tray open   # print the plan, nothing moves
scripts/goto.sh open above-a spot-a close above-a tray open             # the driver runs this
```

`goto.sh` moves the arm, so only the driver runs it, with the motors on. A step is a saved name, `open` or `close`. It stops at the first step that fails and leaves the arm holding. `--speed 10` slows it down from the default 20 degrees per second.

`jaws:60` sets the jaws 60% open, for items that need a narrower approach than fully open. `scripts/demo-items.sh` replays the proof of concept from 20 December: it lifts the light, the screwdriver and the tape in turn, puts each back and goes home.

`scripts/pick-place.sh` is the Enter-driven version. Every item has its first spot and a new place. One Enter picks an item up, the next Enter carries it to its other place and puts it down, then the same for the next item. After the last item it starts again and each item goes back the other way. `s` skips an item, `q` goes home and quits, and Ctrl+C stops the arm where it is.

Record each new place as `<item>-drop` (`light-drop`, `screwdriver-drop`, `tape-drop`) with the gripper around the item as it sits there. `scripts/derive-places.py` runs at the start of the demo and works out the position 70 mm above each new place and the positions for letting go, 5 mm above where the item is gripped. To grip an item higher than it was recorded, at both of its places, run `scripts/derive-places.py --raise light 10` (millimetres). It needs numpy and the arm's URDF from the `rua` checkout next to this repository. An item with no recorded place goes to the corner: the screwdriver's position with the base turned 30 degrees anticlockwise.

If the jaws stop short of a thin item, the fingertips are probably dragging on the table. Grip a few millimetres higher, as `tape-grip` does.

A position saved with the motors off replays slightly differently the first time. Under power the arm settles a degree or two below its target, so the first visit aims a little high, measures where the arm settles, makes one small correction and saves the result. Later visits go straight there.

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
