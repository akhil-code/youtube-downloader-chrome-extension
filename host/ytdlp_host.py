#!/usr/bin/env python3
"""Chrome native-messaging host that drives yt-dlp for the YT Local Downloader extension.

Protocol: each message is a 4-byte native-endian length followed by UTF-8 JSON.
Requests from the extension:
  {"type": "formats",  "url": str, "cookies": str}
  {"type": "download", "url": str, "cookies": str, "video": str, "audio": str,
   "container": str, "audioConvert": str, "outDir": str}
  {"type": "cancel"}
  {"type": "reveal", "path": str}
"""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlparse

YTDLP = shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
FORMAT_ID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
CONTAINERS = {"mp4", "mkv", "webm", "mov"}
AUDIO_CONVERT = {"mp3", "m4a", "opus", "wav", "flac"}

_send_lock = threading.Lock()
_proc = None
_proc_lock = threading.Lock()


def send(obj):
    data = json.dumps(obj).encode("utf-8")
    with _send_lock:
        sys.stdout.buffer.write(struct.pack("@I", len(data)))
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def read_message():
    raw_len = sys.stdin.buffer.read(4)
    if len(raw_len) < 4:
        return None
    (length,) = struct.unpack("@I", raw_len)
    return json.loads(sys.stdin.buffer.read(length).decode("utf-8"))


def check_url(url):
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        host = ""
    if host not in ALLOWED_HOSTS:
        raise ValueError("Only YouTube URLs are supported.")
    return url


def write_cookies(text):
    """Write the Netscape cookie jar to a private temp file; caller deletes it."""
    if not text:
        return None
    fd, path = tempfile.mkstemp(prefix="ytdl-cookies-", suffix=".txt")
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    return path


def _num(v):
    return v if isinstance(v, (int, float)) else None


def list_formats(msg):
    url = check_url(msg.get("url", ""))
    cookie_path = write_cookies(msg.get("cookies"))
    try:
        cmd = [YTDLP, "-J", "--no-playlist", "--no-warnings"]
        if cookie_path:
            cmd += ["--cookies", cookie_path]
        cmd.append(url)
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if res.returncode != 0:
            raise RuntimeError(_last_error(res.stderr) or "yt-dlp failed to read the video.")
        info = json.loads(res.stdout)
    finally:
        if cookie_path:
            os.unlink(cookie_path)

    video, audio = [], []
    for f in info.get("formats", []):
        if f.get("ext") == "mhtml":  # storyboard thumbnails
            continue
        item = {
            "id": f.get("format_id"),
            "ext": f.get("ext"),
            "note": f.get("format_note") or "",
            "vcodec": f.get("vcodec") or "none",
            "acodec": f.get("acodec") or "none",
            "height": _num(f.get("height")),
            "width": _num(f.get("width")),
            "fps": _num(f.get("fps")),
            "abr": _num(f.get("abr")),
            "tbr": _num(f.get("tbr")),
            "size": _num(f.get("filesize")) or _num(f.get("filesize_approx")),
            "protocol": f.get("protocol") or "",
            "lang": f.get("language"),
        }
        if item["vcodec"] != "none":
            video.append(item)
        elif item["acodec"] != "none":
            audio.append(item)

    video.sort(key=lambda x: (x["height"] or 0, x["fps"] or 0, x["tbr"] or 0), reverse=True)
    audio.sort(key=lambda x: (x["abr"] or x["tbr"] or 0), reverse=True)
    return {
        "type": "formats",
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "video": video,
        "audio": audio,
    }


def _last_error(stderr):
    lines = [l for l in (stderr or "").splitlines() if l.strip()]
    errs = [l for l in lines if l.startswith("ERROR")]
    return (errs or lines or [""])[-1][:500]


def _parse_progress(line):
    # "YTDLP_PROGRESS <downloaded> <total> <total_estimate> <speed> <eta>"
    parts = line.split()[1:]
    vals = []
    for p in parts:
        try:
            vals.append(float(p))
        except ValueError:
            vals.append(None)
    while len(vals) < 5:
        vals.append(None)
    done, total, est, speed, eta = vals[:5]
    total = total or est
    return {
        "type": "progress",
        "percent": (done / total * 100) if done and total else None,
        "downloaded": done,
        "total": total,
        "speed": speed,
        "eta": eta,
    }


