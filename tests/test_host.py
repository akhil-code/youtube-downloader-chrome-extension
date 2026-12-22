"""Tests for the helper. Run with: python3 -m unittest discover tests

They start the real helper with a stand-in for yt-dlp, so they need no network.
"""
import json
import os
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest

HOST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "host", "ytdlp_host.py")
VIDEO = "https://www.youtube.com/watch?v=abcdefghijk"

FAKE_YTDLP = r'''#!%s
import json, os, sys, time
args = sys.argv[1:]
mode = os.environ.get("FAKE_MODE", "")
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
with open(os.environ["FAKE_LOG"] + ".pid", "w") as f:
    f.write(str(os.getpid()))
if mode == "signin" and "--cookies" not in args:
    sys.exit("ERROR: [youtube] abcdefghijk: Sign in to confirm your age. Use --cookies for the authentication")
if "-J" in args:
    if mode == "slow":
        time.sleep(30)
    print(json.dumps({"title": "T", "formats": [
        {"format_id": "137", "ext": "mp4", "vcodec": "avc1", "acodec": "none", "height": 1080},
        {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a", "abr": 128}]}))
    sys.exit()
open("Vidéo [abcdefghijk].mp4.part", "w").close()
print("YTDLP_PROGRESS avc1 50 100 NA 10 5", flush=True)
if mode == "slow":
    time.sleep(30)
if mode.startswith("403"):
    with open(os.environ["FAKE_LOG"]) as f:
        runs = len(f.readlines())
    if mode == "403always" or runs < 3:
        print("ERROR: unable to download video data: HTTP Error 403: Forbidden")
        sys.exit(1)
if mode == "fail":
    print("ERROR: Postprocessing: Error opening output files: Invalid argument")
    sys.exit(1)
os.rename("Vidéo [abcdefghijk].mp4.part", "Vidéo [abcdefghijk].mp4")
print("YTDLP_FILE Vidéo [abcdefghijk].mp4")
''' % sys.executable


class HostTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = self._dir.name
        self.bin, self.tmp, self.out = (os.path.join(self.root, d) for d in ("bin", "tmp", "out"))
        for d in (self.bin, self.tmp, self.out):
            os.mkdir(d)
        self.log = os.path.join(self.root, "log")
        fake = os.path.join(self.bin, "yt-dlp")
        with open(fake, "w", encoding="utf-8") as f:
            f.write(FAKE_YTDLP)
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)

    def start(self, mode=""):
        env = {"PATH": self.bin + ":/usr/bin:/bin", "TMPDIR": self.tmp, "HOME": self.root,
               "FAKE_MODE": mode, "FAKE_LOG": self.log}
        p = subprocess.Popen([sys.executable, "-I", HOST], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.addCleanup(p.stdin.close)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    @staticmethod
    def write(p, msg):
        data = json.dumps(msg).encode()
        p.stdin.write(struct.pack("@I", len(data)) + data)
        p.stdin.flush()

    @staticmethod
    def read(p):
        return json.loads(p.stdout.read(struct.unpack("@I", p.stdout.read(4))[0]))

    def ask(self, msg, mode=""):
        p = self.start(mode)
        self.write(p, msg)
        reply = self.read(p)
        while reply["type"] in ("progress", "stage"):
            reply = self.read(p)
        p.stdin.close()
        p.wait(5)
        return reply

    def job(self, **changes):
        return {"type": "download", "url": VIDEO, "cookies": "secret", "video": "137", "audio": "140",
                "container": "mp4", "outDir": self.out, **changes}

    def args(self):
        with open(self.log) as f:
            return json.loads(f.readlines()[-1])

    def test_only_single_videos_are_accepted(self):
        for url in ("https://www.youtube.com/", "https://www.youtube.com/@someone/videos",
                    "https://www.youtube.com/playlist?list=PL123", "https://www.youtube.com/watch?list=PL123",
                    "https://example.com/watch?v=abcdefghijk", "file:///etc/passwd", "--exec=x", "", None):
            for kind in ("formats", "download"):
                self.assertEqual(self.ask(self.job(type=kind, url=url))["type"], "error", url)
        self.assertFalse(os.path.exists(self.log), "yt-dlp must not run")

    def test_video_urls_are_reduced_to_the_video(self):
        for url in (VIDEO + "&list=PL123&index=2", "https://youtu.be/abcdefghijk?t=5",
                    "https://m.youtube.com/shorts/abcdefghijk", "https://www.youtube.com/live/abcdefghijk"):
            self.assertEqual(self.ask({"type": "formats", "url": url})["type"], "formats", url)
            self.assertEqual(self.args()[-1], VIDEO)

    def test_formats_without_cookies(self):
        reply = self.ask({"type": "formats", "url": VIDEO})
        self.assertEqual([f["id"] for f in reply["video"] + reply["audio"]], ["137", "140"])
        self.assertIn("--ignore-config", self.args())
        self.assertNotIn("--cookies", self.args())

    def test_sign_in_errors_are_flagged(self):
        for kind in ("formats", "download"):
            self.assertTrue(self.ask(self.job(type=kind, cookies=""), "signin")["needsSignIn"])
        self.assertEqual(self.ask(self.job(type="formats"), "signin")["type"], "formats")

    def test_download_never_reuses_or_replaces_a_file(self):
        first, second = self.ask(self.job()), self.ask(self.job(video="136"))
        self.assertEqual(os.path.basename(first["path"]), "Vidéo [abcdefghijk].mp4")
        self.assertEqual(os.path.basename(second["path"]), "Vidéo [abcdefghijk] (2).mp4")
        self.assertEqual(len(os.listdir(self.out)), 2)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_failed_download_leaves_nothing(self):
        reply = self.ask(self.job(), "fail")
        self.assertIn("mkv", reply["message"])
        self.assertEqual(os.listdir(self.out) + os.listdir(self.tmp), [])

    def test_403_is_retried(self):
        self.assertEqual(self.ask(self.job(), "403twice")["type"], "done")
        with open(self.log) as f:
            self.assertEqual(len(f.readlines()), 3)

    def test_403_gives_up_and_can_be_cancelled(self):
        self.assertIn("403", self.ask(self.job(), "403always")["message"])
        p = self.start("403always")
        self.write(p, self.job())
        while self.read(p)["type"] != "stage":
            pass
        self.write(p, {"type": "cancel"})
        self.assertEqual(self.read(p)["type"], "cancelled")
        self.assertEqual(os.listdir(self.out) + os.listdir(self.tmp), [])

    def test_cancel_leaves_nothing(self):
        p = self.start("slow")
        self.write(p, self.job())
        self.assertEqual(self.read(p)["percent"], 50)
        self.assertEqual(len(os.listdir(self.tmp)), 1)
        self.write(p, {"type": "cancel"})
        self.assertEqual(self.read(p)["type"], "cancelled")
        self.assertEqual(os.listdir(self.out) + os.listdir(self.tmp), [])

    def test_browser_quitting_leaves_nothing(self):
        for kind in ("download", "formats"):
            p = self.start("slow")
            self.write(p, self.job(type=kind))
            deadline = time.time() + 5
            while not os.listdir(self.tmp) and time.time() < deadline:
                time.sleep(0.02)
            self.assertEqual(len(os.listdir(self.tmp)), 1)
            p.stdin.close()
            p.wait(5)
            self.assertEqual(os.listdir(self.out) + os.listdir(self.tmp), [], kind)

    def test_leftovers_of_a_killed_helper_are_removed_next_time(self):
        p = self.start("slow")
        self.write(p, self.job())
        self.read(p)
        p.kill()
        p.wait()
        with open(self.log + ".pid") as f:
            os.kill(int(f.read()), signal.SIGKILL)  # nothing else stops the stand-in now
        self.assertEqual((len(os.listdir(self.out)), len(os.listdir(self.tmp))), (1, 1))
        open(os.path.join(self.tmp, "ytdl-cookies-abc_1234.txt"), "w").close()  # left by version 1.0
        self.ask(self.job())
        self.assertEqual(os.listdir(self.out), ["Vidéo [abcdefghijk].mp4"])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_best_only_picks_streams_that_fit_the_container(self):
        self.ask(self.job(video="best", audio="best", container="webm"))
        fmt = self.args()[self.args().index("-f") + 1]
        self.assertIn("opus", fmt)
        self.assertNotIn("/b", fmt)
        self.ask(self.job(video="best", audio="best"))
        self.assertIn("bv*+ba/b", self.args())

    def test_bad_requests(self):
        for change in ({"video": "a b"}, {"video": "", "audio": ""}, {"container": "exe"}, {"outDir": "Movies"}):
            self.assertEqual(self.ask(self.job(**change))["type"], "error", change)


if __name__ == "__main__":
    unittest.main()
