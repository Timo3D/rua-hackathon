#!/usr/bin/env bash
# Cache verified runtime assets on this laptop. No camera access required.
set -euo pipefail
cd "$(dirname "$0")/../sim"
mkdir -p .hand
cd .hand

fetch_verified() {
  local file="$1" digest="$2" url="$3"
  if ! [[ -f "$file" ]] || [[ "$(openssl dgst -sha256 -r "$file" | cut -d' ' -f1)" != "$digest" ]]; then
    curl -fsSL --retry 2 "$url" -o "$file"
  fi
  [[ "$(openssl dgst -sha256 -r "$file" | cut -d' ' -f1)" == "$digest" ]] || {
    echo "Checksum mismatch for $file" >&2
    exit 1
  }
}

fetch_verified vision.tgz a7c5ae711487d0d68b30d8d725d8fd468f89b3573a80d37d22879cab57db1350 \
  https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-1.5.0.tgz
fetch_verified hand_landmarker.task fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1 \
  https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task
tar -xzf vision.tgz --strip-components=1 package/vision_bundle.mjs package/wasm/vision_wasm{,_module}_internal.{js,wasm} package/LICENSE package/NOTICE
