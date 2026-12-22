#!/bin/bash
# Sets up YT Local Downloader on a Mac: installs the tools it needs, registers the helper with
# your browsers and checks that it works. Safe to run again at any time. Does not use sudo.
set -euo pipefail

HOST_NAME="com.local.ytdlp_helper"
EXT_ID="bdjlhcnoemhephcmfoepdnokdllddedk"   # fixed by the "key" in extension/manifest.json
ROOT="$(cd "$(dirname "$0")" && pwd)"
HOST="$ROOT/host/ytdlp_host.py"
LAUNCHER="$ROOT/host/run_host.sh"
BROWSERS="$HOME/Library/Application Support"

fail() { echo "Error: $*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

[ "$(uname -s)" = Darwin ] || fail "this extension's helper only supports macOS."
[ -f "$HOST" ] || fail "$HOST is missing. Run install.sh from the full project folder."

# Homebrew's folders are not always on PATH, for example right after installing it.
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

# A python3 that works. macOS ships a placeholder in /usr/bin that only opens an install window
# unless Apple's command line tools are present, so don't touch that one without them.
find_python() {
  local dir
  while IFS= read -r -d : dir; do
    [ -x "$dir/python3" ] || continue
    if [ "$dir" = /usr/bin ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
    if "$dir/python3" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
      echo "$dir/python3"; return 0
    fi
  done <<< "$PATH:"
  return 1
}

echo "Checking tools..."
missing=()
find_python >/dev/null || missing+=(python)
for tool in yt-dlp ffmpeg deno; do have "$tool" || missing+=("$tool"); done

if [ "${#missing[@]}" -gt 0 ]; then
  have brew || fail "missing: ${missing[*]}. Install Homebrew from https://brew.sh, then run this script again."
  echo "Installing with Homebrew: ${missing[*]}"
  brew install "${missing[@]}"
  hash -r
fi
PYTHON="$(find_python)" || fail "python3 (3.8 or newer) was not found."
for tool in yt-dlp ffmpeg deno; do have "$tool" || fail "$tool was not found after installing."; done

# The browser starts the helper with a bare PATH, so the launcher sets one with the tools' folders.
HOST_PATH=""
for tool in yt-dlp ffmpeg deno; do
  dir="$(dirname "$(command -v "$tool")")"
  case ":$HOST_PATH:" in *":$dir:"*) ;; *) HOST_PATH="$HOST_PATH$dir:" ;; esac
done
HOST_PATH="${HOST_PATH}/usr/bin:/bin:/usr/sbin:/sbin"

{
  echo '#!/bin/bash'
  echo '# Created by install.sh for this Mac. Run install.sh again if you move the folder.'
  printf 'export PATH=%q\n' "$HOST_PATH"
  printf 'exec %q -I %q\n' "$PYTHON" "$HOST"
} > "$LAUNCHER"
chmod 755 "$LAUNCHER" "$HOST"

# Files from a downloaded ZIP are marked as quarantined, which can stop the browser running them.
xattr -d com.apple.quarantine "$LAUNCHER" "$HOST" >/dev/null 2>&1 || true

echo "Checking the helper..."
"$PYTHON" -I - "$LAUNCHER" <<'PY' || fail "the helper did not start correctly."
import json, struct, subprocess, sys
msg = json.dumps({"type": "ping"}).encode()
out = subprocess.run([sys.argv[1]], input=struct.pack("@I", len(msg)) + msg, stdout=subprocess.PIPE,
                     env={"HOME": "/", "PATH": "/usr/bin:/bin"}, timeout=60).stdout
reply = json.loads(out[4:].decode())
if not (reply.get("ytdlp") and reply.get("ffmpeg") and reply.get("deno")):
    sys.exit("The helper could not find its tools: %s" % reply)
print("Helper works, with yt-dlp " + reply["ytdlp"])
PY

installed=0
while IFS= read -r name; do
  dir="$BROWSERS/$name"
  [ -d "$dir" ] || continue
  mkdir -p "$dir/NativeMessagingHosts"
  "$PYTHON" -I - "$HOST_NAME" "$LAUNCHER" "$EXT_ID" > "$dir/NativeMessagingHosts/$HOST_NAME.json" <<'PY'
import json, sys
name, path, ext_id = sys.argv[1:]
print(json.dumps({
    "name": name,
    "description": "yt-dlp helper for YT Local Downloader",
    "path": path,
    "type": "stdio",
    "allowed_origins": ["chrome-extension://%s/" % ext_id],
}, indent=2))
PY
  echo "Registered with: $name"
  installed=1
done <<'LIST'
Google/Chrome
Google/Chrome Beta
Google/Chrome Canary
Chromium
BraveSoftware/Brave-Browser
Microsoft Edge
LIST
[ "$installed" = 1 ] || fail "no supported browser found. Open Chrome once, then run this script again."

cat <<EOF

Almost done. Load the extension in your browser:
  1. Open chrome://extensions and turn on Developer mode.
  2. Click "Load unpacked" and pick this folder:
       $ROOT/extension
     (If it is already loaded, click its reload icon instead.)
  3. Check that the extension ID is $EXT_ID
  4. Open a YouTube video and click the extension icon.

Keep this project folder where it is. If you move it, run install.sh again.
EOF
