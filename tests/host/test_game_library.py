"""Host test of the game picker's library scan (app/game_library.c).

The C file is compiled with the host compiler (ASan/UBSan) and run against
synthetic game folders built here: Ren'Py 8 and 7 layouts, a zip-extracted
extra folder level, non-games, movies, a symlink loop and long UTF-8 titles.
Nothing here needs VitaSDK; the test skips without a C compiler.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include "app/game_library.h"

int main(int argc, char **argv)
{
    GameEntry *games = calloc(GAME_LIBRARY_MAX_GAMES, sizeof(GameEntry));
    int n;

    if (argc > 2 && argv[2][0] == 'd') { /* depth <path> */
        printf("depth=%d\n", game_path_depth(argv[1]));
        free(games);
        return 0;
    }
    if (argc > 2 && argv[2][0] == 'r') { /* games directly in a device root */
        n = 0;
        printf("added=%d\n", game_library_scan_root(argv[1], games, &n, GAME_LIBRARY_MAX_GAMES));
    } else {
        n = game_library_scan(argv[1], games, argc > 2 ? atoi(argv[2]) : GAME_LIBRARY_MAX_GAMES);
    }

    printf("count=%d\n", n);
    for (int i = 0; i < n; i++) {
        GameEntry *e = &games[i];
        printf("[%s]\ntitle=%s\nsource=%d\nbase=%s\nstatus=%s\nreason=%s\nversion=%s\nmajor=%d\nminor=%d\n"
               "python=%d\ndetected=%s\nrpyc=%d\nrpy=%d\nrpa=%d\nimages=%d\naudio=%d\nvideo=%d\nbytes=%llu\n"
               "truncated=%d\nnested=%d\nicon=%s\nbanner=%s\ndeepest=%d\n",
               e->folder, e->title, (int)e->title_source, e->base, game_status_name(e->status), e->reason,
               e->engine_version, e->engine_major, e->engine_minor, e->python_major, e->detected_by, e->rpyc_files,
               e->rpy_files, e->rpa_files, e->image_files, e->audio_files, e->video_files,
               (unsigned long long)e->game_bytes, e->truncated, e->nested, e->icon, e->banner, e->deepest);
    }
    free(games);
    return n < 0;
}
"""


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def rpa(protocol, files=("script.rpyc",)):
    """An RPA-3.0 archive whose index is pickled with `protocol`."""
    import pickle
    import zlib
    key = 0x42424242
    index = zlib.compress(pickle.dumps({n: [(51 ^ key, 1 ^ key, b"")] for n in files}, protocol))
    head = b"RPA-3.0 %016x %08x\n" % (52, key)
    return head + b"\0" * (51 - len(head)) + b"x" + index


