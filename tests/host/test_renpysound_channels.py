"""Host test for native patch 0006 (runtime/renpy/native_patches): the audio
mixer must not walk a channel array that another thread is reallocating.

Device crash, TEST_REPORT 7ch: SDL's audio thread died in media_read_audio()
on a channel whose `playing` pointer held a float. Upstream's check_channel()
grows `channels` with realloc() without the audio lock, while the mixer
callback walks the array and keeps a pointer into it; Ren'Py adds channels
during play ("audio 0", "audio 1", ... for overlapping sounds, and one per
movie).

The test builds the pinned upstream renpysound_core.c twice, as it is and with
patch 0006, against stand-ins for ffmedia (every stream is endless silence),
runs SDL's disk audio driver so a real mixer thread calls the callback without
pause, and adds 1000 channels while all of them play. AddressSanitizer turns
the race into a report: upstream must show a heap-use-after-free from
check_channel's realloc (proving the harness reaches the bug), the patched
build must finish cleanly every time.

The same test runs on Ren'Py 7.8.7's renpysound_core.c with its re-based
patch (runtime/renpy/native_patches_7, D-068 R7-2), built against the host
Python 2.7.18: the same unlocked realloc is in that tree.

Needs the pinned Ren'Py trees, which are not repository content:

    RENPY_VITA_BUILD=$PWD/../build-cpython \\
        python3 -m unittest tests.host.test_renpysound_channels
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / "runtime" / "renpy" / "native_patches" / "0006-renpysound-channel-growth-lock.patch"
PATCH7 = ROOT / "runtime" / "renpy" / "native_patches_7" / "0006-renpysound-channel-growth-lock.patch"

SURFACE_API = r"""
/* Stand-in for Cython's generated header: the test never samples surfaces. */
static int import_renpy__pygame__surface(void) { return 0; }
#define PySurface_AsSurface(o) ((SDL_Surface *)NULL)
#define PySurface_New(s) ((PyObject *)NULL)
"""

# Ren'Py 7.8.7's renpysound_core.c includes pygame_sdl2's header instead.
PYGAME_SDL2_H = r"""
/* Stand-in for pygame_sdl2.h: the test never samples surfaces. */
static int import_pygame_sdl2(void) { return 0; }
#define PySurface_AsSurface(o) ((SDL_Surface *)NULL)
#define PySurface_New(s) ((PyObject *)NULL)
"""

HARNESS = r"""
#include <SDL2/SDL.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "renpysound_core.h"

extern int RPS_error;

/* ffmedia stand-ins: every stream is endless silence. */
typedef struct MediaState { SDL_RWops *rw; } MediaState;
static SDL_atomic_t reads;

void media_init(int rate, int status, int equal_mono) { (void)rate; (void)status; (void)equal_mono; }
void media_advance_time(void) {}
void media_sample_surfaces(SDL_Surface *rgb, SDL_Surface *rgba) { (void)rgb; (void)rgba; }
MediaState *media_open(SDL_RWops *rw, const char *ext) {
    MediaState *ms = calloc(1, sizeof *ms);
    (void)ext;
    ms->rw = rw;
    return ms;
}
void media_want_video(MediaState *ms, int v) { (void)ms; (void)v; }
void media_start_end(MediaState *ms, double s, double e) { (void)ms; (void)s; (void)e; }
void media_start(MediaState *ms) { (void)ms; }
void media_pause(MediaState *ms, int p) { (void)ms; (void)p; }
void media_close(MediaState *ms) { SDL_RWclose(ms->rw); free(ms); }
int media_read_audio(MediaState *ms, Uint8 *stream, int len) {
    (void)ms;
    SDL_AtomicAdd(&reads, 1);
    for (volatile int i = 0; i < 2000; i++) {} /* a decoder taking a moment */
    memset(stream, 0, len);
    return len;
}
int media_video_ready(MediaState *ms) { (void)ms; return 0; }
SDL_Surface *media_read_video(MediaState *ms) { (void)ms; return NULL; }
double media_duration(MediaState *ms) { (void)ms; return 0.0; }
int media_is_ready(MediaState *ms) { (void)ms; return 1; }

