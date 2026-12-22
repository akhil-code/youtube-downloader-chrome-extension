#!/usr/bin/env python3
"""Chrome native-messaging host that drives yt-dlp for the YT Local Downloader extension.

Protocol: each message is a 4-byte native-endian length followed by UTF-8 JSON.
Requests from the extension ("cookies" is optional, and only sent for videos that need a sign-in):
  {"type": "formats",  "url": str, "cookies": str}
  {"type": "download", "url": str, "cookies": str, "video": str, "audio": str,
   "container": str, "audioConvert": str, "outDir": str}
  {"type": "cancel"}
  {"type": "reveal", "path": str}
  {"type": "ping"}
Errors are {"type": "error", "message": str, "needsSignIn": bool}.
"""
import glob
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlparse

ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
FORMAT_ID_RE = re.compile(r"[A-Za-z0-9_-]+")
CONTAINERS = {"mp4", "mkv", "webm", "mov"}
AUDIO_CONVERT = {"mp3", "m4a", "opus", "wav", "flac"}
FORMATS_TIMEOUT = 180
# YouTube now and then refuses a stream with a 403. A new run looks up fresh links and usually works.
RETRIES_ON_403 = 3
RETRY_DELAY = 2

# For "Best available", only consider streams the container can hold. mp4 and mkv take anything
# YouTube serves. extension/shared.js has the matching rules for formats picked by hand.
BEST_VIDEO_FILTER = {"webm": "[vcodec~='^(vp0?[89]|av01)']", "mov": "[vcodec~='^(avc1|h264|hvc1|hev1)']"}
BEST_AUDIO_FILTER = {"webm": "[acodec~='^(opus|vorbis)']", "mov": "[acodec~='^(mp4a|aac)']"}

SIGN_IN_RE = re.compile(
    r"sign in|log ?in|--cookies|members[- ]only|join this channel|private video|age[- ]restricted", re.I)

COOKIE_PREFIX = "ytdl-cookies-"
WORK_PREFIX = ".ytdl-work-"

_send_lock = threading.Lock()


class HostError(Exception):
    """An error whose text is meant for the user."""


def send(obj):
    data = json.dumps(obj).encode("utf-8")
    with _send_lock:
        try:
            sys.stdout.buffer.write(struct.pack("@I", len(data)) + data)
            sys.stdout.buffer.flush()
        except (BrokenPipeError, ValueError):
            pass  # the browser has gone; shutdown happens when stdin closes


def send_error(message):
    send({"type": "error", "message": message, "needsSignIn": bool(SIGN_IN_RE.search(message))})


def read_message():
    raw_len = sys.stdin.buffer.read(4)
    if len(raw_len) < 4:
        return None
    (length,) = struct.unpack("@I", raw_len)
    data = sys.stdin.buffer.read(length)
    return json.loads(data.decode("utf-8")) if len(data) == length else None


def video_url(url):
    """Return a clean single-video URL, or raise if the URL is not one YouTube video."""
    try:
        parts = urlparse(url or "")
        host = (parts.hostname or "").lower()
    except ValueError:
        parts, host = None, ""
    if host not in ALLOWED_HOSTS:
        raise HostError("Only YouTube URLs are supported.")
    path = [p for p in parts.path.split("/") if p]
    vid = ""
    if host == "youtu.be":
        vid = path[0] if path else ""
    elif path[:1] == ["watch"]:
        vid = parse_qs(parts.query).get("v", [""])[0]
    elif len(path) >= 2 and path[0] in ("shorts", "live", "embed", "v"):
        vid = path[1]
    if not VIDEO_ID_RE.fullmatch(vid):
        raise HostError("That page is not a single video. Open a video and try again.")
    site = "music.youtube.com" if host == "music.youtube.com" else "www.youtube.com"
    return f"https://{site}/watch?v={vid}"


# --- Temporary files -------------------------------------------------------------------------
# Names carry the helper's process id, so files left by a helper that was killed outright can be
# recognised and removed the next time one starts.

