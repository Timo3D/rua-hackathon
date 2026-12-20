#!/usr/bin/env bash
# Replay saved positions. This moves the arm: only the driver runs it, with hands and cables clear.
# It uses no camera. Positions come from scripts/record-poses.sh.
#
# Usage: scripts/goto.sh [--speed <deg/s>] [--dry-run] <step>...
#   A step is a saved position name, open / close for the jaws, or jaws:60 for 60% open.
#     scripts/goto.sh home
#     scripts/goto.sh open above-a spot-a close above-a tray open
#   --speed    fastest joint speed in degrees per second (default 20, from 2 to 45)
#   --dry-run  check the names and print the plan without connecting or moving
#
# Steps run in order. The script stops at the first step that fails and leaves the arm holding there.
# The arm moves each joint straight to its saved angle, so the gripper travels on a curve. Save a
# position above each spot and go through it on the way in and out.
#
# A position saved with the motors off has no holding target yet. Under power the arm sags a
# degree or two below what it is told, so the first visit aims slightly high, measures where the
# arm settles, corrects once, and saves the corrected target for later visits.
set -euo pipefail
. "$(dirname "$0")/_rua-env.sh"
# The cloud sometimes answers "Too many requests" (HTTP 429). Wait and ask again, for up to about
# a minute. Every command here sets an absolute target, so asking twice is safe.
rua() {
  local try out code err
  err="$(mktemp)"
  for try in 1 2 3 4 5 6 7 8; do
    code=0
    if [ -n "${RUA_INPUT+x}" ]; then
      out="$(printf '%s' "$RUA_INPUT" | command rua "$@" 2>"$err")" || code=$?
    else
      out="$(command rua "$@" 2>"$err" </dev/null)" || code=$?
    fi
    if [ "$code" -ne 0 ] && { grep -q 'Too many requests' "$err" || grep -q 'Too many requests' <<<"$out"; }; then
      echo "  the arm service is busy (too many requests): asking again in $((try * 2)) s" >&2
      sleep $((try * 2))
      continue
    fi
    break
  done
  [ -z "$out" ] || printf '%s\n' "$out"
  cat "$err" >&2
  rm -f "$err"
  return "$code"
}
FILE="${POSITIONS_FILE:-$REPO/poses/positions.json}"
SPEED=20; DRY=0; STEPS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --speed) SPEED="${2:-}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) die "unknown option $1" ;;
    *) STEPS+=("$1"); shift ;;
  esac
done
[ ${#STEPS[@]} -gt 0 ] || die "usage: goto.sh [--speed <deg/s>] [--dry-run] <step>...  (steps: a saved name, open, close)"
awk -v s="$SPEED" 'BEGIN { exit !(s ~ /^[0-9.]+$/ && s >= 2 && s <= 45) }' || die "--speed must be between 2 and 45"
[ -f "$FILE" ] || die "no positions saved yet. Run scripts/record-poses.sh"

# Check every step before anything moves.
JAWS='^jaws:(100|[0-9]{1,2})$'
for s in "${STEPS[@]}"; do
  case "$s" in open|close) continue ;; esac
  [[ "$s" =~ $JAWS ]] && continue
  jq -e --arg n "$s" 'has($n)' "$FILE" >/dev/null \
    || die "no position saved as '$s'. Saved: $(jq -r 'keys | join(", ")' "$FILE")"
done
# Typical sag of this arm at table reach: shoulder lift and elbow settle about this far below
# their targets (measured 0.5 to 1.9 and 0.2 to 1.1 degrees on 20 December). Aim high by this much.
SAG='[0, -1.5, -0.8, 0, 0]'
taught() { jq -e --arg n "$1" '.[$n].setpoint_degrees == null' "$FILE" >/dev/null; }
target() {
  jq -c --arg n "$1" --argjson sag "$SAG" '.[$n]
    | if .setpoint_degrees != null then .setpoint_degrees
      else [range(0; .joints_degrees | length) as $i | (.joints_degrees[$i] + ($sag[$i] // 0)) * 1000 | round / 1000] end' "$FILE"
}

if [ "$DRY" = 1 ]; then
  echo "Plan at up to ${SPEED} degrees per second (nothing sent):"
  for s in "${STEPS[@]}"; do
    case "$s" in
      open) echo "  open the jaws" ;;
      close) echo "  close the jaws until they meet something" ;;
      jaws:*) echo "  set the jaws ${s#jaws:}% open" ;;
      *) echo "  move to $s: tool $(jq -c --arg n "$s" '.[$n].tool_position_mm | map(round)' "$FILE") mm, joints $(target "$s")$(taught "$s" && echo " (aimed high, then corrected on arrival)" || true)" ;;
    esac
  done
  exit 0
fi

