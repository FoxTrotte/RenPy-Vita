"""Host tests for tools/convert_movies.py, the PC movie converter (D-059,
TEST_REPORT 7bz).

Its rules must be the Vita's: the file fingerprint and the output size are
compared with the C functions (assets/movie_convert.c) on the same inputs,
and a run with stand-in ffmpeg/ffprobe programs must write a movies.txt
that the launcher's reader (vita_launcher.movie_cache_load) maps.
"""

import importlib.util
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "convert_movies.py"
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"

C_HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "assets/movie_convert.h"
int main(int argc, char **argv) {
    if (strcmp(argv[1], "name") == 0) {
        for (int i = 2; i < argc; i++) { char n[21]; movie_cache_name(argv[i], n); printf("%s\n", n); }
    } else if (strcmp(argv[1], "fp") == 0) {
        for (int i = 2; i + 1 < argc; i += 2)
            printf("%016llx\n", (unsigned long long)movie_fingerprint(argv[i], strtoull(argv[i + 1], NULL, 10)));
    } else {
        for (int i = 2; i + 1 < argc; i += 2) { int w, h; movie_fit(atoi(argv[i]), atoi(argv[i + 1]), 960, 544, &w, &h); printf("%d %d\n", w, h); }
    }
    return 0;
}
"""

FAKE_FFPROBE = r'''#!/usr/bin/env python3
import json, sys
path = sys.argv[-1]
if "logo" in path:
    s = {"codec_type": "video", "codec_name": "vp9", "width": 1056, "height": 950, "pix_fmt": "yuv420p", "field_order": "progressive"}
else:
    s = {"codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720, "profile": "High", "pix_fmt": "yuv420p", "field_order": "progressive"}
print(json.dumps({"streams": [s, {"codec_type": "audio"}], "format": {"duration": "4.5"}}))
'''

FAKE_FFMPEG = r'''#!/usr/bin/env python3
import shutil, sys
args = sys.argv[1:]
shutil.copyfile(args[args.index("-i") + 1], args[-1])
with open(args[-1] + ".args", "w") as f:
    f.write(" ".join(args))
'''


def load_tool():
    spec = importlib.util.spec_from_file_location("convert_movies_under_test", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def have_cc():
    return shutil.which("cc") and shutil.which("pkg-config") and subprocess.run(
        ["pkg-config", "--exists", "libavformat", "libavcodec", "libswscale", "libavutil"]).returncode == 0


class TestConvertMoviesTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.tool = load_tool()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @unittest.skipUnless(have_cc(), "no host C compiler or FFmpeg development files")
    def test_same_fingerprint_and_size_as_the_vita(self):
        flags = subprocess.run(["pkg-config", "--cflags", "--libs", "libavformat", "libavcodec", "libswscale",
                                "libavutil"], capture_output=True, text=True, check=True).stdout.split()
        src = os.path.join(self.tmp, "h.c")
        exe = os.path.join(self.tmp, "h")
        with open(src, "w") as f:
            f.write(C_HARNESS)
        subprocess.run(["cc", "-std=c11", "-D_POSIX_C_SOURCE=200809L", "-I", str(ROOT), src,
                        str(ROOT / "assets" / "movie_convert.c"), "-o", exe] + flags, check=True)
        rnd = random.Random(7)
        args, expected = [], []
        for size in (0, 5, 1 << 20, (1 << 20) + 1, (2 << 20) - 3, (2 << 20) + 9, (3 << 20) + 7):
            p = os.path.join(self.tmp, "f%d.bin" % size)
            with open(p, "wb") as f:
                f.write(bytes(rnd.getrandbits(8) for _ in range(size)))
            args += [p, str(size)]
            expected.append("%016x" % self.tool.fingerprint(p, size))
        out = subprocess.run([exe, "fp"] + args, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out, expected)
        sizes = [(1920, 1080), (1056, 950), (640, 360), (1080, 1920), (961, 541), (1280, 720), (720, 480), (3, 3)]
        out = subprocess.run([exe, "fit"] + [str(v) for s in sizes for v in s], capture_output=True, text=True,
                             check=True).stdout.splitlines()
        self.assertEqual(out, ["%d %d" % self.tool.fit(w, h) for w, h in sizes])
        paths = ["images/animations/logo/anim_logo1.webm", "tl/ru/images/x.webm", "movies/é intro.mp4"]
        out = subprocess.run([exe, "name"] + paths, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out, [self.tool.cache_name(p) for p in paths])
        ns = {"__name__": "vita_launcher_under_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        self.assertEqual(out, [ns["movie_cache_name"](p) for p in paths])

    def test_rules(self):
        t = self.tool
        self.assertTrue(t.plays_in_hardware({"codec": "h264", "profile": 100, "pix_fmt": "yuv420p",
                                             "width": 1280, "height": 720}))
        self.assertFalse(t.plays_in_hardware({"codec": "h264", "profile": 100, "pix_fmt": "yuv420p",
                                              "width": 1920, "height": 1080}))
        self.assertFalse(t.plays_in_hardware({"codec": "vp9", "profile": 0, "pix_fmt": "yuv420p",
                                              "width": 960, "height": 540}))
        self.assertFalse(t.plays_in_hardware({"codec": "h264", "profile": 110, "pix_fmt": "yuv420p10le",
                                              "width": 960, "height": 540}))

    def test_run_writes_a_cache_the_launcher_reads(self):
        bins = os.path.join(self.tmp, "bin")
        os.makedirs(bins, exist_ok=True)
        for name, text in (("ffprobe", FAKE_FFPROBE), ("ffmpeg", FAKE_FFMPEG)):
            p = os.path.join(bins, name)
            with open(p, "w") as f:
                f.write(text)
            os.chmod(p, 0o755)
        game = os.path.join(self.tmp, "My Game-1.0-pc")
        inner = os.path.join(game, "MyGame-1.0", "game")  # zipped with an inner folder
        os.makedirs(os.path.join(inner, "images", "logo"))
        os.makedirs(os.path.join(inner, "cache"))
        for rel, size in (("images/logo/anim_logo.webm", 3000), ("intro.mp4", 500), ("cache/skip.webm", 10)):
            with open(os.path.join(inner, *rel.split("/")), "wb") as f:
                f.write(os.urandom(size))
        out = os.path.join(self.tmp, "out")
        code = self.tool.main([game, "--out", out, "--ffmpeg", os.path.join(bins, "ffmpeg"),
                               "--ffprobe", os.path.join(bins, "ffprobe")])
        self.assertEqual(code, 0)
        cache = os.path.join(out, "My Game-1.0-pc")
        rows = [l.split("\t") for l in open(os.path.join(cache, "movies.txt")) if not l.startswith("#")]
        by = {r[0]: r for r in rows}
        self.assertEqual(set(by), {"images/logo/anim_logo.webm", "intro.mp4"})  # game/cache skipped
        logo = by["images/logo/anim_logo.webm"]
        self.assertEqual(logo[4], "conv")
        self.assertEqual(logo[8], self.tool.SETTINGS_ID)
        self.assertEqual(logo[9], "604x544")
        self.assertEqual(logo[10].strip(), "pc")
        self.assertEqual(logo[3], "%016x" % self.tool.fingerprint(os.path.join(inner, "images", "logo",
                                                                              "anim_logo.webm"), 3000))
        self.assertEqual(by["intro.mp4"][4], "hw")
        name = self.tool.cache_name("images/logo/anim_logo.webm")
        args = open(os.path.join(cache, "movies", name + ".part.args")).read()
        self.assertIn("scale=604:544", args)
        self.assertIn("-c:a copy", args)
        # The launcher maps exactly the converted one.
        ns = {"__name__": "vita_launcher_under_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        mapping = ns["movie_cache_load"](cache)
        self.assertEqual(list(mapping), ["images/logo/anim_logo.webm"])


if __name__ == "__main__":
    unittest.main()
