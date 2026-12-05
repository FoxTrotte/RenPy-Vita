"""Host tests for assets/movie_convert.c, the movie converter (D-059,
TEST_REPORT 7bz).

The converter is portable C on FFmpeg's API, so it is compiled here against
the PC's FFmpeg (with libx264, libvpx and libopus, as Ubuntu builds it). A
VP9 + Opus WebM at 1280x720 is generated with the video fixture's
make_clip.c and converted; the result must be H.264 at 960x540 that the
Vita's hardware decoder takes, with the audio copied and the duration
kept. Cancelling must leave no file behind.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "assets/movie_convert.h"

static int failures;
#define CHECK(c) do { if (!(c)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)

static int calls;
static volatile int cancel_flag;

static void progress(void *ctx, double done, double total, long frames)
{
    (void)ctx; (void)total; (void)frames;
    calls++;
    if (done < 0) printf("negative progress\n");
}

static void cancel_soon(void *ctx, double done, double total, long frames)
{
    (void)ctx; (void)done; (void)total; (void)frames;
    cancel_flag = 1; /* the first report; the next packet stops it */
}

static void fit(void)
{
    int w, h;
    movie_fit(1920, 1080, 960, 544, &w, &h); CHECK(w == 960 && h == 540);
    movie_fit(1056, 950, 960, 544, &w, &h); CHECK(w == 604 && h == 544);
    movie_fit(640, 360, 960, 544, &w, &h); CHECK(w == 640 && h == 360);   /* never enlarged */
    movie_fit(1080, 1920, 960, 544, &w, &h); CHECK(w == 306 && h == 544); /* portrait */
    movie_fit(961, 541, 960, 544, &w, &h); CHECK(w == 960 && h == 540);
    printf("PASS fit\n");
}

int main(int argc, char **argv)
{
    MovieInfo src, dst;
    MovieConvertOptions o;
    MovieConvertResult r;
    struct stat st;
    char err[200];
    int rc;

    (void)argc;
    fit();
    CHECK(movie_probe(argv[1], &src, err, sizeof(err)) == 0);
    CHECK(strcmp(src.codec, "vp9") == 0 && src.width == 1280 && src.height == 720 && src.audio_streams == 1);
    CHECK(!movie_plays_in_hardware(&src));

    memset(&o, 0, sizeof(o));
    o.max_width = MOVIE_MAX_W; o.max_height = MOVIE_MAX_H; o.threads = 2;
    o.crf = MOVIE_CRF; o.preset = MOVIE_PRESET; o.progress = progress;
    rc = movie_convert(argv[1], argv[2], &o, &r);
    printf("convert rc=%d %dx%d frames=%ld duration=%.3f error='%s'\n", rc, r.out_width, r.out_height, r.frames,
           r.duration, r.error);
    CHECK(rc == 0 && r.out_width == 960 && r.out_height == 540 && r.frames == 60);
    CHECK(movie_probe(argv[2], &dst, err, sizeof(err)) == 0);
    printf("output %s %dx%d profile %d pix_fmt %d audio %d duration %.3f (source %.3f)\n", dst.codec, dst.width,
           dst.height, dst.profile, dst.pix_fmt, dst.audio_streams, dst.duration, src.duration);
    CHECK(strcmp(dst.codec, "h264") == 0 && dst.width == 960 && dst.height == 540);
    CHECK(movie_plays_in_hardware(&dst));
    CHECK(dst.audio_streams == 1);
    CHECK(dst.duration > src.duration - 0.1 && dst.duration < src.duration + 0.1);
    printf("PASS convert (%d progress calls)\n", calls);

    cancel_flag = 0;
    o.progress = cancel_soon; o.cancel = &cancel_flag;
    rc = movie_convert(argv[1], argv[3], &o, &r);
    CHECK(rc == MOVIE_CONVERT_CANCELLED);
    CHECK(stat(argv[3], &st) != 0);
    printf("PASS cancel\n");

    rc = movie_convert(argv[4], argv[3], &o, &r);
    CHECK(rc < 0 && r.error[0] != 0 && stat(argv[3], &st) != 0);
    printf("PASS missing source (%s)\n", r.error);

    printf(failures ? "FAILURES %d\n" : "ALL OK\n", failures);
    return failures != 0;
}
"""


def have_encoders():
    if not shutil.which("cc") or not shutil.which("pkg-config"):
        return False
    return subprocess.run(["pkg-config", "--exists", "libavformat", "libavcodec", "libswscale", "libavutil"]).returncode == 0


@unittest.skipUnless(have_encoders(), "no host C compiler or FFmpeg development files")
class TestMovieConvert(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        flags = subprocess.run(["pkg-config", "--cflags", "--libs", "libavformat", "libavcodec", "libswscale",
                                "libavutil"], capture_output=True, text=True, check=True).stdout.split()
        clip = os.path.join(cls.tmp, "make_clip")
        build = subprocess.run(["cc", "-std=c11", "-O2", "-D_DEFAULT_SOURCE", "-o", clip,
                                str(ROOT / "tests" / "fixtures" / "video_game" / "make_clip.c")] + flags + ["-lm"],
                               capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError("make_clip build failed:\n" + build.stderr)
        cls.src = os.path.join(cls.tmp, "src.webm")
        gen = subprocess.run([clip, cls.src, "libvpx-vp9", "1280", "720", "2", "30", "1500", "audio"],
                             capture_output=True, text=True)
        if gen.returncode != 0:
            raise unittest.SkipTest("cannot generate a VP9/Opus clip here: " + gen.stderr[-300:])
        src = os.path.join(cls.tmp, "harness.c")
        with open(src, "w") as f:
            f.write(HARNESS)
        exe = os.path.join(cls.tmp, "harness")
        build = subprocess.run(["cc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-D_POSIX_C_SOURCE=200809L",
                                "-I", str(ROOT), src, str(ROOT / "assets" / "movie_convert.c"), "-o", exe] + flags,
                               capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError("harness build failed:\n" + build.stderr)
        cls.run_result = subprocess.run([exe, cls.src, os.path.join(cls.tmp, "out.webm"),
                                         os.path.join(cls.tmp, "cancelled.webm"),
                                         os.path.join(cls.tmp, "missing.webm")],
                                        capture_output=True, text=True, timeout=600)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_cases_pass(self):
        out = self.run_result.stdout
        self.assertEqual(self.run_result.returncode, 0, out + self.run_result.stderr[-2000:])
        for case in ("fit", "convert", "cancel", "missing source"):
            self.assertIn("PASS " + case, out)
        self.assertIn("ALL OK", out)


if __name__ == "__main__":
    unittest.main()
