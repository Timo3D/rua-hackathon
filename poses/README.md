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
