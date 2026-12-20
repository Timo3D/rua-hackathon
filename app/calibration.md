# Calibrate a single camera view

The calibration script reads snapshots and arm state. It never opens a control
session, enables motors or sends motion. Use the standalone RUA cloud CLI,
uv and an existing login. Work from the repo root.

## Collect nine landmarks

1. Have the driver secure the equipment before anyone enters the workspace.
   Clear cables and tools from the area. Print [the grid](calibration-grid.svg)
   or draw nine numbered crosses on flat paper in three rows of three. Tape it
   down inside the reachable area. Use a broad spread. Exact spacing does
   not matter because the driver measures every centre.
2. From a stationary observation pose, check all nine centres are visible.
   Capture **before** the driver visits the points. For the fixed overhead
   camera use `--capture overhead` instead. Use a fresh session name for each view.
   Keep the camera, base and marks fixed relative to the chosen reference
   between observations. The wrist can move after the reference capture.
   ```sh
   scripts/calibrate.sh desk1 --capture wrist
   ```
3. Open `obs/calibration/desk1/points.html` in a browser. Click 1 through 9 in
   printed order even if the view is rotated. Download the points JSON.
4. The driver uses the existing manual controls to align the same tool centre
   over each mark at a consistent, noncontact height and vertical orientation.
   Keep clear of the robot. After it settles, release manual control and save
   the corresponding measurement. Repeat with numbers 2 through 9.
   ```sh
   scripts/calibrate.sh desk1 --measure 1
   ```
5. Fit and test in the original image's pixel coordinates.
   ```sh
   scripts/calibrate.sh desk1 --fit ~/Downloads/desk1-points.json
   scripts/calibrate.sh desk1 --check 160 120
   ```
   The example pixel must be inside the measured quadrilateral. Samples and
   mappings live under ignored `obs/calibration/desk1/`. Repeating a capture,
   measurement or fit with an existing filename refuses to overwrite it.
   Use another session if you need to start over.

## How to interpret the result

The four corners define a perspective mapping. The other five points
independently test its XY error. The provisional screen rejects any error over
3 mm or measured tool height spread over 3 mm. These are engineering checks,
not measured grasp tolerances. Check additional points across the work area
before planning pickups. Oblique views and lens distortion can produce large
errors. Recalibrate if the setup changes.

The result describes the marked plane in the **captured view only**. It cannot
locate raised tool surfaces, infer grasp depth, or track a moving wrist. The
saved joint angles identify the observation pose. Mapping a moving camera
requires separate camera intrinsics and camera-to-gripper calibration across
multiple measured poses. The restoration command does not consume this mapping.

## Wrist camera geometry from the SO-101 model

Run the offline check against previously saved wrist views and the local
`obs/calibration/wrist-intrinsics.json` produced by `app.wrist_intrinsics`.

```sh
uv run --python 3.14 --with-requirements app/requirements-hardware.txt python -m app.wrist_geometry charuco01 charuco05
```

The reader uses `../rua/robots/so101/robot-soft-gripper-camera.urdf` or
`SO101_URDF`. It composes the measured joint angles with the tool and board
frames. The 16 mm lens offset along board +Z comes from RUA's
`examples/mujoco_sim/scene.py`. The installed camera's optical centre and
rotation can differ. Compare the predicted closed fingertip pixel with an
original, unrotated image. Agreement with RUA tool coordinates only checks
forward kinematics.

For a diagnostic estimate append `--plane U V Z_MM` using an original pixel
and an independently measured feature height in the robot base frame.
The result assumes a horizontal plane. Check against measured landmarks
before relying on it. No controller reads these estimates.
