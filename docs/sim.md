# Rehearse in the MuJoCo simulator

The simulator runs the same server and APIs as the real arm, with JPEG snapshots from `sim_overview` and `sim_wrist`. Use it to debug the agent loop and the prompt. Don't use it to tune grasp or contact positions: the real arm sags 4 to 10 mm.

**Verified on 19 Dec 2026** on an Apple Silicon Mac (macOS 27): build, server, MuJoCo, `hello_robot.py`, `rua state`, `rua preview-pose`, `rua job run` and both camera snapshots. Not yet verified: the OpenAI agent (needs a key) and two arms.

## 1. Build (once, about 5 minutes)

Prerequisites:
- macOS: Xcode Command Line Tools, `brew install protobuf rustup uv`, then `rustup default stable`.
- Ubuntu: `sudo apt install build-essential pkg-config libudev-dev mold protobuf-compiler libosmesa6`, plus uv and rustup.

On Ubuntu, load rustup in the current shell with `. "$HOME/.cargo/env"` if you installed it via rustup.rs. If the hackathon virtual environment is active, run `deactivate` so uv uses the RUA checkout's own Python environment without a warning.

```sh
git clone https://github.com/Hebbian-Robotics/rua.git && cd rua && git checkout v0.2.7
cargo --version                # rustup reads rust-toolchain.toml here (1.100.1)
uv run rua-dev setup
uv run cargo build --locked -p hebbian-rua-server -p hebbian-rua
cargo build --locked -p livekit-cameras        # camera companion, for snapshots
```

- On macOS the camera companion builds with Apple's own clang. On Linux it needs Clang 21: `CC=clang-21 CXX=clang++-21 cargo build --locked -p livekit-cameras`.
- Timings on an M-series Mac: setup plus server and CLI 3 min 19 s, camera companion 1 min 43 s.

## 2. Run

Or use `scripts/sim-up.sh`, which writes the config and prints these commands.

**Config.** The documented `--config examples/mujoco_sim/server.json` is broken in v0.2.7 and main ("server.json no longer describes controllers"). Use the files in [`sim/`](../sim/) instead. `scripts/sim-up.sh` writes `sim/server.json` with the absolute path it needs.

Set `TEAM_REPO` to the absolute path of the hackathon checkout in each terminal.

**Terminal 1, server**, from the rua checkout. `HEBBIAN_MEDIA` makes cameras work:
```sh
HEBBIAN_MEDIA=$PWD/target/debug/hebbian-rua-media target/debug/hebbian-rua-server serve \
  --local-only-no-remote-cameras --config $TEAM_REPO/sim/server.json \
  --configuration-directory $TEAM_REPO/sim/configuration \
  --work-directory /tmp/hebbian-server --simulator-connect-seconds 300
```
Wait for `Simulator plant sockets are ready`.

The scene adds four movable 2 cm tall objects from [objects.xml](../sim/objects.xml). The red and green boxes measure 4 × 3 cm and 9 × 2.5 cm. The cream tape roll has 4 cm outer and 3.8 cm inner radii, approximated with 48 panels. The purple T joins an 8 × 2 cm bar to a centered 2 × 6 cm stem. Colours, positions and density are illustrative.

**Terminal 2, MuJoCo:**
```sh
uv run --locked --with opencv-python-headless==5.1.0.95 python "$TEAM_REPO/sim/run_scene.py" --socket-directory /tmp/hebbian-server
```
Add `MUJOCO_GL=osmesa` on headless Linux.

### Desk reset demo

