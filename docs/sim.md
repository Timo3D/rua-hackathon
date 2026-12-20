# Rehearse in the MuJoCo simulator

The simulator runs the same server and APIs as the real arm, with JPEG snapshots from `sim_overview` and `sim_wrist`. Use it to debug the agent loop and the prompt. Don't use it to tune grasp or contact positions: the real arm sags 4 to 10 mm.

**Verified on 19 Dec 2026** on an Apple Silicon Mac (macOS 27): build, server, MuJoCo, `hello_robot.py`, `rua state`, `rua preview-pose`, `rua job run` and both camera snapshots. Not yet verified: the OpenAI agent (needs a key) and two arms.

## 1. Build (once, about 5 minutes)

Prerequisites:
- macOS: Xcode Command Line Tools, `brew install protobuf rustup uv`, then `rustup default stable`.
- Ubuntu: `sudo apt install build-essential pkg-config libudev-dev mold protobuf-compiler libosmesa6`, plus uv and rustup.

```sh
git clone https://github.com/Hebbian-Robotics/rua.git && cd rua && git checkout v0.2.7
uv run rua-dev setup
uv run cargo build --locked -p hebbian-rua-server -p hebbian-rua
cargo build --locked -p livekit-cameras        # camera companion, for snapshots
```

- On macOS the camera companion builds with Apple's own clang. On Linux it needs Clang 21: `CC=clang-21 CXX=clang++-21 cargo build --locked -p livekit-cameras`.
- Timings on an M-series Mac: setup plus server and CLI 3 min 19 s, camera companion 1 min 43 s.

## 2. Run

Or use `scripts/sim-up.sh`, which writes the config and prints these commands.

**Config.** The documented `--config examples/mujoco_sim/server.json` is broken in v0.2.7 and main ("server.json no longer describes controllers"). Use the files in [`sim/`](../sim/) instead. `scripts/sim-up.sh` writes `sim/server.json` with the absolute path it needs.

**Terminal 1, server**, from the rua checkout. `HEBBIAN_MEDIA` makes cameras work:
```sh
HEBBIAN_MEDIA=$PWD/target/debug/hebbian-rua-media target/debug/hebbian-rua-server serve \
  --local-only-no-remote-cameras --config $TEAM_REPO/sim/server.json \
  --configuration-directory $TEAM_REPO/sim/configuration \
  --work-directory /tmp/hebbian-server --simulator-connect-seconds 300
```
Wait for `Simulator plant sockets are ready`.

**Terminal 2, MuJoCo:**
```sh
uv run --locked python examples/mujoco_sim/run.py --socket-directory /tmp/hebbian-server
```
Add `MUJOCO_GL=osmesa` on headless Linux.

**Terminal 3, checks:**
```sh
uv run --locked python examples/python/hello_robot.py --no-record
# expect a tool position near [0.18, 0.0, 0.16]

export RUA_API_URL=http://127.0.0.1:8792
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

- **MuJoCo is silent once connected.** `run.py` prints nothing while it's working. Check the server log or `rua state` instead.
- **First start after a build is slow.** `uv run` rebuilds the Python package (about 2 minutes) and the camera socket isn't up until it's done.
- **Restart both together.** If MuJoCo stops, the server won't accept a reconnect. Restart the server, then MuJoCo.
- **Locally, connect with `--no-record`.** Without it, `rua connect` fails with "LiveKit recording is not configured".
- **Start the server after building the camera companion,** with `HEBBIAN_MEDIA` set. Otherwise `rua camera list` returns `[]`.
- **`No module named 'hebbian_rua'` from `uv run`** happens when the rua checkout sits in an iCloud-synced folder such as `~/Documents`. macOS marks the venv's `.pth` files hidden (`ls -lO` shows `hidden`), and Python 3.14 skips hidden `.pth` files. Run with `PYTHONPATH=$PWD uv run --no-sync python …` from the checkout root, or keep the checkout outside iCloud (for example `~/dev/rua`).
- **The local sim is v0.2.7; the cloud needs a 0.3.0 client.** Against the sim, use the checkout's own CLI (`target/debug/rua --api-url=http://127.0.0.1:8792`). Once you've run `rua select`, always pass `--api-url` so a sim command can't reach the real arm.
- **Direction check:** `shoulder_pan` positive turns the arm right (toward world −Y). Verified in the sim on 20 Dec.
