#!/usr/bin/env bash
# Pick the item at a taught spot. Optionally carry it to a second taught spot and let go.
# Only the agreed driver runs this. Clear hands and cables away from the arm's path first.
#
# Usage: scripts/pick.sh <spot> [<drop_spot>]
#   scripts/pick.sh wrench          open, hover, descend, close, lift, and keep holding
#   scripts/pick.sh wrench tray     the same, then carry to the tray's hover pose and let go
#
# Poses come from poses/<spot>.json (see scripts/teach-pose.sh). After the lift it saves a
# wrist-camera frame to obs/ so you can see whether the item is in the gripper.
set -euo pipefail
. "$(dirname "$0")/_rua-env.sh"

SPOT="${1:-}"; DROP="${2:-}"
pose() { # pose <spot> <grasp|hover>
  local f="$REPO/poses/$1.json"
  [ -f "$f" ] || die "no taught poses for '$1' (run scripts/teach-pose.sh $1 grasp, then hover)"
  # A hand-taught joint can sit exactly on its limit, and the server refuses a goal there,
  # so pull each joint 0.3 degrees inside the SO-101 limits (from rua's SO-101 profile).
  jq -ce --arg k "$2" '
    [-110, -100, -96.83, -95, -157.21] as $lo | [110, 100, 96.83, 95, 162.79] as $hi
    | .[$k].joints_degrees as $j | select($j != null)
    | [range(0; 5) as $i | $j[$i] | if . > $hi[$i] - 0.3 then $hi[$i] - 0.3 elif . < $lo[$i] + 0.3 then $lo[$i] + 0.3 else . end]
  ' "$f" || die "'$1' has no $2 pose yet (scripts/teach-pose.sh $1 $2)"
}
[ -n "$SPOT" ] || die "usage: pick.sh <spot> [<drop_spot>]"
GRASP="$(pose "$SPOT" grasp)"; HOVER="$(pose "$SPOT" hover)"
if [ -n "$DROP" ]; then DROP_HOVER="$(pose "$DROP" hover)"; fi

require_online
rua connect >/dev/null 2>&1 || rua connect --no-record >/dev/null || die "could not connect a session"
state="$(rua state)"
ARM="$(jq -r '.arms[0].arm' <<<"$state")"
mode="$(jq -r '.arms[0].mode' <<<"$state")"
[ "$mode" != "faulted" ] || die "arm is faulted: $(jq -r '.arms[0].fault' <<<"$state")"
[ "$mode" != "moving" ] || die "arm is already moving (another run is active)"
if [ "$mode" = "disabled" ]; then rua enable "$ARM" >/dev/null || die "could not enable $ARM"; fi

move() { jq -nc --arg a "$ARM" --argjson j "$1" '{arms: {($a): {goal: {joints_degrees: $j}}}}'; }
grip() { jq -nc --arg a "$ARM" --argjson o "$1" '{arms: {($a): {gripper_opening: $o}}}'; }
run()  { # run <purpose> <step>...   (prints nothing unless it fails)
  local purpose="$1"; shift
  printf '%s\n' "$@" | jq -sc '{steps: .}' | rua job run - --purpose "$purpose" >"$OUT" 2>&1
}
OUT="$(mktemp)"
opening() { rua state | jq -r '.arms[0].gripper_opening'; }

echo "1/4 Open, move above '$SPOT', descend"
run "Pick $SPOT: approach" "$(grip 1.0)" "$(move "$HOVER")" "$(move "$GRASP")" \
  || { tail -c 400 "$OUT" >&2; die "approach did not complete; the arm is holding where it stopped"; }

echo "2/4 Close the gripper"
# Closing on an object ends 'stopped short', which is what we want, so a non-zero exit is fine here.
run "Pick $SPOT: close" "$(grip 0.0)" || true
closed_at="$(opening)"

echo "3/4 Lift"
run "Pick $SPOT: lift" "$(move "$HOVER")" \
  || { tail -c 400 "$OUT" >&2; die "lift did not complete; the arm is holding where it stopped"; }
held_at="$(opening)"

mkdir -p "$REPO/obs"
cam="$(rua camera list 2>/dev/null | jq -r '[.[] | select(.available and (.name | test("wrist")))][0].name // empty')"
if [ -n "$cam" ]; then
  shot="$REPO/obs/pick-$SPOT-$(date +%H%M%S).jpg"
  rua camera snapshot "$cam" --out "$shot" >/dev/null 2>&1 && echo "    Wrist frame: $shot"
fi

if awk -v o="$held_at" 'BEGIN { exit !(o > 0.10) }'; then
  echo "    Gripper stopped at $held_at (closed on something at $closed_at): it's probably holding the item."
else
  echo "    Gripper closed to $held_at: it's probably empty. Check the wrist frame."
fi

if [ -n "$DROP" ]; then
  echo "4/4 Carry to '$DROP' and let go"
  run "Pick $SPOT: carry to $DROP" "$(move "$DROP_HOVER")" "$(grip 1.0)" \
    || { tail -c 400 "$OUT" >&2; die "carry did not complete; the arm is holding where it stopped"; }
  echo "Done. Item released at '$DROP'. The arm stays enabled above it."
else
  echo "4/4 Holding above '$SPOT'. To let go: echo '{\"steps\":[$(grip 1.0)]}' | rua job run - --purpose release"
fi
