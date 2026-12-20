# Supervised table restoration

Run from the repo root on Linux or macOS. This uses the two live camera feeds from
`wrench-lift`, the simulator's OpenAI Responses configuration and the saved
drop-to-home routes for the light, screwdriver and tape in
[positions.json](../poses/positions.json). The wrench has no taught transfer route.
The model selects a tool by name. It cannot supply joint targets or coordinates.

## Prepare references

Use [the cloud setup](../docs/setup.md) for host2-robot20, including the standalone
RUA 0.3.0 CLI, login, overhead and wrist streams. Install uv and jq. The launcher
runs Python 3.14 separately from the simulator's pinned RUA SDK. Put the OpenAI
key in the root `.env`. Capture does not need that key.

1. With the hardware secured by the driver, arrange all three tools at their original taught positions and orientations. Leave the camera fixed and the view clear. Run `scripts/restore.sh --capture home`.
2. For pickup, with the same framing, stage all three at the corresponding taught `*-drop` positions and orientations. Run `scripts/restore.sh --capture drop`.
3. Inspect both JPEGs under `obs/restore/`. Each capture replaces that local photo. Re-teach and recapture after layout changes. A photo cannot teach a pose.

## Preview first

With only `home.jpg`, the app reports each tool as home, elsewhere or unclear.
This is inspection only, even with a motion flag. With both photos, it can also
identify the known pickup spots. A tool elsewhere or unclear blocks the pass.

Stage one tool at its drop position and the others home. Run `scripts/restore.sh`.
This reads live video and sends the two reference photos and current overhead
view to OpenAI. It prints a classification and previews one route without
requesting motion. Check it against the physical table. If an item is anywhere
else, leave it for manual review. Visual matches cannot establish grasp alignment.

## Driver only

Both modes below move the real arm. The driver starts one pass at home with
empty jaws, sole control, clear path, both views visible and cutoff accessible.
Check the physical alignment first and supervise the entire run. Keep hands
clear. A frame check cannot detect every change.

- `scripts/restore.sh --auto` rechecks the selection immediately and runs the
  saved approach, close and lift without prompts. OpenAI checks the overhead
  and wrist views. If the held tool matches and its home looks clear, the arm
  carries, releases, retreats and goes home automatically. Use `--delay 60` to
  wait a minute before each recheck.
- `scripts/restore.sh --drive` retains manual `LIFT <tool>` and `PLACE <tool>`
  prompts with 15-second timeouts. It waits 60 seconds before rechecking by
  default. Here `--delay 0` skips the countdown and second assessment.
- Both modes verify the new layout before the next tool and exit after one pass.
- A failed check ends the pass. The arm may stay powered holding an object.
  During replay, Ctrl+C, failed replay or stale video triggers a stop request.
  Software stops may be delayed or fail. Use the hardware cutoff as needed.
  Never rely on jaw width or the model to prove a grip. Follow the event's
  recovery procedure and [log every attempt](../logs/runs.csv).

Offline tests with fake video, model and motion:

```sh
uv run --python 3.14 --with-requirements app/requirements-hardware.txt python -m unittest app.test_restore
```