/* argv: channel count, the disk driver's output file. */
int main(int argc, char **argv) {
    static const char data[16];
    int n = atoi(argv[1]);

    (void)argc;
    setenv("SDL_AUDIODRIVER", "disk", 1);
    setenv("SDL_DISKAUDIOFILE", argv[2], 1);
    setenv("SDL_DISKAUDIODELAY", "0", 1);
    RPS_init(48000, 2, 256, 0, 0, 0);
    if (RPS_error) {
        fprintf(stderr, "RPS_init: %s\n", RPS_get_error());
        return 2;
    }
    /* Ren'Py adding channels while sounds play: each new number grows the
     * array the mixer is walking. */
    for (int ch = 0; ch < n; ch++) {
        RPS_play(ch, SDL_RWFromConstMem(data, sizeof data), "ogg", "stub", 0, 0, 0, 0.0, 0.0, 1.0f, NULL);
        if (RPS_error) {
            fprintf(stderr, "RPS_play %d: %s\n", ch, RPS_get_error());
            return 3;
        }
    }
    SDL_Delay(20);
    RPS_quit();
    printf("channels %d mixer reads %d\n", n, SDL_AtomicGet(&reads));
    return 0;
}
"""

CHANNELS = "1000"


def _tool_flags(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.split()


class ChannelGrowthBase(object):
    """Builds `upstream` and `patched` harnesses from one Ren'Py tree."""

    @classmethod
    def tree(cls, build):
        """(source dir, patch, patch -p1 prefix of the source file,
        {stub header: text}, python includes, python link flags)"""
        raise NotImplementedError

    @classmethod
    def setUpClass(cls):
        build = os.environ.get("RENPY_VITA_BUILD")
        if not build:
            raise unittest.SkipTest("RENPY_VITA_BUILD is not set; it must name the directory holding the Ren'Py trees")
        for tool in ("cc", "patch", "sdl2-config"):
            if not shutil.which(tool):
                raise unittest.SkipTest("needs %s (libsdl2-dev)" % tool)
        cls.upstream_src, cls.patch, prefix, stubs, py_inc, py_libs = cls.tree(Path(build))
        if not (cls.upstream_src / "renpysound_core.c").is_file():
            raise unittest.SkipTest("no pinned renpysound_core.c in %s" % cls.upstream_src)

        cls.tmp = tempfile.mkdtemp()
        tmp = Path(cls.tmp)
        for header, text in stubs.items():
            (tmp / "inc" / header).parent.mkdir(parents=True, exist_ok=True)
            (tmp / "inc" / header).write_text(text)
        (tmp / "harness.c").write_text(HARNESS)
        (tmp / "upstream").mkdir()
        shutil.copy(cls.upstream_src / "renpysound_core.c", tmp / "upstream")
        (tmp / "patched" / prefix).mkdir(parents=True)
        shutil.copy(cls.upstream_src / "renpysound_core.c", tmp / "patched" / prefix)
        with open(cls.patch, "rb") as f:
            subprocess.run(["patch", "-s", "-p1", "-d", str(tmp / "patched")], stdin=f, check=True)

        flags = ["-std=gnu11", "-g", "-O1", "-fsanitize=address", "-fno-omit-frame-pointer", "-pthread"]
        flags += _tool_flags("sdl2-config", "--cflags") + py_inc
        flags += ["-I", str(tmp / "inc"), "-I", str(cls.upstream_src)]
        libs = _tool_flags("sdl2-config", "--libs") + py_libs
        cls.exe = {}
        for name, src in (("upstream", tmp / "upstream"), ("patched", tmp / "patched" / prefix)):
            exe = tmp / (name + ".exe")
            r = subprocess.run(["cc"] + flags + ["-o", str(exe), str(tmp / "harness.c"),
                                str(src / "renpysound_core.c")] + libs, capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError("building the %s harness failed:\n%s" % (name, r.stderr[-3000:]))
            cls.exe[name] = exe

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_harness(self, name):
        out = Path(self.tmp) / (name + ".raw")
        env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
        return subprocess.run([str(self.exe[name]), CHANNELS, str(out)], capture_output=True, text=True,
                              timeout=120, env=env)

    def test_patch_states_its_reason(self):
        text = self.patch.read_text()
        self.assertIn("+        LOCK_AUDIO();", text)
        self.assertEqual(text.count("+            UNLOCK_AUDIO();") + text.count("+        UNLOCK_AUDIO();"), 2)

    def test_upstream_mixer_reads_freed_channels(self):
        """The harness reaches the device bug: upstream's mixer reads the array
        check_channel's realloc freed (5 of 5 runs on the development PC)."""
        for _ in range(5):
            r = self.run_harness("upstream")
            if "heap-use-after-free" in r.stderr:
                self.assertIn("check_channel", r.stderr)
                self.assertIn("callback", r.stderr)
                return
        self.fail("upstream never showed the race in 5 runs; the harness no longer exercises it\n" + r.stderr[-2000:])

    def test_patched_mixer_survives_channel_growth(self):
        for _ in range(5):
            r = self.run_harness("patched")
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            self.assertNotIn("AddressSanitizer", r.stderr)
            self.assertRegex(r.stdout, r"channels 1000 mixer reads [1-9][0-9]*")



class TestRenpysoundChannelGrowth(ChannelGrowthBase, unittest.TestCase):
    """Ren'Py 8.5.3 (renpy-src/src), patch 0006, Python 3."""

    @classmethod
    def tree(cls, build):
        if not shutil.which("python3-config"):
            raise unittest.SkipTest("needs python3-config (python3-dev)")
        return (build / "renpy-src" / "src", PATCH, "src", {"renpy.pygame.surface_api.h": SURFACE_API},
                _tool_flags("python3-config", "--includes"), _tool_flags("python3-config", "--embed", "--ldflags"))


class TestRenpysoundChannelGrowth7(ChannelGrowthBase, unittest.TestCase):
    """Ren'Py 7.8.7 (r7/renpy-src/module), native_patches_7 0006, the host
    Python 2.7.18 (tests/device/cpython2/build_cpython2.sh)."""

    @classmethod
    def tree(cls, build):
        config = build / "r7" / "host-python2" / "bin" / "python2.7-config"
        if not config.is_file():
            raise unittest.SkipTest("no host Python 2 (%s)" % config)
        return (build / "r7" / "renpy-src" / "module", PATCH7, "renpy/module",
                {"pygame_sdl2/pygame_sdl2.h": PYGAME_SDL2_H},
                _tool_flags(str(config), "--includes"), _tool_flags(str(config), "--ldflags"))

if __name__ == "__main__":
    unittest.main()
