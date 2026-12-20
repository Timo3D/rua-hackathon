#!/usr/bin/env bash
# Proof of concept: lift the light, the screwdriver and the tape in turn, put each back, then go home.
# This moves the arm: only the driver runs it, with hands and cables clear and the items on their spots.
# Positions come from poses/positions.json. Re-record them if an item or the arm base has moved.
#
# Usage: scripts/demo-items.sh [--speed <deg/s>]     (default 12)
set -euo pipefail
cd "$(dirname "$0")"
SPEED=12
[ "${1:-}" != "--speed" ] || SPEED="${2:?}"
./goto.sh --speed "$SPEED" \
  light-up jaws:70 light close light-up light jaws:70 light-up \
  screwdriver-up jaws:50 screwdriver close screwdriver-up screwdriver jaws:50 screwdriver-up \
  tape-up jaws:50 tape-grip close tape-up tape-grip jaws:50 tape-up \
  home
