#!/usr/bin/env bash
# Read-only calibration. No session, motor or job commands.
set -euo pipefail
cd "$(dirname "$0")/.."
exec uv run --python 3.14 --with-requirements app/requirements-hardware.txt python -m app.calibrate "$@"
