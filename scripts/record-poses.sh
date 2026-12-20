#!/usr/bin/env bash
# Save named arm positions while you drive the arm yourself.
# Read-only: it never moves the arm, and it uses no camera.
#
# Usage: scripts/record-poses.sh             type a name and press Enter to save where the arm is now
#        scripts/record-poses.sh <name>...   save the current position under each name, then exit
#        scripts/record-poses.sh --rename <old> <new>
#        scripts/record-poses.sh --list      show what is saved
#        scripts/record-poses.sh --forget <name>
#
# Positions are kept in poses/positions.json. Saving a name again replaces it.
# Replay them with scripts/goto.sh.
#
# It works with the motors on (driving in Skyfall) or off (someone moving the arm by hand).
set -euo pipefail
. "$(dirname "$0")/_rua-env.sh"
FILE="${POSITIONS_FILE:-$REPO/poses/positions.json}"
[ -f "$FILE" ] || echo '{}' > "$FILE"
BY="$(git -C "$REPO" config user.name 2>/dev/null || echo unknown)"

read_arm() { rua state --raw 2>/dev/null | jq -ce '.arms[0]'; }

list() {
  if [ "$(jq 'length' "$FILE")" = 0 ]; then echo "  Nothing saved yet."; return; fi
  jq -r 'to_entries | sort_by(.value.taught_at)[]
    | "  \(.key)   tool \(.value.tool_position_mm | map(round) | tostring) mm   jaws \(.value.gripper_opening * 100 | round)% open   saved \(.value.taught_at[11:19])"' "$FILE"
}

forget() {
  local name="$1" tmp
  jq -e --arg n "$name" 'has($n)' "$FILE" >/dev/null || { echo "  Nothing saved as '$name'."; return 1; }
  tmp="$(mktemp)"; jq --arg n "$name" 'del(.[$n])' "$FILE" > "$tmp" && mv "$tmp" "$FILE"
  echo "  Forgot $name."
}

# write <name> <raw arm state>: store one reading. No checks.
write() {
  local name="$1" tmp
  tmp="$(mktemp)"
  jq --arg n "$name" --arg at "$(date +%Y-%m-%dT%H:%M:%S%z)" --arg by "$BY" --argjson s "$2" '
    def deg: map(. * 57.29577951308232 * 1000 | round / 1000);
    .[$n] = {
      arm: $s.arm,
      joints_degrees: ($s.measured_joints | deg),
      # What the controller was told to hold. Replaying this lands on the same measured pose.
      # Null when the motors were off: goto.sh then works it out on the first visit.
      setpoint_degrees: (if $s.mode == "holding" and ($s.commanded_joints | type) == "array" then ($s.commanded_joints | deg) else null end),
      tool_position_mm: ($s.tool.position | map(. * 1000 * 10 | round / 10)),
      degrees_from_down: ($s.tool.orientation.radians_from_down * 57.29577951308232 * 10 | round / 10),
      gripper_opening: ($s.gripper_opening * 1000 | round / 1000),
      taught_at: $at, taught_by: $by
    }' "$FILE" > "$tmp" && mv "$tmp" "$FILE"
  jq -r --arg n "$name" '.[$n] | "  Saved \($n): tool \(.tool_position_mm | map(round) | tostring) mm, \(.degrees_from_down)° from straight down, jaws \(.gripper_opening * 100 | round)% open."
    + (if .setpoint_degrees == null then " Motors were off." else "" end)' "$FILE"
}

rename() {
  local old="$1" new="$2" tmp
  [[ "$new" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "  Not renamed: use lowercase letters, digits, - or _."; return 1; }
  case "$new" in open|close) echo "  Not renamed: '$new' is a jaw command in goto.sh."; return 1 ;; esac
  jq -e --arg n "$old" 'has($n)' "$FILE" >/dev/null || { echo "  Nothing saved as '$old'."; return 1; }
  tmp="$(mktemp)"; jq --arg o "$old" --arg n "$new" '.[$n] = .[$o] | del(.[$o])' "$FILE" > "$tmp" && mv "$tmp" "$FILE"
  echo "  Renamed $old to $new."
}

save() {
  local name="$1" a b problem tmp
  [[ "$name" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "  Not saved: use lowercase letters, digits, - or _."; return 1; }
  case "$name" in open|close) echo "  Not saved: '$name' is a jaw command in goto.sh. Pick another name."; return 1 ;; esac
  a="$(read_arm)" || { echo "  Not saved: could not read the arm."; return 1; }
  sleep 0.3
  b="$(read_arm)" || { echo "  Not saved: could not read the arm."; return 1; }
  # Refuse a stale reading or an arm that has not come to rest.
  problem="$(jq -rn --argjson a "$a" --argjson b "$b" '
    (now - ($b.sampled_unix_nano | tonumber) / 1e9) as $age
    | if $age > 3 then "the arm reading is \($age | floor) s old. The controller may be offline."
      elif $b.mode == "faulted" then "the arm is faulted."
      elif $b.mode == "moving" then "the arm is still moving. Let go of the controls and save again."
      elif $b.tool == null then "the arm reports no tool position."
      # A hand-held arm wobbles more than a powered one.
      elif ([range(0; $b.measured_joints | length) as $i | ($a.measured_joints[$i] - $b.measured_joints[$i]) | fabs] | max)
        > (if $b.mode == "disabled" then 0.0105 else 0.003 end)
        then "the arm is still moving. Hold it still and save again."
      else "" end')"
  [ -z "$problem" ] || { echo "  Not saved: $problem"; return 1; }
  write "$name" "$b"
}

case "${1:-}" in
  -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  --list) list; exit 0 ;;
  --forget) forget "${2:-}"; exit $? ;;
  --rename) rename "${2:-}" "${3:-}"; exit $? ;;
esac

require_online
if [ $# -gt 0 ]; then
  # Save nothing unless every word is a usable name: a pasted note after the command is not a list of names.
  for name in "$@"; do
    [[ "$name" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "'$name' is not a position name, so nothing was saved. Run scripts/record-poses.sh with nothing after it, then type each name."
  done
  status=0
  for name in "$@"; do save "$name" || status=1; done
  exit $status
fi

echo "Move the arm, hold it still, then type a name and press Enter to save where it is now."
echo "Also: list, forget <name>, rename <old> <new>, q to finish. This never moves the arm."
while IFS= read -r -p "name> " line; do
  set -- $line
  case "${1:-}" in
    "") ;;
    q|quit|exit) break ;;
    list) list ;;
    forget) forget "${2:-}" || true ;;
    rename) rename "${2:-}" "${3:-}" || true ;;
    *) save "$1" || true ;;
  esac
done
echo "Saved positions:"; list
