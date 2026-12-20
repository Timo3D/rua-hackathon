# Taught poses

Owned by the robot lead. Poses taught by hand on the real arm are more reliable than poses worked out from camera images: the arm sags 4 to 10 mm, and camera-to-millimetre mapping drifts when a camera is bumped.

- One JSON file per setup, for example `ipad-corners.json` or `tool-slots.json`.
- Record the **measured** pose from `rua state` after positioning, not the commanded one.
- Include the date and time, and re-teach after anything is bumped. Note re-teaches in `logs/runs.csv`.
- Units: millimetres and degrees, as the CLI uses.

Suggested format:

```json
{
  "taught_at": "2026-12-20T11:15",
  "taught_by": "name",
  "note": "iPad taped at the marked outline",
  "poses": {
    "top_left": {"position_mm": [0, 0, 0], "orientation": {"approach": "down", "jaw_yaw_degrees": 0}}
  }
}
```