def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def sweep(folder, prefix):
    for path in glob.glob(os.path.join(glob.escape(folder), prefix + "*")):
        m = re.match(re.escape(prefix) + r"(\d+)-", os.path.basename(path))
        # Version 1.0 cookie files have no process id, and nothing uses them any more.
        if (m and _pid_alive(int(m.group(1)))) or (not m and prefix != COOKIE_PREFIX):
            continue
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            _unlink(path)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def write_cookies(text):
    """Write the Netscape cookie jar to a temp file only this user can read (mkstemp uses 0600)."""
    fd, path = tempfile.mkstemp(prefix=f"{COOKIE_PREFIX}{os.getpid()}-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def move_without_overwriting(src, folder):
    stem, ext = os.path.splitext(os.path.basename(src))
    dest, n = os.path.join(folder, stem + ext), 2
    while os.path.lexists(dest):
        dest = os.path.join(folder, f"{stem} ({n}){ext}")
        n += 1
    os.rename(src, dest)
    return dest


# --- Running yt-dlp --------------------------------------------------------------------------

class Job:
    """One yt-dlp run, with the temp files that belong to it."""

    def __init__(self, args, url, cookies, work_dir=None, merge_stderr=False):
        self.cancelled = False
        self.work_dir = work_dir
        self.cookie_path = None
        self._lock = threading.Lock()
        try:
            exe = shutil.which("yt-dlp")
            if not exe:
                raise HostError("yt-dlp was not found. Run install.sh again.")
            self._cmd = [exe, "--ignore-config", "--no-playlist", *args]
            if cookies:
                self.cookie_path = write_cookies(cookies)
                self._cmd += ["--cookies", self.cookie_path]
            self._cmd += ["--", url]
            self._stderr = subprocess.STDOUT if merge_stderr else subprocess.PIPE
            self.launch()
        except BaseException:
            self.cleanup()
            raise

    def launch(self):
        """Start yt-dlp, or start it again. Returns False if the job was cancelled in the meantime."""
        with self._lock:
            if self.cancelled:
                return False
            # A separate process group lets stop() end ffmpeg together with yt-dlp.
            self.proc = subprocess.Popen(
                self._cmd, cwd=self.work_dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=self._stderr, encoding="utf-8", errors="replace", start_new_session=True,
                env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"})
            return True

    def _signal(self, sig):
        try:
            os.killpg(self.proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def stop(self):
        with self._lock:
            self.cancelled = True
        if self.proc.poll() is None:
            self._signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
            self._signal(signal.SIGKILL)

    def cleanup(self):
        with self._lock:
            if self.cookie_path:
                _unlink(self.cookie_path)
            if self.work_dir:
                shutil.rmtree(self.work_dir, ignore_errors=True)


def _last_error(lines):
    lines = [line for line in lines if line.strip()]
    errors = [line for line in lines if line.startswith("ERROR")]
    text = (errors or lines or ["yt-dlp failed without giving a reason."])[-1]
    return re.sub(r"^ERROR:\s*", "", text)[:500]


def _num(v):
    return v if isinstance(v, (int, float)) else None


def start_formats(msg):
    job = Job(["-J", "--no-warnings"], video_url(msg.get("url")), msg.get("cookies"))

    def run():
        try:
            out, err = job.proc.communicate(timeout=FORMATS_TIMEOUT)
            if job.cancelled:
                return
            if job.proc.returncode != 0:
                raise HostError(_last_error(err.splitlines()))
            send(describe_formats(json.loads(out)))
        except subprocess.TimeoutExpired:
            job.stop()
            send_error("YouTube took too long to answer. Try again.")
        except Exception as e:  # noqa: BLE001
            send_error(str(e))
        finally:
            job.cleanup()

    return job, run


def describe_formats(info):
    video, audio = [], []
    for f in info.get("formats") or []:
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
    if not video and not audio:
        raise HostError("No downloadable formats were found for this video.")

    video.sort(key=lambda x: (x["height"] or 0, x["fps"] or 0, x["tbr"] or 0), reverse=True)
    audio.sort(key=lambda x: (x["abr"] or x["tbr"] or 0), reverse=True)
    warning = ""
    if not shutil.which("deno"):
        warning = "deno is not installed, so some formats may be missing. Run install.sh again to add it."
    return {
        "type": "formats",
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "video": video,
        "audio": audio,
        "warning": warning,
    }


def format_args(msg):
    """Turn the popup's choices into yt-dlp arguments."""
    v, a = msg.get("video") or "", msg.get("audio") or ""
    container, convert = msg.get("container") or "", msg.get("audioConvert") or ""
    for fid in (v, a):
        if fid and not FORMAT_ID_RE.fullmatch(fid):
            raise HostError("Invalid format id.")
    if not v and not a:
        raise HostError("Pick a video and/or audio format.")
    if container and container not in CONTAINERS or convert and convert not in AUDIO_CONVERT:
        raise HostError("Unknown file type.")

    v_filter = BEST_VIDEO_FILTER.get(container, "") if v else ""
    a_filter = BEST_AUDIO_FILTER.get(container, "") if v else ""
    v_spec = f"bv*{v_filter}" if v == "best" else v
    a_spec = f"ba{a_filter}" if a == "best" else a
    fmt = "+".join(x for x in (v_spec, a_spec) if x)
    if v == "best" and a == "best" and not v_filter:
        fmt += "/b"

    args = ["-f", fmt]
    if v and container:
        # Remuxing covers a single stream, and does nothing when the merge already gave this container.
        args += ["--merge-output-format", container, "--remux-video", container]
    if a and not v and convert:
        args += ["-x", "--audio-format", convert, "--audio-quality", "0"]
    return args


def _parse_progress(line):
    # "YTDLP_PROGRESS <vcodec> <downloaded> <total> <total_estimate> <speed> <eta>"
    fields = line.split()[1:]
    vals = []
    for p in fields[1:6]:
        try:
            vals.append(float(p))
        except ValueError:
            vals.append(None)
    vals += [None] * (5 - len(vals))
    done, total, est, speed, eta = vals
    total = total or est
    return {
        "type": "progress",
        "stage": "Downloading audio" if fields[:1] == ["none"] else "Downloading video",
        "percent": min(done / total * 100, 100) if done is not None and total else None,
        "total": total,
        "speed": speed,
        "eta": eta,
    }


def start_download(msg):
    url = video_url(msg.get("url"))
    args = format_args(msg)
    out_dir = os.path.expanduser((msg.get("outDir") or "").strip() or "~/Downloads")
    if not os.path.isabs(out_dir):
        raise HostError("Enter the full path of the save folder, such as ~/Downloads.")
    try:
        os.makedirs(out_dir, exist_ok=True)
        sweep(out_dir, WORK_PREFIX)
        # Download in a hidden folder and move only the finished file out of it. Cancelled or failed
        # runs then leave nothing behind, and files you already have are never reused or replaced.
        work_dir = tempfile.mkdtemp(prefix=f"{WORK_PREFIX}{os.getpid()}-", dir=out_dir)
    except OSError as e:
        raise HostError(f"Can't save to {out_dir}: {e.strerror}.") from e

    job = Job([
        *args, "--newline", "--progress", "--progress-delta", "0.25", "--no-simulate",
        "-o", "%(title).180B [%(id)s]%(height& {}p|)s.%(ext)s",
        "--progress-template",
        "download:YTDLP_PROGRESS %(info.vcodec)s %(progress.downloaded_bytes)s %(progress.total_bytes)s "
        "%(progress.total_bytes_estimate)s %(progress.speed)s %(progress.eta)s",
        "--progress-template", "postprocess:YTDLP_POST %(progress.postprocessor)s",
        "--print", "after_move:YTDLP_FILE %(filepath)s",
    ], url, msg.get("cookies"), work_dir, merge_stderr=True)

    def follow():
        """Pass on yt-dlp's progress until it ends. Returns the file it made and its last lines."""
        made, tail = None, []
        with job.proc.stdout as output:
            for line in output:
                line = line.rstrip("\n")
                if line.startswith("YTDLP_PROGRESS "):
                    send(_parse_progress(line))
                elif line.startswith("YTDLP_POST "):
                    if line.split()[-1] in ("Merger", "ExtractAudio", "VideoRemuxer"):
                        send({"type": "stage", "text": "Processing with ffmpeg…"})
                elif line.startswith("YTDLP_FILE "):
                    made = os.path.join(work_dir, line[len("YTDLP_FILE "):])
                elif line.strip():
                    tail = (tail + [line])[-20:]
        return made, tail

    def run():
        result = None
        try:
            made, tail = follow()
            code = job.proc.wait()
            for _ in range(RETRIES_ON_403):
                if code == 0 or job.cancelled or "HTTP Error 403" not in _last_error(tail):
                    break
                send({"type": "stage", "text": "YouTube refused the download. Trying again…"})
                time.sleep(RETRY_DELAY)
                if job.launch():  # finished streams are still in the work folder, so they are kept
                    made, tail = follow()
                    code = job.proc.wait()
            if job.cancelled:
                result = {"type": "cancelled"}
            elif code != 0 or not made:
                message = _last_error(tail)
                if "Postprocessing" in message:
                    message = f"ffmpeg could not make this file. Try mkv, which accepts most formats. ({message})"
                raise HostError(message)
            else:
                result = {"type": "done", "path": move_without_overwriting(made, out_dir)}
        except Exception as e:  # noqa: BLE001
            job.cleanup()
            send_error(str(e))
        finally:
            job.cleanup()
        if result:
            send(result)

    return job, run


def _exit_on_signal(_signum, _frame):
    sys.exit(0)


def main():
    signal.signal(signal.SIGTERM, _exit_on_signal)
    signal.signal(signal.SIGHUP, _exit_on_signal)
    sweep(tempfile.gettempdir(), COOKIE_PREFIX)
    job = worker = None
    try:
        while True:
            msg = read_message()
            if msg is None:
                break
            kind = msg.get("type")
            try:
                if kind in ("formats", "download"):
                    if worker and worker.is_alive():
                        raise HostError("A download is already running.")
                    job, run = (start_formats if kind == "formats" else start_download)(msg)
                    worker = threading.Thread(target=run, daemon=True)
                    worker.start()
                elif kind == "cancel":
                    if job:
                        job.stop()
                elif kind == "reveal":
                    path = msg.get("path") or ""
                    if not os.path.exists(path):
                        raise HostError("The file has been moved or deleted.")
                    subprocess.run(["open", "-R", path], check=False)
                    send({"type": "ok"})
                elif kind == "ping":
                    exe = shutil.which("yt-dlp")
                    ver = subprocess.run([exe, "--version"], capture_output=True, text=True) if exe else None
                    send({"type": "pong", "ytdlp": ver.stdout.strip() if ver else None,
                          "ffmpeg": bool(shutil.which("ffmpeg")), "deno": bool(shutil.which("deno"))})
            except Exception as e:  # noqa: BLE001
                send_error(str(e))
    finally:
        # The browser quit, or the extension closed the connection.
        if job:
            job.stop()
            job.cleanup()
        if worker:
            worker.join(timeout=1)


if __name__ == "__main__":
    main()