def build_library(root):
    # Ren'Py 8.3 Windows build, title from options.rpy.
    g = os.path.join(root, "modern")
    write(g + "/game/script.rpyc", b"RENPY RPC2" + b"\0" * 90)
    write(g + "/game/options.rpy",
          '# define config.name = _("Commented Out")\n'
          'define config.name = _("My \\"Great\\" Game")\n'
          'define config.version = "1.0"\n')
    write(g + "/game/images/bg.png", b"x" * 1000)
    write(g + "/game/images/sprite.webp", b"x" * 24)
    write(g + "/game/audio/theme.ogg", b"x" * 500)
    write(g + "/game/gui/window_icon.png", b"png")
    write(g + "/game/gui/main_menu.png", b"png")
    write(g + "/game/archive.rpa", b"RPA-3.0 " + b"0" * 100)
    write(g + "/renpy/vc_version.py",
          "official = True\nnightly = False\nversion_name = '8.3.4 Name'\nversion = '8.3.4.24120703'\n")
    os.makedirs(g + "/lib/py3-windows-x86_64")
    write(g + "/MyGame.exe")
    write(g + "/MyGame-32.exe")
    write(g + "/MyGame.sh")

    # Ren'Py 7.4 (Python 2): version in renpy/__init__.py, old lib layout.
    g = os.path.join(root, "legacy")
    write(g + "/game/script.rpyc", b"x")
    write(g + "/renpy/__init__.py", "vc_version = 0\nversion_tuple = (7, 4, 11, vc_version)\n")
    os.makedirs(g + "/lib/windows-x86_64")
    write(g + "/Legacy.exe")

    # Ren'Py 7.5.3 / 8.0.3 shared source: both version tuples in
    # renpy/__init__.py; the game's Python decides (TEST_REPORT 7dn).
    dual = ("from renpy.compat import PY2\nvc_version = 0\nif PY2:\n"
            "    version_tuple = (7, 5, 3, vc_version)\nelse:\n    version_tuple = (8, 0, 3, vc_version)\n")
    g = os.path.join(root, "zato")  # ZATO / Twofold: Python 3 build
    write(g + "/game/scripts.rpa", b"RPA-3.0 " + b"0" * 100)
    write(g + "/game/script_version.txt", "(8, 0, 3)")
    write(g + "/renpy/__init__.py", dual)
    os.makedirs(g + "/lib/py3-windows-x86_64")
    os.makedirs(g + "/lib/python3.9")
    g = os.path.join(root, "dual7")  # the same release built for Python 2
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/script_version.txt", "(7, 5, 3)")
    write(g + "/renpy/__init__.py", dual)
    os.makedirs(g + "/lib/py2-windows-x86_64")
    g = os.path.join(root, "dualnolib")  # no lib/: script_version.txt decides
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/script_version.txt", "(8, 0, 3)")
    write(g + "/renpy/__init__.py", dual)

    # Ren'Py 7.6.0 / 8.1.0 shared source writes VersionTuple(...)
    # (South Scrimshaw, TEST_REPORT 7do).
    dual76 = ("from renpy.compat import PY2\nvc_version = 0\nif PY2:\n"
              "    version_tuple = VersionTuple(7, 6, 0, vc_version)\nelse:\n"
              "    version_tuple = VersionTuple(8, 1, 0, vc_version)\n")
    g = os.path.join(root, "scrimshaw")
    write(g + "/game/scripts.rpa", b"RPA-3.0 " + b"0" * 100)
    write(g + "/game/script_version.txt", "(7, 6, 0)")
    write(g + "/renpy/__init__.py", dual76)
    os.makedirs(g + "/lib/py2-windows-x86_64")
    os.makedirs(g + "/lib/python2.7")
    g = os.path.join(root, "dual81")  # the same release built for Python 3
    write(g + "/game/script.rpyc", b"x")
    write(g + "/renpy/__init__.py", dual76)
    os.makedirs(g + "/lib/py3-windows-x86_64")

    # Ren'Py 7.5 with no readable version: lib/py2-* (7.5+ only) decides.
    g = os.path.join(root, "py2only")
    write(g + "/game/script.rpyc", b"x")
    os.makedirs(g + "/lib/py2-windows-x86_64")

    # docs/VERSION_DETECTION.md: one fixture per era and fallback.
    g = os.path.join(root, "legacynover")  # pre-7.5 lib, nothing else: 6 or 7
    write(g + "/game/script.rpyc", b"x")
    os.makedirs(g + "/lib/windows-i686")
    g = os.path.join(root, "legacysv7")  # ... with a 7.x script_version: 7
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/script_version.txt", "(7, 3, 5)")
    os.makedirs(g + "/lib/windows-i686")
    g = os.path.join(root, "old610")  # 6.7 - 6.12.0: version = "Ren'Py 6.10.2d"
    write(g + "/game/script.rpyc", b"x")
    write(g + "/renpy/__init__.py", 'version = "Ren\'Py 6.10.2d"\nscript_version = 5003000\n')
    os.makedirs(g + "/lib/windows-x86")
    g = os.path.join(root, "r6_99")  # 6.12.2 - 7.4: single tuple, its own Python
    write(g + "/game/script.rpyc", b"x")
    write(g + "/renpy/__init__.py",
          "vc_version = 0\nversion_tuple = (6, 99, 14, vc_version)\n"
          "version = \"Ren'Py \" + \".\".join(str(i) for i in version_tuple)\n")
    g = os.path.join(root, "pyconly")  # Summertime Saga 21: bytecode only
    write(g + "/game/scripts.rpa", rpa(5))
    write(g + "/renpy/__init__.pyc", b"\xcb\x0d\x0d\x0a" + b"\0" * 12 + b"\xe3")
    write(g + "/renpy/vc_version.pyc", b"\xcb\x0d\x0d\x0a" + b"\0" * 12 +
          b"\xe3\0\0\0)\x05z\x03fixF\xfa\x0e8.5.3.26051504z\x13We Can Go to the MoonN")
    g = os.path.join(root, "pyonly7")  # renpy/*.pyo, no lib/: Python 2
    write(g + "/game/script.rpyc", b"x")
    write(g + "/renpy/__init__.pyo", b"\x03\xf3\x0d\x0a" + b"\0" * 8)
    write(g + "/game/script_version.txt", "(8, 0, 0)")  # ignored: weaker
    g = os.path.join(root, "zatonolib")  # ZATO with lib/ deleted: the archive decides
    write(g + "/game/scripts.rpa", rpa(5))
    write(g + "/renpy/__init__.py", dual)
    g = os.path.join(root, "dual7nolib")  # 7.5.3 build, lib/ deleted
    write(g + "/game/scripts.rpa", rpa(2))
    write(g + "/renpy/__init__.py", dual)
    g = os.path.join(root, "py2rpa5")  # Python 2 lib, protocol-5 index: Python 3
    write(g + "/game/scripts.rpa", rpa(5))
    os.makedirs(g + "/lib/python2.7")
    g = os.path.join(root, "gameonly7")  # only game/: archive + script_version
    write(g + "/game/scripts.rpa", rpa(2))
    write(g + "/game/script_version.txt", "(7, 4, 2)")
    g = os.path.join(root, "cache27")  # only game/ and its bytecode cache
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/cache/bytecode-27.rpyb", b"x")
    g = os.path.join(root, "cache312")
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/cache/bytecode-312.rpyb", b"x")
    write(g + "/game/script_version.txt", "(7, 3, 5)")  # ignored: weaker
    g = os.path.join(root, "methods")  # Ren'Py 8.3.0 whose script_version is 7.3.5
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/script_version.txt", "(7, 3, 5)")
    write(g + "/renpy/vc_version.py", "branch = 'master'\nversion = '8.3.0.24082114'\n")
    os.makedirs(g + "/lib/py3-windows-x86_64")
    g = os.path.join(root, "r86")  # Ren'Py 8.6 vc_version.py (with dirty =)
    write(g + "/game/script.rpyc", b"x")
    write(g + "/renpy/vc_version.py", "branch = 'fix'\ndirty = True\nofficial = False\nnightly = False\n"
          "version = '8.6.2.26112614'\nversion_name = 'X'\n")
    write(g + "/renpy/__init__.py", 'version_tuple = VersionTuple(*version_dict["semver"])\n')
    g = os.path.join(root, "svrpy")  # 6.16 - 6.99.11 wrote script_version.rpy
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/script_version.rpy", "init -999 python:\n    config.script_version = (6, 18, 3)\n")

    # Extracted zip with an extra level; title from the launcher.
    g = os.path.join(root, "Nested")
    write(g + "/Nested-1.0-pc/game/script.rpyc", b"x")
    write(g + "/Nested-1.0-pc/Nested Adventure.exe")
    write(g + "/Nested-1.0-pc/renpy/vc_version.py", "version = \"8.5.3.26051504\"\n")

    # Not games.
    write(os.path.join(root, "notes/readme.txt"), "hello")
    write(os.path.join(root, "empty/game/readme.txt"), "no scripts")
    write(os.path.join(root, "stray-file.rpyc"), b"x")
    write(os.path.join(root, ".hidden/game/script.rpyc"), b"x")

    # Newer engine, source-only scripts, a movie, config.name in init python.
    g = os.path.join(root, "future")
    write(g + "/game/script.rpy", "label start:\n    return\n")
    write(g + "/game/options.rpy", "init python:\n    config.name = 'Future Game'\n")
    write(g + "/renpy/vc_version.py", "version = '8.6.1.26120101'\n")

    g = os.path.join(root, "movies")
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/movies/intro.webm", b"x")
    write(g + "/game/movies/outro.WEBM", b"x")
    write(g + "/renpy/vc_version.py", "version = '8.2.0.24012702'\n")

    g = os.path.join(root, "sourceonly")
    write(g + "/game/script.rpy", "label start:\n    return\n")
    write(g + "/renpy/vc_version.py", "version = '8.4.0.25010101'\n")

    # Long multibyte title (truncated without splitting a UTF-8 sequence).
    g = os.path.join(root, "longtitle")
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/options.rpy", 'define config.name = "' + "é" * 100 + '"\n')
    write(g + "/renpy/vc_version.py", "version = '8.1.3.23091805'\n")

    # Folders nested deeper than the Vita reads (TEST_REPORT 7cb): with this
    # library's place in /tmp, game/a/b/c/d/e/f/ puts files 12 components
    # below the root.
    g = os.path.join(root, "deep")
    write(g + "/game/script.rpyc", b"x")
    write(g + "/game/a/b/c/d/e/f/deep.rpyc", b"x")
    write(g + "/renpy/vc_version.py", "version = '8.3.7.1'\n")

    # Symlink loop inside game/ is not followed.
    g = os.path.join(root, "looped")
    write(g + "/game/script.rpyc", b"x")
    write(g + "/renpy/vc_version.py", "version = '8.5.0.1'\n")
    try:
        os.symlink("..", g + "/game/loop")
    except OSError:
        pass


