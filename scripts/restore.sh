#!/usr/bin/env bash
# By default, compare the camera with the references and print a dry run.
set -euo pipefail
cd "$(dirname "$0")/.."
module=app.restore
if [[ "${1:-}" == --dynamic ]]; then
  shift
  module=app.dynamic
fi
exec uv run --python 3.14 --with-requirements app/requirements-hardware.txt python -m "$module" "$@"
