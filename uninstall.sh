#!/bin/bash
# Removes what install.sh set up. Leaves the project folder and the Homebrew tools alone.
set -euo pipefail

HOST_NAME="com.local.ytdlp_helper"
ROOT="$(cd "$(dirname "$0")" && pwd)"
BROWSERS="$HOME/Library/Application Support"

for name in "Google/Chrome" "Google/Chrome Beta" "Google/Chrome Canary" "Chromium" \
            "BraveSoftware/Brave-Browser" "Microsoft Edge"; do
  file="$BROWSERS/$name/NativeMessagingHosts/$HOST_NAME.json"
  if [ -f "$file" ]; then
    rm "$file"
    echo "Unregistered from: $name"
  fi
done
rm -f "$ROOT/host/run_host.sh"
rm -f "${TMPDIR:-/tmp}"/ytdl-cookies-*.txt

cat <<EOF

The helper is removed. To finish:
  1. Open chrome://extensions and remove "YT Local Downloader".
  2. Delete this folder: $ROOT
  3. If you don't use the tools for anything else: brew uninstall yt-dlp ffmpeg deno
EOF
