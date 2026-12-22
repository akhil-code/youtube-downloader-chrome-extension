#!/bin/bash
# Registers the native-messaging helper so the extension can talk to yt-dlp.
set -euo pipefail

HOST_NAME="com.local.ytdlp_helper"
EXT_ID="bdjlhcnoemhephcmfoepdnokdllddedk"   # fixed by the "key" in extension/manifest.json
ROOT="$(cd "$(dirname "$0")" && pwd)"
HOST_DIR="$ROOT/host"

PYTHON="$(command -v python3 || true)"
[ -x /opt/homebrew/bin/python3 ] && PYTHON=/opt/homebrew/bin/python3
[ -z "$PYTHON" ] && { echo "python3 not found"; exit 1; }
command -v yt-dlp >/dev/null || [ -x /opt/homebrew/bin/yt-dlp ] || { echo "yt-dlp not found (brew install yt-dlp)"; exit 1; }
command -v ffmpeg >/dev/null || [ -x /opt/homebrew/bin/ffmpeg ] || echo "warning: ffmpeg not found; merging video+audio will fail (brew install ffmpeg)"

# Chrome starts the helper with a bare PATH, so the launcher sets one that finds yt-dlp, ffmpeg and deno.
LAUNCHER="$HOST_DIR/run_host.sh"
cat > "$LAUNCHER" <<EOF
#!/bin/bash
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
exec "$PYTHON" -I "$HOST_DIR/ytdlp_host.py"
EOF
chmod 755 "$LAUNCHER" "$HOST_DIR/ytdlp_host.py"

MANIFEST=$(cat <<EOF
{
  "name": "$HOST_NAME",
  "description": "yt-dlp helper for YT Local Downloader",
  "path": "$LAUNCHER",
  "type": "stdio",
  "allowed_origins": ["chrome-extension://$EXT_ID/"]
}
EOF
)

installed=0
for dir in \
  "$HOME/Library/Application Support/Google/Chrome" \
  "$HOME/Library/Application Support/Google/Chrome Beta" \
  "$HOME/Library/Application Support/Google/Chrome Canary" \
  "$HOME/Library/Application Support/Chromium" \
  "$HOME/Library/Application Support/BraveSoftware/Brave-Browser" \
  "$HOME/Library/Application Support/Microsoft Edge"; do
  if [ -d "$dir" ]; then
    mkdir -p "$dir/NativeMessagingHosts"
    echo "$MANIFEST" > "$dir/NativeMessagingHosts/$HOST_NAME.json"
    echo "Installed helper for: $dir"
    installed=1
  fi
done
[ "$installed" = 1 ] || { echo "No Chrome-family browser profile folder found."; exit 1; }

echo
echo "Done. Now load the extension:"
echo "  1. Open chrome://extensions and turn on Developer mode"
echo "  2. Click 'Load unpacked' and pick: $ROOT/extension"
echo "  3. Check the extension ID is $EXT_ID"
