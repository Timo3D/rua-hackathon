#!/usr/bin/env bash
# Read-only: logs every change in the robot's readiness, arm mode and fault, with timestamps.
# It never connects or moves anything, so it's safe to run while someone else drives.
#
# Usage: scripts/arm-watch.sh [seconds_between_checks]   (default 2; Ctrl-C to stop)
# Log: logs/arm-watch.log (append)
set -uo pipefail

EVERY="${1:-2}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
TOKEN_FILE="${RUA_TOKEN_FILE:-$REPO/../secrets/api_token}"
export RUA_API_URL="${RUA_API_URL:-https://api.hebbianrobotics.com}"
if [ -z "${RUA_API_TOKEN:-}" ] && [ -f "$TOKEN_FILE" ]; then
  RUA_API_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
  export RUA_API_TOKEN
fi
LOG="$REPO/logs/arm-watch.log"

last=""
while true; do
  robot="$(rua arms robots 2>/dev/null | jq -c --arg r "${RUA_ROBOT:-}" \
    'map(select($r == "" or .id == $r or .location_name == $r)) | .[0]
     | {readiness, fresh: .arms[0].feedback_fresh, camera: ([.cameras[]?.available] | all)}' 2>/dev/null)"
  arm="$(rua state 2>/dev/null | jq -c '.arms[0] | {mode, fault}' 2>/dev/null)"
  now="${robot:-api-unreachable} ${arm:-}"
  if [ "$now" != "$last" ]; then
    line="$(date '+%H:%M:%S') $now"
    echo "$line" | tee -a "$LOG"
    last="$now"
  fi
  sleep "$EVERY"
done