def parse(out):
    games = {}
    order = []
    cur = None
    for line in out.splitlines():
        if line.startswith("count="):
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = {}
            games[line[1:-1]] = cur
            order.append(line[1:-1])
        elif cur is not None and "=" in line:
            k, v = line.split("=", 1)
            cur[k] = v
    return games, order


@unittest.skipUnless(shutil.which("cc"), "no host C compiler")
class TestGameLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="gamelib-")
        cls.lib = os.path.join(cls.tmp, "games")
        build_library(cls.lib)
        src = os.path.join(cls.tmp, "driver.c")
        cls.exe = os.path.join(cls.tmp, "driver")
        with open(src, "w") as f:
            f.write(DRIVER)
        build = subprocess.run(
            ["cc", "-std=gnu99", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
             "-fno-omit-frame-pointer", "-I", ROOT, src, os.path.join(ROOT, "app", "game_library.c"),
             "-o", cls.exe, "-lz"],
            capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError("driver build failed:\n" + build.stderr)
        run = subprocess.run([cls.exe, cls.lib], capture_output=True, text=True, timeout=60)
        if run.returncode != 0:
            raise AssertionError("driver failed:\n" + run.stdout + run.stderr)
        cls.games, cls.order = parse(run.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_driver(self, *args):
        run = subprocess.run([self.exe] + list(args), capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def test_path_depth(self):
        for path, depth in (("ux0:", 0), ("ux0:data", 1), ("ux0:/data/RenPy-Vita/", 2),
                            ("ux0:data/RenPy-Vita/games/W/game/00src/phone/phone/apps/calendar/x.rpy", 11),
                            ("/tmp/a/b", 3)):
            self.assertEqual(self.run_driver(path, "d").strip(), "depth=%d" % depth, path)

    def test_deep_game_is_flagged(self):
        deep, modern = self.games["deep"], self.games["modern"]
        base_depth = len([c for c in self.lib.split("/") if c]) + 1  # .../games/<game>
        self.assertEqual(int(deep["deepest"]), base_depth + 8)       # game/a/b/c/d/e/f/deep.rpyc
        self.assertGreater(int(deep["deepest"]), 10)
        self.assertEqual(deep["status"], "playable")
        self.assertIn("nested too deep for the Vita", deep["reason"])
        self.assertLessEqual(int(modern["deepest"]), 10)

    def test_games_directly_in_a_device_root(self):
        root = os.path.join(self.tmp, "device")
        write(root + "/app/PCSE00001/eboot.bin", b"x")          # not a game: not walked
        write(root + "/MyGame/game/script.rpyc", b"x")
        write(root + "/MyGame/renpy/vc_version.py", "version = '8.4.0.1'\n")
        write(root + "/Empty/game/readme.txt", "no scripts")   # game/ but no scripts: left out
        out = self.run_driver(root, "r")
        games, order = parse(out)
        self.assertIn("added=1", out)
        self.assertEqual(order, ["MyGame"])
        self.assertEqual(games["MyGame"]["base"], root + "/MyGame")

    def test_modern_windows_build(self):
        g = self.games["modern"]
        self.assertEqual(g["status"], "playable")
        self.assertEqual(g["reason"], "")
        self.assertEqual(g["title"], 'My "Great" Game')
        self.assertEqual(g["source"], "2")
        self.assertEqual((g["version"], g["major"], g["minor"], g["python"]), ("8.3.4.24120703", "8", "3", "3"))
        self.assertEqual((g["rpyc"], g["rpy"], g["rpa"]), ("1", "1", "1"))
        self.assertEqual((g["images"], g["audio"], g["video"]), ("4", "1", "0"))
        self.assertEqual(int(g["bytes"]), 100 + 1000 + 24 + 500 + 3 + 3 + 108
                         + len('# define config.name = _("Commented Out")\n'
                               'define config.name = _("My \\"Great\\" Game")\n'
                               'define config.version = "1.0"\n'))
        self.assertTrue(g["icon"].endswith("/modern/game/gui/window_icon.png"))
        self.assertTrue(g["banner"].endswith("/modern/game/gui/main_menu.png"))
        self.assertEqual(g["nested"], "0")

    def test_ren_py_7_runs_on_the_ren_py_7_engine(self):
        # D-068, R7-5: playable, on renpy7.bin's Ren'Py 7.8.7.
        g = self.games["legacy"]
        self.assertEqual(g["status"], "playable")
        self.assertEqual((g["version"], g["python"]), ("7.4.11", "2"))
        self.assertIn("made with Ren'Py 7.4.11: runs on this app's Ren'Py 7.8.7", g["reason"])
        self.assertEqual((g["title"], g["source"]), ("Legacy", "1"))

        # Python 2, no readable version, lib/py2-*: only Ren'Py 7.5+ has it.
        g = self.games["py2only"]
        self.assertEqual((g["status"], g["version"], g["major"], g["python"]), ("playable", "", "7", "2"))
        self.assertIn("exact version not found", g["reason"])
        self.assertEqual(g["detected"], "version: lib/py2-*; python: lib/")

    def test_every_version_era_and_fallback(self):
        # docs/VERSION_DETECTION.md.
        def check(name, status, version, python, detected):
            g = self.games[name]
            self.assertEqual((g["status"], g["version"], g["python"], g["detected"]),
                             (status, version, python, detected), name)
            return g

        # Python 2 and nothing else: may be Ren'Py 6, stays unsupported.
        g = check("legacynover", "unsupported", "", "2", "version: none; python: lib/")
        self.assertIn("7 or older", g["reason"])
        check("legacysv7", "playable", "", "2", "version: script_version; python: lib/")
        g = check("old610", "unsupported", "6.10.2", "2", "version: __init__.py; python: lib/")
        self.assertIn("Ren'Py 6.10.2 (Python 2)", g["reason"])
        check("r6_99", "unsupported", "6.99.14", "2", "version: __init__.py; python: __init__.py")
        check("pyconly", "playable", "8.5.3.26051504", "3", "version: vc_version bytecode; python: renpy/ bytecode")
        check("pyonly7", "unsupported", "", "2", "version: none; python: renpy/ bytecode")
        check("zatonolib", "playable", "8.0.3", "3", "version: __init__.py; python: rpa pickle 5")
        check("dual7nolib", "playable", "7.5.3", "2", "version: __init__.py; python: rpa pickle 2")
        check("py2rpa5", "playable", "", "3", "version: none; python: rpa pickle 5")
        check("gameonly7", "playable", "", "2", "version: script_version; python: rpa pickle 2")
        check("cache27", "unsupported", "", "2", "version: none; python: game/cache")
        check("cache312", "playable", "", "3", "version: none; python: game/cache")
        check("methods", "playable", "8.3.0.24082114", "3", "version: vc_version.py; python: lib/")
        g = check("r86", "playable", "8.6.2.26112614", "3", "version: vc_version.py; python: vc_version.py")
        self.assertIn("newer than this app's 8.5.3", g["reason"])
        check("svrpy", "unsupported", "", "2", "version: none; python: script_version")

    def test_shared_7_5_and_8_0_source_follows_the_games_python(self):
        # TEST_REPORT 7dn: ZATO (8.0.3, Python 3) was read as 7.5.3 and sent
        # to renpy7.bin, which cannot read its archives.
        g = self.games["zato"]
        self.assertEqual((g["status"], g["version"], g["python"]), ("playable", "8.0.3", "3"))
        self.assertNotIn("7.8.7", g["reason"])
        g = self.games["dual7"]
        self.assertEqual((g["status"], g["version"], g["python"]), ("playable", "7.5.3", "2"))
        self.assertIn("runs on this app's Ren'Py 7.8.7", g["reason"])
        g = self.games["dualnolib"]
        self.assertEqual((g["version"], g["python"]), ("8.0.3", "3"))

    def test_version_tuple_written_as_versiontuple(self):
        # TEST_REPORT 7do: South Scrimshaw (7.6.0) read as "7 or older,
        # not supported" because VersionTuple(...) was not parsed.
        g = self.games["scrimshaw"]
        self.assertEqual((g["status"], g["version"], g["python"]), ("playable", "7.6.0", "2"))
        self.assertIn("runs on this app's Ren'Py 7.8.7", g["reason"])
        g = self.games["dual81"]
        self.assertEqual((g["status"], g["version"], g["python"]), ("playable", "8.1.0", "3"))

    def test_extra_folder_level_from_a_zip(self):
        g = self.games["Nested"]
        self.assertEqual(g["status"], "playable")
        self.assertEqual(g["nested"], "1")
        self.assertTrue(g["base"].endswith("/Nested/Nested-1.0-pc"))
        self.assertEqual(g["title"], "Nested Adventure")
        self.assertEqual(g["version"], "8.5.3.26051504")

    def test_not_games(self):
        self.assertEqual(self.games["notes"]["status"], "not a game")
        self.assertIn("no game/ folder", self.games["notes"]["reason"])
        self.assertEqual(self.games["empty"]["status"], "not a game")
        self.assertIn("no scripts", self.games["empty"]["reason"])
        self.assertNotIn(".hidden", self.games)
        self.assertNotIn("stray-file.rpyc", self.games)

    def test_warnings_on_playable_games(self):
        g = self.games["future"]
        self.assertEqual(g["status"], "playable")
        self.assertEqual(g["title"], "Future Game")
        self.assertIn("newer than this app's 8.5.3", g["reason"])
        g = self.games["movies"]
        self.assertEqual(g["video"], "2")
        self.assertEqual(g["reason"], "")  # movies play since D-058/D-059: no warning
        self.assertIn("compiles them", self.games["sourceonly"]["reason"])

    def test_long_utf8_title_is_cut_on_a_character_boundary(self):
        title = self.games["longtitle"]["title"]
        self.assertLessEqual(len(title.encode("utf-8")), 127)
        self.assertEqual(set(title), {"é"})

    def test_symlink_loop_not_followed(self):
        g = self.games["looped"]
        self.assertEqual((g["status"], g["rpyc"], g["truncated"]), ("playable", "1", "0"))

    def test_order_playable_first_then_title(self):
        statuses = [self.games[f]["status"] for f in self.order]
        rank = {"playable": 0, "unsupported": 1, "not a game": 2}
        self.assertEqual(statuses, sorted(statuses, key=rank.get))
        playable = [self.games[f]["title"].lower() for f in self.order if self.games[f]["status"] == "playable"]
        self.assertEqual(playable, sorted(playable))

    def test_max_and_missing_root(self):
        run = subprocess.run([self.exe, self.lib, "2"], capture_output=True, text=True)
        self.assertIn("count=2", run.stdout)
        run = subprocess.run([self.exe, os.path.join(self.tmp, "nope")], capture_output=True, text=True)
        self.assertIn("count=-1", run.stdout)


if __name__ == "__main__":
    unittest.main()
