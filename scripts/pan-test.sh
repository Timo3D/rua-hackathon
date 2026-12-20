#!/usr/bin/env bash
# Smoke test for the real arm: turn the base right by N degrees, then back.
# Only the agreed driver runs this. Clear the area around the arm first.
#
# Usage: scripts/pan-test.sh [degrees]     (default 45; positive = right, negative = left)
#
# Auth: uses RUA_API_TOKEN if set, else reads the key from $RUA_TOKEN_FILE
# (default: ../secrets/api_token next to this repo), else your `rua auth login` session.
# The key is never printed.
set -euo pipefail

DEG="${1:-45}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
TOKEN_FILE="${RUA_TOKEN_FILE:-$REPO/../secrets/api_token}"
export RUA_API_URL="${RUA_API_URL:-https://api.hebbianrobotics.com}"
if [ -z "${RUA_API_TOKEN:-}" ] && [ -f "$TOKEN_FILE" ]; then
  RUA_API_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
  export RUA_API_TOKEN
fi

die() { echo "Stopped: $*" >&2; exit 1; }

# 1. The arm must be online with fresh feedback.
robot="$(rua arms robots | jq -c --arg r "${RUA_ROBOT:-}" 'map(select($r == "" or .id == $r or .location_name == $r)) | .[0]')"
[ "$robot" != "null" ] || die "no robot found for this account"
readiness="$(jq -r '.readiness' <<<"$robot")"
fresh="$(jq -r '.arms[0].feedback_fresh' <<<"$robot")"
[ "$readiness" != "offline" ] && [ "$fresh" = "true" ] \
  || die "robot is $readiness (fresh feedback: $fresh). The Pi's controller isn't connected; ask an organiser."

# 2. Session and torque.
rua connect >/dev/null 2>&1 || rua connect --no-record >/dev/null || die "could not connect a session"
state="$(rua state)"
ARM="$(jq -r '.arms[0].arm' <<<"$state")"
mode="$(jq -r '.arms[0].mode' <<<"$state")"
[ "$mode" != "faulted" ] || die "arm is faulted: $(jq -r '.arms[0].fault' <<<"$state")"
[ "$mode" != "moving" ] || die "arm is already moving (another run is active)"
if [ "$mode" = "disabled" ]; then
  rua enable "$ARM" >/dev/null || die "could not enable $ARM"
  state="$(rua state)"
fi

# 3. Build the job from the measured pose: pan by DEG, then return to exactly where it started.
start="$(jq -c '.arms[0].measured_joints_degrees' <<<"$state")"
rev="$(jq -r '.arms[0].revision' <<<"$state")"
target="$(jq -c --argjson d "$DEG" '.[0] += $d' <<<"$start")"
pan_target="$(jq -r '.[0]' <<<"$target")"
awk -v p="$pan_target" 'BEGIN { exit !(p > -105 && p < 105) }' \
  || die "pan would reach ${pan_target}°, too close to the ±110° limit"

job="$(jq -nc --arg arm "$ARM" --argjson a "$target" --argjson b "$start" \
  '{steps: [{arms: {($arm): {goal: {joints_degrees: $a}}}}, {arms: {($arm): {goal: {joints_degrees: $b}}}}]}')"

echo "Arm $ARM: pan $(jq -r '.[0]' <<<"$start")° → ${pan_target}° → back"
echo "$job" | rua job run - --purpose "Pan ${DEG}° and back (smoke test)" \
  --expected-revision "$ARM=$rev" >/dev/null || die "job did not complete; check rua state"

echo "Done. Joints now: $(rua state | jq -c '.arms[0].measured_joints_degrees')"
echo "The arm stays enabled and holding. 'rua disable $ARM' moves it home, then turns torque off."