Open [the dashboard](http://127.0.0.1:8793/) after starting Terminal 2. Leave RUA disabled for this demo. The dashboard drives the MuJoCo joints locally. It yields when the RUA plant activates its own servos. Keep this demo separate from CLI jobs.

1. Click **Move** for a tested pickup location, or drag an object on the map. Drop near any vacant dashed outline to snap to it, including another object's home.
2. Wait 60 seconds after displacement is confirmed or click **Home** to skip the countdown. Timers continue with the browser closed.
3. Watch the fixed camera and the current phase and height. The jaws close on the object, lift it, carry it, release it and withdraw above the destination. The map locks during motion. The camera works from any arm pose.
4. If green occupies red's home, red waits for green. A swap uses a temporary free location and three picks. An unsuccessful return shows an error. Try **Move** followed by **Home** to retry from a known position.

The dashboard shows [the saved overview](../sim/reference.jpg) beside the live view. The local scheduler detects changes from MuJoCo poses. Automatic OpenAI mode uses camera images to detect displacement. The controller checks for a lift above 35 mm and a final pose within 5 mm and 5° of the target, accounting for symmetry. Only manual moves set body positions directly. Automatic returns use joint torques and frictional contacts.

[Simulation poses](../poses/sim-workspace.json) define the layout, grasp offsets, sample locations and swap buffers. Keep the layout in sync with the scene and reference. The solver assumes upright, axis-aligned parts and the single SO-101 soft-gripper profile. The tape pinch uses negative hinge travel allowed by the MuJoCo model. Arbitrary drops can be unreachable or lack finger clearance. These are simulation settings only. Physical operation requires separately taught poses.

### Double-tap Home with a webcam

Run `scripts/setup-hand.sh` once from the hackathon repo to download the pinned [MediaPipe Hand Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker/web_js) browser files and model. Open [the local dashboard](http://127.0.0.1:8793/), expand **Double-tap Home** and choose a camera.

- On the HP Spectre with the OV08X40 sensor, click **Start built-in camera**. Brave can grant access but still report `NotReadableError` because the Intel IPU6 interfaces supply raw sensor data. This button opens the camera through Linux without a browser permission prompt. OpenCV converts the raw frames in memory and streams JPEGs to this tab over loopback. Stop the preview, collapse the panel or switch tabs to release the camera.
- For a USB webcam, choose **Start browser webcam** (shown as **Start webcam** without the laptop adapter). Allow access when prompted. If necessary, select the camera and retry.

Hand tracking runs in the browser. The dashboard doesn't record webcam images or send them to OpenAI. The simulator's OpenAI pipeline uses its own rendered frames.

The built-in option depends on this laptop's local libcamera 0.8.0 build at `~/.local/opt/rua-camera/local/bin/cam` with the simple pipeline and dependencies under `~/.local/opt/rua-camera/deps/usr`. It targets the front sensor and its 1928 × 1208 unpacked GRBG10 format. The dashboard checks for the tool and sensor without opening the camera. The browser path works independently.

1. Leave **Practice only** checked. Use **Front** for a mirrored laptop camera or **Overhead** for a camera looking down at the table. The circles follow the simulated map. For a physical prop, choose the matching name under **Align target** and click its center in the webcam preview. Realign if the prop moves.
2. Extend thumb, index, middle and little finger and fold the ring finger. Keep both tapping fingertips inside the same circle. Wait for **Ready**, then tap down and release together twice within 500 ms. Front mode looks for downward movement on screen. Overhead mode estimates fingertip depth relative to the wrist.
3. When both fingers lift after the second tap, a green **Double tap detected** banner shows the object and practice count. Move your hand out of view for 600 ms to try again. The last result stays visible until you stop the webcam or turn off practice. Practice sends no Home command.
4. To try a simulated pick, uncheck **Practice only** and use **Move**. Wait for the object's timer, then repeat the gesture on that circle. The normal Home scheduler and any enabled OpenAI checks still apply. Stop the webcam or collapse the panel when done.

This is a gesture estimate. A single camera cannot confirm physical contact or guarantee that the table is clear. Independent simulator timers still run. No physical arm controls are connected. Run `node --test sim/test_gesture.mjs` from the hackathon repo for synthetic pose and timing checks.

### OpenAI vision in the simulator

Use the Python 3.14 environment from the RUA v0.2.7 checkout. The vision client uses the OpenAI SDK and its HTTPX2 dependency from the checkout's locked development environment. Put `OPENAI_API_KEY` in the hackathon repo's ignored `.env` file with owner-only permissions (`chmod 600 .env`). The worker reads the key when a request starts. No restart is needed after a key change. Do not enter it in the dashboard, a shell command or the RUA source tree.

The dashboard starts in local mode. **Analyze once** compares the saved reference and one live simulator image without authorizing a pick. **Enable OpenAI** switches to camera detection, planning and verification. Switching modes clears previous timers.

1. Click **Move** or drag a shape. OpenCV samples the fixed camera about every 0.6 seconds. It filters the four prop colours and waits for two steady frames. A colour mask change above 80 pixels after a two-pixel tolerance triggers a comparison. These settings are specific to the simulated materials and 640 × 480 view. Small moves, occlusion and lighting changes can cause misses or false alarms.
2. OpenAI compares the saved reference with that stable frame and identifies displaced objects without receiving simulator coordinates or the names of changed objects. The response starts each new 60-second timer. Subsequent comparisons cancel timers for objects returned by hand and restart timers for displaced objects whose image changed. After identification, **Home** can skip the delay.
3. At expiry the simulator renders a separate overhead snapshot. OpenCV checks the visible outlines against the four known shapes and labels valid pickup points. OpenAI sees the reference, current overview and marked snapshot. Its `pick_and_lift` command selects a marker, object and grip. The controller checks the marker again on a fresh render before it moves. The dashboard shows the snapshot used for that decision.
4. After lifting, the gripper holds still. OpenAI receives a new overview and lift feedback. A matching `place_home` or `place_buffer` command authorizes the transfer, release and retreat. A refusal or request failure pauses the transfer. Use **Retry and resume** for another decision or **Put back at pickup point** to reverse the pickup and pause. Camera change detection resumes after motion.
5. The simulator checks final placement and OpenAI compares the settled view against the reference. A staged object stays displaced until its home is free.

The simulation-only camera calibration uses the fixed orthographic `desk_top` camera in `sim/objects.xml`. Its 420 mm vertical span covers 480 pixels. The camera pose and scale convert the selected marker into a pickup point. In OpenAI mode the controller never substitutes the simulated object's exact XY when a marker is missing. The ordinary local scheduler still uses simulator coordinates. Both modes use `poses/sim-workspace.json` for home positions, grasp geometry and swap buffers. MuJoCo still handles collision and reach checks, lift feedback, final pose checks and physical contact. The model never controls joint torque.

One settled change followed by one successful automatic return normally uses four paid Responses requests to `gpt-6-astra` with the Ultrafast tier. The worker uses `store=False` and no automatic SDK retries. Idle monitoring does not call OpenAI. Select **Use local scheduler** when the arm is idle to stop further AI requests. The local scheduler may immediately move due objects. Closing the tab leaves the simulator running.

Unconfirmed picks, uncertain placement, stale visual results and API failures pause automatic scheduling. Inspect the views before clicking **Retry and resume**. The four simulated objects must be visible, upright, axis-aligned and within reach. If a physics step failed, reposition the object or queue **Home** again. This loop cannot issue physical RUA jobs. The simulation calibration is specific to that camera and cannot be used on hardware.

Run the scheduler, vision and offline physics tests from the RUA checkout after the server has generated its arm description in `/tmp/hebbian-server`. The tests use simulated OpenAI responses and do not require a key.

```sh
PYTHONPATH=examples/mujoco_sim uv run --locked --with opencv-python-headless==5.1.0.95 python -m unittest discover -s "$TEAM_REPO/sim" -v
```

### Live vision check on Ubuntu, 20 Dec 2026

**OpenAI pick and place with overhead markers.** The green box started at (218, 33) mm, outside its saved sample location. OpenAI identified the displacement, waited through the automatic countdown, then selected marker B and the short-side grip. The arm held the box at 59 mm until OpenAI issued `place_home`. The peak center height was 61 mm. The final center matched (250, 90) mm at the dashboard's millimetre resolution. OpenAI confirmed all four objects home. The run took 95 seconds and used four requests. The earlier tests below used the previous controller.

**Camera-triggered test.** OpenCV detected the red box change. The initial API connection failed and the simulator paused. After resuming, OpenAI identified only the red box as displaced at 4.6 seconds. Planning started at 65.2 seconds, the arm carried the box at a measured height of 63 mm, and visual verification passed at 83.9 seconds. The final center was (131, 100) mm. Three requests succeeded. The stationary view did not trigger another request.

**Earlier planning-only test.** The red box sample passed planning, contact-based lift, return and visual verification with GPT-6 Astra and the Ultrafast tier. **Home** skipped the countdown for this test. The first attempt identified the box but the resting shoulder triggered a joint limit rejection. After correcting the initial hold target for tiny soft-stop drift, the repeat took about 19 seconds including motion. Planning took about 3 seconds and verification took about 2.4 seconds. The simulator reported the box at (131, 100) mm against a reference of (130, 100) mm. The visual check classified all four objects as home. Other shapes have offline physics coverage.

### CLI rehearsal

**Terminal 3, checks:**
```sh
export RUA_API_URL=http://127.0.0.1:8792
unset RUA_ROBOT RUA_API_TOKEN  # keep cloud settings out of this simulator shell
uv run --locked python examples/python/hello_robot.py --no-record
# expect a tool position near [0.18, 0.0, 0.16]

rua connect --no-record
rua state
rua camera snapshot sim_overview --out overview.jpg
rua job run $TEAM_REPO/sim/steps.json --purpose "Sim rehearsal"   # exit 0 = completed
```

**OpenAI agent:**
```sh
OPENAI_API_KEY=... uv run --locked python examples/python/agent_quickstart.py \
  --provider openai --model gpt-6.3-astra "Describe the visible table and any items on it. Keep the arm still." --camera sim_overview --no-record
```

## Gotchas

- **Cargo rejects resolver 3.** Ubuntu 24.04's Cargo 1.75 is too old. Run `command -v cargo` in the RUA checkout and check that the rustup proxy in `~/.cargo/bin` comes before `/usr/bin/cargo`. Keep the upstream manifest unchanged.
- **MuJoCo is silent once connected.** `run_scene.py` prints nothing while it's working. Check the server log or `rua state` instead.
- **First start after a build is slow.** `uv run` rebuilds the Python package (about 2 minutes) and the camera socket isn't up until it's done.
- **Restart both together.** If MuJoCo stops, the server won't accept a reconnect. Restart the server, then MuJoCo.
- **Locally, connect with `--no-record`.** Without it, `rua connect` fails with "LiveKit recording is not configured".
- **Start the server after building the camera companion,** with `HEBBIAN_MEDIA` set. Otherwise `rua camera list` returns `[]`.
- **`No module named 'hebbian_rua'` from `uv run`** happens when the rua checkout sits in an iCloud-synced folder such as `~/Documents`. macOS marks the venv's `.pth` files hidden (`ls -lO` shows `hidden`), and Python 3.14 skips hidden `.pth` files. Run with `PYTHONPATH=$PWD uv run --no-sync python …` from the checkout root, or keep the checkout outside iCloud (for example `~/dev/rua`).
- **The local sim is v0.2.7; the cloud needs a 0.3.0 client.** Against the sim, use the checkout's own CLI (`target/debug/rua --api-url=http://127.0.0.1:8792`). Once you've run `rua select`, always pass `--api-url` so a sim command can't reach the real arm.
- **Direction check:** `shoulder_pan` positive turns the arm right (toward world −Y). Verified in the sim on 20 Dec.
