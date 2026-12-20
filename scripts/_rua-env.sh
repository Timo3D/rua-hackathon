# Shared by the arm scripts: auth, robot checks and small helpers. Source it; don't run it.
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOKEN_FILE="${RUA_TOKEN_FILE:-$REPO/../secrets/api_token}"
export RUA_API_URL="${RUA_API_URL:-https://api.hebbianrobotics.com}"
if [ -z "${RUA_API_TOKEN:-}" ] && [ -f "$TOKEN_FILE" ]; then
  RUA_API_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
  export RUA_API_TOKEN
fi

die() { echo "Stopped: $*" >&2; exit 1; }

# Stops unless the robot is online and reporting where its joints are.
require_online() {
  local robot readiness fresh
  robot="$(rua arms robots | jq -c --arg r "${RUA_ROBOT:-}" 'map(select($r == "" or .id == $r or .location_name == $r)) | .[0]')"
  [ -n "$robot" ] && [ "$robot" != "null" ] || die "no robot found for this account"
  readiness="$(jq -r '.readiness' <<<"$robot")"
  fresh="$(jq -r '.arms[0].feedback_fresh' <<<"$robot")"
  [ "$readiness" != "offline" ] && [ "$fresh" = "true" ] \
    || die "robot is $readiness (fresh feedback: $fresh). The Pi's controller isn't connected; ask an organiser."
}
