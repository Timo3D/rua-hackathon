#!/usr/bin/env bash
# Looks for API keys and tokens in tracked files and in git history. Run before making the repo public.
set -uo pipefail
PATTERN='sk-[A-Za-z0-9_-]{20,}|eyJ[A-Za-z0-9_-]{20,}.[A-Za-z0-9_-]{20,}|(OPENAI_API_KEY|RUA_API_TOKEN)=["]?[A-Za-z0-9_-]{16,}'
found=0
if git grep -nIE "$PATTERN" -- . ':!.env.example' ':!scripts/check-secrets.sh'; then found=1; fi
if git log -p --all | grep -nE "^\+.*($PATTERN)" | grep -v 'check-secrets.sh'; then found=1; fi
if git ls-files --error-unmatch .env >/dev/null 2>&1; then echo ".env is tracked!"; found=1; fi
[ $found -eq 0 ] && echo "No secrets found." || { echo "Possible secrets above: rotate the key, then clean history."; exit 1; }
