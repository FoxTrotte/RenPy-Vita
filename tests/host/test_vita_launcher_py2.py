"""runtime/python/vita_launcher.py under Python 2.7, as renpy7.bin runs it
(D-068, R7-3). tests/host/test_vita_launcher.py covers Python 3; this runs
the helpers the Ren'Py 7 path uses under the host CPython 2.7.18, in one
child process, and checks what it reports:

- device paths ("app0:/r7", "ux0:data/x") with str and unicode;
- time_monotonic, main-thread and thread identity, daemon threads;
- the stack watchdog (writes snapshots, stops) and the freeze watch (logs
  the main thread's stack while no frame is shown);
- the socket fallbacks catch Python 2's socket.error;
- the engine hooks are gated to Ren'Py 8.

    RENPY_VITA_BUILD=$PWD/../build-cpython \\
        python3 -m unittest tests.host.test_vita_launcher_py2
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"

CHILD = r'''
# -*- coding: utf-8 -*-
import imp, json, os, socket, sys, threading, time, types
out = {}
ns = {"__name__": "vita_launcher"}
exec(compile(open(sys.argv[1], "rb").read(), "vita_launcher.py", "exec"), ns)

pp = imp.load_source("posixpath_copy", imp.find_module("posixpath")[1])
ns["install_vita_paths"](pp)
out["paths"] = [pp.isabs("app0:/r7"), pp.isabs(u"ux0:data/x"), pp.join("app0:/r7", "renpy"),
                pp.join(u"app0:/r7", u"ux0:data/y"), pp.abspath(u"ux0:data/a/../b"),
                pp.realpath("app0:/r7/renpy.py"), pp.isabs("relative/x")]

t0 = ns["time_monotonic"]()
time.sleep(0.05)
out["monotonic"] = ns["time_monotonic"]() - t0
out["main_ident"] = ns["_main_thread_ident"]() == threading.current_thread().ident
seen = []
t = ns["_daemon_thread"](lambda: seen.append(ns["_thread_ident"]()), "py2-daemon")
t.start(); t.join(2)
out["daemon"] = [t.daemon, len(seen) == 1 and seen[0] != threading.current_thread().ident]

path = sys.argv[2]
stop = ns["start_stack_watchdog"](path, 0.2, title=u"café game")
def busy_here():
    end = time.time() + 0.7
    while time.time() < end:
        pass
busy_here()
stop()
text = open(path).read()
out["watchdog"] = [text.count("==== snapshot"), "busy_here" in text, u"café".encode("utf-8") in text]

logged = []
age = [5.0]
stop = ns["start_freeze_watch"](lambda: age[0], logged.append, threshold=1.0, period=0.1)
def frozen_here():
    end = time.time() + 0.5
    while time.time() < end:
        pass
frozen_here()
stop()
out["freeze"] = [any("frozen_here" in l for l in logged), len(logged)]

def broken_name():
    raise socket.error("no network")
def broken_addr(name):
    raise socket.gaierror("no network")
socket.gethostname, socket.gethostbyname = broken_name, broken_addr
ns["install_socket_fallbacks"]()
out["socket"] = [socket.gethostname(), socket.gethostbyname("localhost")]

# WALKDIR_7 against upstream 7.8.7's walkdir on the same tree (unicode
# names, a hidden file, nested folders), with listdir_types from os.listdir.
import shutil, tempfile
tree = tempfile.mkdtemp()
for rel in (u"a.rpy", u".hidden", u"images/bg caf\u00e9.png", u"images/sub/x.png", u"audio/s.ogg"):
    full = os.path.join(tree, rel)
    if not os.path.isdir(os.path.dirname(full)):
        os.makedirs(os.path.dirname(full))
    open(full.encode("utf-8"), "wb").close()
fake_host = types.ModuleType("_renpyvita")
fake_host.listdir_types = lambda p: [(n, os.path.isdir(os.path.join(p.encode("utf-8") if isinstance(p, unicode) else p, n)))
                                     for n in os.listdir(p.encode("utf-8") if isinstance(p, unicode) else p)]
sys.modules["_renpyvita"] = fake_host
fake_renpy = types.ModuleType("renpy")
fake_renpy.config = types.ModuleType("config"); fake_renpy.config.developer = False
fake_renpy.exports = types.ModuleType("exports")
fake_renpy.exports.fsdecode = lambda s: s.decode("utf-8") if isinstance(s, bytes) else s
ours = {"os": os, "renpy": fake_renpy}
exec(compile(ns["WALKDIR_7"], "walkdir7", "exec"), ours)
upstream_src = open(sys.argv[3]).read()
start = upstream_src.index("def walkdir(dir):")
theirs = {"os": os, "renpy": fake_renpy}
exec(compile(upstream_src[start:upstream_src.index("\n\n\n", start)], "walkdir_upstream", "exec"), theirs)
a = sorted(ours["walkdir"](tree.decode("utf-8")))
b = sorted(theirs["walkdir"](tree.decode("utf-8")))
out["walkdir"] = [a == b, a]
shutil.rmtree(tree)

# The overlay's corner images and the keyboard's input filter (Python 2 has
# bytes == str and no re.Pattern; TEST_REPORT 7cr).
import re, struct, zlib
png = ns["rounded_rect_png"](33, 16, (255, 255, 255, 250))
ihdr = struct.unpack(">IIBBBBB", png[16:29])
idat_len = struct.unpack(">I", png[33:37])[0]
pixels = zlib.decompress(png[41:41 + idat_len])
out["png"] = [png[:8] == b"\x89PNG\r\n\x1a\n", list(ihdr[:4]), len(pixels), [ord(c) for c in pixels[1 + 16 * 4:1 + 17 * 4]]]
inp = types.SimpleNamespace() if hasattr(types, "SimpleNamespace") else type("Inp", (), {})()
inp.allow = re.compile(u"[a-z]"); inp.exclude = None; inp.length = 5; inp.multiline = False
out["filter"] = ns["_input_filter"](inp, u"ab1c\nDefg")

# The Ren'Py 7 half-size image hook compiles under Python 2 (TEST_REPORT 7cv).
compile(ns["IMAGE_HALF_7"], "image_half_7", "exec")
out["image_half_7"] = "def _renpyvita_cache_get(" in ns["IMAGE_HALF_7"] and "Cache._make_render = " not in ns["IMAGE_HALF_7"]
r7 = types.ModuleType("renpy"); r7.version_tuple = (7, 8, 7, 25031702)
r8 = types.ModuleType("renpy"); r8.version_tuple = (8, 5, 3, 26051504)
out["hooks"] = [ns["engine_hooks_supported"](r7), ns["engine_hooks_supported"](r8)]
# Low-memory saves (TEST_REPORT 7dm): the wrapper runs under Python 2 and
# pickles by reference, as Ren'Py 7's reload backup needs.
import pickle
ls = types.ModuleType("renpy.loadsave"); sys.modules["renpy.loadsave"] = ls
fails = [1]
def upstream_save(slotname, extra_info="", mutate_flag=False):
    if fails[0]:
        fails[0] -= 1
        raise MemoryError()
    return "saved"
ls.save = upstream_save
class E(object):
    hard_checkpoint = True
class L(object):
    pass
lg = L(); lg.log = [E() for _ in range(100)]; lg.rollback_block = 0; lg.rollback_limit = 100
notes = []
ex = types.ModuleType("renpy.exports"); ex.save = upstream_save; ex.notify = notes.append
game = types.ModuleType("renpy.game"); game.log = lg
rp = types.ModuleType("renpy"); rp.loadsave = ls; rp.exports = ex; rp.game = game; sys.modules["renpy"] = rp
ns["live"] = lambda msg: None
ns["install_low_memory_save"](rp)
out["low_memory_save"] = [ex.save("1-1", u"name"), len(lg.log), ex.save is ls.save,
                          pickle.loads(pickle.dumps(ls.save, 2)) is ls.save]

# Converted movies on Ren'Py 7 (TEST_REPORT 7dr): the cache names match
# Python 3's, movies.txt is read, the file callback opens the copy without
# renpy.loader.open_file (7.8.7 has none), and the Movie.render wrapper
# compiles and pickles by reference.
import io
cache = tempfile.mkdtemp()
os.makedirs(os.path.join(cache, "movies"))
name = ns["movie_cache_name"](u"videos/Caf\u00e9 Intro.webm")
open(os.path.join(cache, "movies", name), "wb").write(b"converted")
cols = [u"sz", u"mt", u"0" * 16]
with io.open(os.path.join(cache, "movies.txt"), "w", encoding="utf-8") as f:
    f.write(u"# RenPy-Vita movie cache 1\n# path...\n")
    f.write(u"\t".join([u"videos/Caf\u00e9 Intro.webm"] + cols + [u"conv", u"vp9", u"1920x1080", u"3.0", u"s",
                                                                  u"960x540", u"vita"]) + u"\n")
os.environ["RENPY_VITA_MOVIE_CACHE"] = cache
rp = types.ModuleType("renpy"); sys.modules["renpy"] = rp
rp.config = types.ModuleType("config"); rp.config.file_open_callback = None; rp.config.pad_bindings = {}
rp.loader = types.ModuleType("loader")  # no open_file, as 7.8.7
ns["overlay_register_module"]()
installed = ns["movie_cache_install"]()
opened = rp.config.file_open_callback("videos/caf\xc3\xa9 intro.webm")  # a byte string, as Python 2 may pass
video = types.ModuleType("renpy.display.video"); sys.modules["renpy.display.video"] = video
exec("class Movie(object):\n    def render(self, width, height, st, at):\n        return None\ntexture = {}\n",
     video.__dict__)
rp.display = types.ModuleType("renpy.display"); rp.display.video = video; sys.modules["renpy.display"] = rp.display
scaled = ns["install_movie_scale"](rp, cache)
out["movies7"] = [name, installed, opened.read() if opened else None, scaled,
                  video._renpyvita_movie_scale.values(),
                  pickle.loads(pickle.dumps(video._renpyvita_movie_render, 2)) is video._renpyvita_movie_render]
opened.close()
shutil.rmtree(cache)
sys.stdout.write("JSON " + json.dumps(out) + "\n")
'''


class TestVitaLauncherPython2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = os.environ.get("RENPY_VITA_BUILD")
        if not build:
            raise unittest.SkipTest("RENPY_VITA_BUILD is not set; it must name the directory holding r7/")
        py2 = Path(build) / "r7" / "host-python2" / "bin" / "python2.7"
        if not py2.is_file():
            raise unittest.SkipTest("no host Python 2 (tests/device/cpython2/build_cpython2.sh)")
        with tempfile.TemporaryDirectory() as tmp:
            loader = Path(build) / "r7" / "renpy-src" / "renpy" / "loader.py"
            if not loader.is_file():
                raise unittest.SkipTest("no pinned Ren'Py 7 tree (r7/renpy-src)")
            r = subprocess.run([str(py2), "-c", CHILD, str(LAUNCHER), os.path.join(tmp, "stacks.txt"), str(loader)],
                               capture_output=True, text=True, timeout=60, cwd=tmp)
        lines = [l for l in r.stdout.splitlines() if l.startswith("JSON ")]
        if r.returncode != 0 or not lines:
            raise AssertionError("Python 2 child failed:\n" + r.stdout[-2000:] + r.stderr[-3000:])
        cls.out = json.loads(lines[-1][5:])

    def test_device_paths(self):
        self.assertEqual(self.out["paths"], [True, True, "app0:/r7/renpy", "ux0:data/y", "ux0:data/b",
                                             "app0:/r7/renpy.py", False])

    def test_clock_and_threads(self):
        self.assertGreaterEqual(self.out["monotonic"], 0.04)
        self.assertTrue(self.out["main_ident"])
        self.assertEqual(self.out["daemon"], [True, True])

    def test_stack_watchdog(self):
        snapshots, names_busy, title_ok = self.out["watchdog"]
        self.assertGreaterEqual(snapshots, 2)
        self.assertTrue(names_busy)
        self.assertTrue(title_ok)

    def test_freeze_watch_logs_the_main_thread(self):
        found, n = self.out["freeze"]
        self.assertTrue(found)
        self.assertGreaterEqual(n, 1)

    def test_socket_fallbacks_catch_socket_error(self):
        self.assertEqual(self.out["socket"], ["localhost", "127.0.0.1"])

    def test_converted_movies_on_renpy7(self):
        name, installed, data, scaled, scales, pickles = self.out["movies7"]
        ns = {}
        exec(compile(LAUNCHER.read_text(), "vita_launcher.py", "exec"), ns)
        self.assertEqual(name, ns["movie_cache_name"]("videos/Caf\u00e9 Intro.webm"))  # same name as Python 3
        self.assertEqual((installed, data, scaled, scales, pickles), (1, "converted", 1, [0.5], True))

    def test_walkdir_7_lists_what_upstream_lists(self):
        same, names = self.out["walkdir"]
        self.assertTrue(same, names)
        self.assertEqual(names, ["a.rpy", "audio/s.ogg", "images/bg caf\u00e9.png", "images/sub/x.png"])

    def test_overlay_png_and_input_filter(self):
        is_png, ihdr, n, middle = self.out["png"]
        self.assertTrue(is_png)
        self.assertEqual(ihdr, [33, 33, 8, 6])  # 33x33 RGBA
        self.assertEqual(n, 33 * (1 + 33 * 4))
        self.assertEqual(middle, [255, 255, 255, 250])  # first row, mid column: inside the card
        self.assertEqual(self.out["filter"], "abcef")  # allow a-z, no newline, length 5

    def test_image_half_7_compiles_under_python_2(self):
        self.assertTrue(self.out["image_half_7"])

    def test_engine_hooks_on_renpy_8_only(self):
        self.assertEqual(self.out["hooks"], [False, True])

    def test_low_memory_save_under_python_2(self):
        # retried after trimming to SAVE_RETRY_ROLLBACK; renpy.save is the
        # wrapper; it pickles by reference (Ren'Py's reload backup)
        self.assertEqual(self.out["low_memory_save"], ["saved", 32, True, True])


if __name__ == "__main__":
    unittest.main()
