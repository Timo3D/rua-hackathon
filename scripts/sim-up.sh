#!/usr/bin/env bash
# Writes sim/server.json for this machine and prints the commands to start the simulator.
# Usage: scripts/sim-up.sh [path/to/rua/checkout]   (default: ../rua)
set -euo pipefail
TEAM_REPO="$(cd "$(dirname "$0")/.." && pwd)"
RUA_DIR="$(cd "${1:-$TEAM_REPO/../rua}" && pwd)"
[ -x "$RUA_DIR/target/debug/hebbian-rua-server" ] || { echo "Server not built in $RUA_DIR. See docs/sim.md step 1."; exit 1; }

printf '{"files_directory": "%s/examples/mujoco_sim/profiles"}\n' "$RUA_DIR" > "$TEAM_REPO/sim/server.json"

MEDIA=""
[ -x "$RUA_DIR/target/debug/hebbian-rua-media" ] && MEDIA="HEBBIAN_MEDIA=$RUA_DIR/target/debug/hebbian-rua-media "

cat <<CMDS
Wrote $TEAM_REPO/sim/server.json

Terminal 1 (server; wait for "Simulator plant sockets are ready"):
  cd $RUA_DIR && ${MEDIA}target/debug/hebbian-rua-server serve --local-only-no-remote-cameras \\
    --config $TEAM_REPO/sim/server.json --configuration-directory $TEAM_REPO/sim/configuration \\
    --work-directory /tmp/hebbian-server --simulator-connect-seconds 300

Terminal 2 (MuJoCo; prints nothing once connected):
  cd $RUA_DIR && uv run --locked --with opencv-python-headless==5.1.0.95 python "$TEAM_REPO/sim/run_scene.py" --socket-directory /tmp/hebbian-server

Terminal 3 (check):
  export RUA_API_URL=http://127.0.0.1:8792 && rua connect --no-record && rua state
CMDS
[ -z "$MEDIA" ] && echo && echo "Note: camera companion not built, so snapshots won't work (docs/sim.md)."
exit 0
