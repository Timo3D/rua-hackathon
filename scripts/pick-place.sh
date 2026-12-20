#!/usr/bin/env bash
# Proof of concept driven by the Enter key. Every item has two places: its first spot and a new place.
#   Enter   pick the first item up and hold it in the air
#   Enter   carry it to its other place and put it down
#   Enter   pick the next item up, and so on through the items
# After the last item it starts again from the first, and each item goes back the other way.
# This moves the arm: only the driver runs it, with hands and cables clear.
# It uses no camera, so every item must be where the script says it is, and the other place empty.
#
# Usage: scripts/pick-place.sh [--speed <deg/s>] [--dry-run] [--moved <item>]... [<item>...]
#   Items default to: screwdriver light tape
#   --speed    fastest joint speed in degrees per second (default 12)
#   --moved    this item starts at its new place, not on its first spot
#   --dry-run  print each move's plan instead of sending it
# At the prompt: Enter makes the move shown, s skips an item, q goes home and quits.
#
# Record each new place as <item>-drop with scripts/record-poses.sh. scripts/derive-places.py then
# works out the raised and letting-go positions. An item with no recorded place goes to the corner.
set -euo pipefail
cd "$(dirname "$0")"
. ./_rua-env.sh
FILE="${POSITIONS_FILE:-../poses/positions.json}"
SPEED=12; DRY=(); MOVED=" "; ITEMS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --speed) SPEED="${2:?}"; shift 2 ;;
    --moved) MOVED="$MOVED${2:?} "; shift 2 ;;
    --dry-run) DRY=(--dry-run); shift ;;
    -h|--help) sed -n '2,18p' "$(basename "$0")" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) ITEMS+=("$1"); shift ;;
  esac
done
[ ${#ITEMS[@]} -gt 0 ] || ITEMS=(screwdriver light tape)
[ -f "$FILE" ] || die "no positions saved yet. Run scripts/record-poses.sh"
python3 ./derive-places.py || exit 1

has() { jq -e --arg n "$1" 'has($n)' "$FILE" >/dev/null; }
# How wide to open the jaws before coming down over each item, in percent.
jaws_of() { case "$1" in light) echo 70 ;; *) echo 50 ;; esac; }
# names <item> <first|new>: the positions used at that place.
names() {
  VIA=""
  if [ "$2" = first ]; then
    UP="$1-up"; PLACE="$1-place"
    if has "$1-grip"; then PICK="$1-grip"; else PICK="$1"; fi
  elif has "$1-drop"; then
    UP="$1-drop-up"; PLACE="$1-drop-place"
    if has "$1-drop-grip"; then PICK="$1-drop-grip"; else PICK="$1-drop"; fi
  else
    UP="corner-$1-up"; PLACE="corner-$1-place"; PICK="corner-$1"
  fi
}
other() { if [ "$1" = first ]; then echo new; else echo first; fi; }
label() { if [ "$1" = first ]; then echo "its first spot"; else echo "its new place"; fi; }
LOC=()
for item in "${ITEMS[@]}"; do
  for side in first new; do
    names "$item" "$side"
    for n in "$item" "$UP" "$PLACE" "$PICK"; do
      has "$n" || die "no position saved as '$n', which the item '$item' needs"
    done
  done
  case "$MOVED" in *" $item "*) LOC+=(new) ;; *) LOC+=(first) ;; esac
done
has home || die "no position saved as 'home'"

go() { ./goto.sh --speed "$SPEED" ${DRY[@]+"${DRY[@]}"} "$@"; }
# The first move starts from home, so the arm rises clear of the table before it travels.
START=home
pick_up() {
  local start="$START"
  names "$1" "$2"; START=""
  go ${start:+"$start"} "$UP" "jaws:$(jaws_of "$1")" "$PICK" close "$UP"
}
put_down() { # put_down <item> <place> [carry]
  local via=""
  names "$1" "$2"
  [ "${3:-}" != carry ] || via="$(jq -r --arg a "$1-drop-up" '.[$a].carry_via // empty' "$FILE")"
  go ${via:+"$via"} "$UP" "$PLACE" "jaws:$(jaws_of "$1")" "$UP"
}
# Ctrl+C: stop the arm where it is. It stays powered and holding.
halt() {
  echo; echo "Interrupted. Stopping the arm where it is."
  [ ${#DRY[@]} -gt 0 ] || rua stop >/dev/null 2>&1 || echo "Could not send the stop. Press Space in the control page." >&2
  exit 130
}
trap halt INT
failed() { echo "The move stopped part way. Put the items back by hand and run this again (use --moved <item> for any left at its new place)." >&2; exit 1; }

echo "Items: ${ITEMS[*]}. Enter = make the move, s = skip this item, q = go home and quit."
n=0
while true; do
  item="${ITEMS[$n]}"; from="${LOC[$n]}"; to="$(other "$from")"
  printf '\nEnter: pick up the %s from %s > ' "$item" "$(label "$from")"
  IFS= read -r answer || answer=q
  case "$answer" in
    "") pick_up "$item" "$from" || failed ;;
    s|S) n=$(( (n + 1) % ${#ITEMS[@]} )); continue ;;
    q|Q) go home; exit 0 ;;
    *) echo "Press Enter, s or q."; continue ;;
  esac
  while true; do
    printf '\nEnter: put the %s down at %s > ' "$item" "$(label "$to")"
    IFS= read -r answer || answer=q
    case "$answer" in
      "") put_down "$item" "$to" carry || failed; LOC[$n]="$to"; break ;;
      q|Q) echo "Putting the $item back at $(label "$from") first."; put_down "$item" "$from" || failed; go home; exit 0 ;;
      *) echo "The arm is holding the $item. Press Enter to put it down, or q to put it back and quit." ;;
    esac
  done
  n=$(( (n + 1) % ${#ITEMS[@]} ))
done
