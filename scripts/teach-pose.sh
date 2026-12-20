#!/usr/bin/env bash
# Save where the arm is right now as a taught pose. Read-only: it never moves the arm.
#
# Usage: scripts/teach-pose.sh <spot> <grasp|hover> ["note"]
#
# To teach a spot, with the arm's torque off (disabled), move it by hand:
#   1. Open jaws around the item where it should be gripped  -> teach-pose.sh wrench grasp
#   2. Lift the gripper straight up about 8 cm               -> teach-pose.sh wrench hover
# Poses are saved to poses/<spot>.json as measured joint angles.
set -euo pipefail
. "$(dirname "$0")/_rua-env.sh"

SPOT="${1:-}"; KIND="${2:-}"; NOTE="${3:-}"
[[ "$SPOT" =~ ^[a-z0-9_-]+$ ]] || die "usage: teach-pose.sh <spot> <grasp|hover> [note]"
[ "$KIND" = "grasp" ] || [ "$KIND" = "hover" ] || die "second argument must be grasp or hover"

require_online
arm="$(rua state | jq -c '.arms[0]')"
[ "$(jq -r '.measured_joints_degrees | length' <<<"$arm")" -ge 5 ] || die "no joint readings"

FILE="$REPO/poses/$SPOT.json"
[ -f "$FILE" ] || echo '{}' > "$FILE"
tmp="$(mktemp)"
jq --arg spot "$SPOT" --arg kind "$KIND" --arg note "$NOTE" --arg at "$(date +%Y-%m-%dT%H:%M:%S%z)" \
   --arg by "$(git -C "$REPO" config user.name 2>/dev/null || echo unknown)" --argjson arm "$arm" \
   '.spot = $spot | .arm = $arm.arm
    | .[$kind] = {joints_degrees: $arm.measured_joints_degrees, tool_position_mm: $arm.tool.position_mm,
                  degrees_from_down: $arm.tool.orientation.degrees_from_down, taught_at: $at, taught_by: $by}
    | if $note != "" then .[$kind].note = $note else . end' "$FILE" > "$tmp" && mv "$tmp" "$FILE"

echo "Saved $SPOT/$KIND: joints $(jq -c '.measured_joints_degrees' <<<"$arm"), tool at $(jq -c '.tool.position_mm' <<<"$arm") mm"
if [ "$KIND" = "grasp" ]; then echo "Next: lift the gripper about 8 cm and run: scripts/teach-pose.sh $SPOT hover"; fi