require_online
rua connect >/dev/null 2>&1 || rua connect --no-record >/dev/null || die "could not connect a session"
state="$(rua state)"
ARM="$(jq -r '.arms[0].arm' <<<"$state")"
mode="$(jq -r '.arms[0].mode' <<<"$state")"
case "$mode" in
  holding) ;;
  disabled) die "the arm's motors are off. Enable the arm first, then run this again." ;;
  moving) die "the arm is moving. Let go of the controls, then run this again." ;;
  *) die "the arm is $mode: $(jq -c '.arms[0].fault // .arms[0].interlocks' <<<"$state")" ;;
esac

OUT="$(mktemp)"
run() { RUA_INPUT="$(cat)" rua job run - --purpose "$1" >"$OUT" 2>&1; }
move() { # move <purpose> <joints>
  jq -nc --arg a "$ARM" --argjson j "$2" --argjson v "$SPEED" \
    '{steps: [{arms: {($a): {goal: {joints_degrees: $j}, max_joint_speed_degrees_per_second: $v}}}]}' | run "$1"
}
# After the first visit to a hand-taught position: correct once for sag and remember the result.
correct() {
  local name="$1" sent="$2" fix tmp
  sleep 0.5
  fix="$(rua state --raw | jq -c --arg n "$name" --argjson sent "$sent" --slurpfile f "$FILE" '
    ($f[0][$n].joints_degrees) as $want
    | [.arms[0].measured_joints[] * 57.29577951308232] as $got
    | [range(0; $want | length) as $i | $want[$i] - $got[$i]] as $err
    | {worst: ($err | map(fabs) | max), goal: [range(0; $want | length) as $i | ($sent[$i] + $err[$i]) * 1000 | round / 1000]}')"
  if jq -e '.worst >= 4' <<<"$fix" >/dev/null; then
    echo "  $name: the arm settled $(jq -r '.worst * 10 | round / 10' <<<"$fix") degrees away from where it was taught. Not corrected. Check nothing is in the way."
    return 0
  fi
  if jq -e '.worst > 0.3' <<<"$fix" >/dev/null; then
    move "Correct $name for sag" "$(jq -c '.goal' <<<"$fix")" || stopped "$name"
  else
    fix="$(jq -c --argjson sent "$sent" '.goal = $sent' <<<"$fix")"
  fi
  tmp="$(mktemp)"
  jq --arg n "$name" --argjson g "$(jq -c '.goal' <<<"$fix")" '.[$n].setpoint_degrees = $g | .[$n].setpoint_source = "measured on first replay"' "$FILE" > "$tmp" && mv "$tmp" "$FILE"
  echo "  corrected $(jq -r '.worst * 10 | round / 10' <<<"$fix") degrees of sag and saved the target for next time"
}
where() { rua state | jq -r '.arms[0] | "tool \(.tool.position_mm | map(round) | tostring) mm, jaws \(.gripper_opening * 100 | round)% open"'; }
stopped() {
  tail -c 500 "$OUT" >&2; echo >&2
  die "'$1' did not complete. The arm is holding where it stopped ($(where))."
}

for s in "${STEPS[@]}"; do
  case "$s" in
    open)
      echo "open the jaws"
      jq -nc --arg a "$ARM" '{steps: [{arms: {($a): {gripper_opening: 1.0}}}]}' | run "Open jaws" || stopped "$s"
      ;;
    jaws:*)
      echo "set the jaws ${s#jaws:}% open"
      jq -nc --arg a "$ARM" --argjson o "${s#jaws:}" '{steps: [{arms: {($a): {gripper_opening: ($o / 100)}}}]}' | run "Jaws ${s#jaws:}% open" || stopped "$s"
      ;;
    close)
      echo "close the jaws"
      # Closing on an object ends "stopped short" with a non-zero exit, which is the result we want.
      jq -nc --arg a "$ARM" '{steps: [{arms: {($a): {gripper_opening: 0.0}}}]}' | run "Close jaws" || true
      after="$(rua state | jq -c '.arms[0] | {mode, opening: .gripper_opening}')"
      [ "$(jq -r '.mode' <<<"$after")" = "holding" ] || stopped "$s"
      # The jaw reading cannot tell a thin item from an empty grip: both end almost closed.
      if jq -e '.opening > 0.10' <<<"$after" >/dev/null; then
        echo "  jaws stopped $(jq -r '.opening * 100 | round' <<<"$after")% open on something"
      else
        echo "  jaws closed to $(jq -r '.opening * 100 | round' <<<"$after")% open: a thin item, or nothing"
      fi
      ;;
    *)
      echo "move to $s"
      goal="$(target "$s")"
      if taught "$s"; then first=1; else first=0; fi
      move "Move to $s" "$goal" || stopped "$s"
      [ "$first" = 0 ] || correct "$s" "$goal"
      ;;
  esac
done
echo "Done: $(where). The arm stays powered and holding."