def download(msg):
    global _proc
    url = check_url(msg.get("url", ""))
    v, a = msg.get("video") or "", msg.get("audio") or ""
    for fid in (v, a):
        if fid and fid not in ("best",) and not FORMAT_ID_RE.match(fid):
            raise ValueError("Invalid format id.")
    if not v and not a:
        raise ValueError("Pick a video and/or audio format.")
    v_spec = "bv*" if v == "best" else v
    a_spec = "ba" if a == "best" else a
    fmt = "+".join(x for x in (v_spec, a_spec) if x)
    if v == "best" and a == "best":
        fmt = "bv*+ba/b"

    out_dir = os.path.expanduser(msg.get("outDir") or "~/Downloads")
    os.makedirs(out_dir, exist_ok=True)

    cmd = [
        YTDLP, "--no-playlist", "--newline", "--progress", "--no-simulate",
        "-f", fmt,
        "-P", out_dir,
        "-o", "%(title)s [%(id)s].%(ext)s",
        "--progress-template",
        "download:YTDLP_PROGRESS %(progress.downloaded_bytes)s %(progress.total_bytes)s "
        "%(progress.total_bytes_estimate)s %(progress.speed)s %(progress.eta)s",
        "--print", "after_move:YTDLP_FILE %(filepath)s",
    ]
    container = msg.get("container") or ""
    convert = msg.get("audioConvert") or ""
    if v and a and container in CONTAINERS:
        cmd += ["--merge-output-format", container]
    if v and not a and container in CONTAINERS:
        cmd += ["--remux-video", container]
    if a and not v and convert in AUDIO_CONVERT:
        cmd += ["-x", "--audio-format", convert, "--audio-quality", "0"]

    cookie_path = write_cookies(msg.get("cookies"))
    if cookie_path:
        cmd += ["--cookies", cookie_path]
    cmd.append(url)

    def run():
        global _proc
        final_path, tail, part = None, [], 0
        try:
            with _proc_lock:
                _proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         text=True, bufsize=1)
            send({"type": "started", "format": fmt})
            for line in _proc.stdout:
                line = line.rstrip("\n")
                if line.startswith("YTDLP_PROGRESS"):
                    send(_parse_progress(line))
                elif line.startswith("YTDLP_FILE "):
                    final_path = line[len("YTDLP_FILE "):]
                elif line.strip():
                    tail = (tail + [line])[-20:]
                    if line.startswith("[download] Destination:"):
                        part += 1
                        label = "video" if part == 1 and v else "audio"
                        send({"type": "stage", "text": f"Downloading {label} stream…"})
                    if "[Merger]" in line or "[ExtractAudio]" in line or "[VideoRemuxer]" in line:
                        send({"type": "stage", "text": "Processing with ffmpeg…"})
            code = _proc.wait()
            if code == 0:
                send({"type": "done", "path": final_path})
            elif code < 0:
                send({"type": "cancelled"})
            else:
                errs = [l for l in tail if l.startswith("ERROR")]
                send({"type": "error", "message": (errs or tail or ["yt-dlp failed"])[-1][:500]})
        except Exception as e:  # noqa: BLE001
            send({"type": "error", "message": str(e)})
        finally:
            with _proc_lock:
                _proc = None
            if cookie_path and os.path.exists(cookie_path):
                os.unlink(cookie_path)

    threading.Thread(target=run, daemon=True).start()


def cancel():
    with _proc_lock:
        if _proc and _proc.poll() is None:
            _proc.terminate()


def main():
    while True:
        msg = read_message()
        if msg is None:
            cancel()
            break
        kind = msg.get("type")
        try:
            if kind == "formats":
                send(list_formats(msg))
            elif kind == "download":
                with _proc_lock:
                    busy = _proc is not None
                if busy:
                    send({"type": "error", "message": "A download is already running."})
                else:
                    download(msg)
            elif kind == "cancel":
                cancel()
            elif kind == "reveal":
                path = msg.get("path") or ""
                if os.path.exists(path):
                    subprocess.run(["open", "-R", path])
                send({"type": "ok"})
            elif kind == "ping":
                ver = subprocess.run([YTDLP, "--version"], capture_output=True, text=True)
                send({"type": "pong", "ytdlp": ver.stdout.strip()})
        except Exception as e:  # noqa: BLE001
            send({"type": "error", "message": str(e)})


if __name__ == "__main__":
    main()
