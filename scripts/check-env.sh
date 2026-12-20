#!/usr/bin/env bash
# Shows which hackathon tools are installed on this laptop. Read-only.
ok() { printf '  \033[32m✓\033[0m %-10s %s\n' "$1" "$2"; }
no() { printf '  \033[31m✗\033[0m %-10s %s\n' "$1" "$2"; }
check() { if command -v "$1" >/dev/null 2>&1; then ok "$1" "$("$1" --version 2>&1 | head -1)"; else no "$1" "missing — $2"; fi; }

echo "Platform: $(uname -sm)"
check uv     "brew install uv (macOS) or see docs/setup.md"
check git    "install git"
check jq     "brew install jq / apt install jq"
check node   "brew install node@24"
check pnpm   "brew install pnpm"
check rua    "uv tool install --force --python 3.14 'hebbian-rua>=0.3.0' && rua auth login"
check cargo  "only needed to build the simulator: brew install rustup && rustup default stable"
check protoc "only needed to build the simulator: brew install protobuf"

if command -v rua >/dev/null 2>&1 && ! rua --help >/dev/null 2>&1; then
  no rua "installed but crashes — reinstall on Python 3.14 (docs/setup.md)"
fi
if [ -f .env ]; then ok ".env" "present"; else no ".env" "missing — cp .env.example .env"; fi
