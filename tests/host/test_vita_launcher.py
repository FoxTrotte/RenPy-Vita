"""Tests for runtime/python/vita_launcher.py's device-path support.

The launcher runs on the Vita, where every path is "<device>:<path>". These
tests patch a private copy of posixpath, so the host's os.path is untouched.
"""

import importlib.util
import os
import unittest
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parents[2] / "runtime" / "python" / "vita_launcher.py"


def load_launcher():
    ns = {"__name__": "vita_launcher_under_test"}
    exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
    return ns


def private_posixpath(cwd="app0:"):
    spec = importlib.util.find_spec("posixpath")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # Pretend the process cwd is the Vita's.
    real_os = mod.os

    class FakeOs:
        def __getattr__(self, name):
            return getattr(real_os, name)

        @staticmethod
        def getcwd():
            return cwd

    mod.os = FakeOs()
    return mod


class TestVitaPaths(unittest.TestCase):
    def setUp(self):
        self.launcher = load_launcher()
        self.pp = private_posixpath()

    def test_stock_behaviour_is_the_bug(self):
        self.assertFalse(self.pp.isabs("ux0:data/x"))
        self.assertEqual(self.pp.abspath("ux0:data/x"), "app0:/ux0:data/x")

    def test_device_paths_become_absolute(self):
        self.launcher["install_vita_paths"](self.pp)
        pp = self.pp
        self.assertTrue(pp.isabs("ux0:data/x"))
        self.assertTrue(pp.isabs("app0:"))
        self.assertEqual(pp.abspath("ux0:data/./a/../x"), "ux0:data/x")
        self.assertEqual(pp.abspath("renpy/common"), "app0:/renpy/common")
        self.assertEqual(pp.join("app0:", "ux0:data", "g"), "ux0:data/g")
        self.assertEqual(pp.join("ux0:data", "games", "x"), "ux0:data/games/x")
        self.assertEqual(pp.realpath("ux0:data/g/../h"), "ux0:data/h")
        self.assertEqual(pp.relpath("ux0:data/g/game", "ux0:data/g"), "game")

    def test_posix_paths_unchanged(self):
        self.launcher["install_vita_paths"](self.pp)
        pp = self.pp
        self.assertTrue(pp.isabs("/tmp"))
        self.assertEqual(pp.join("/a", "b", "/c"), "/c")
        self.assertEqual(pp.join("a", "b"), "a/b")

    def test_idempotent(self):
        self.launcher["install_vita_paths"](self.pp)
        first = self.pp.abspath
        self.launcher["install_vita_paths"](self.pp)
        self.assertIs(self.pp.abspath, first)

    def test_host_is_not_detected_as_vita(self):
        self.assertFalse(self.launcher["is_vita_paths"]())


class TestFreezeWatch(unittest.TestCase):
    """D-067: while no frame is shown, the main thread's Python stack goes to
    the log (boot_stacks.txt had dropped the snapshots of run 29's freezes)."""

    def watch(self, frame_age, main_work):
        logs = []
        stop = load_launcher()["start_freeze_watch"](frame_age, logs.append, threshold=2.0, period=0.05)
        try:
            main_work()
        finally:
            stop()
        return logs

    def test_logs_where_the_main_thread_is(self):
        import time

        def frozen_scene_change_work():
            time.sleep(0.4)

        logs = self.watch(lambda: 5.0, frozen_scene_change_work)
        self.assertTrue(logs, "nothing logged during a freeze")
        self.assertTrue(logs[0].startswith("freeze: no frame for 5.0 s; main thread: "), logs[0])
        self.assertIn("frozen_scene_change_work", logs[0])
        self.assertEqual(len(logs), len(set(logs)), "the same stack was logged twice")

    def test_quiet_before_the_first_frame_and_while_drawing(self):
        import time

        self.assertEqual(self.watch(lambda: -1.0, lambda: time.sleep(0.3)), [])
        self.assertEqual(self.watch(lambda: 0.5, lambda: time.sleep(0.3)), [])

    def test_waiting_for_input_is_not_a_freeze(self):
        import time

        def event_wait():
            time.sleep(0.3)

        self.assertEqual(self.watch(lambda: 9.0, event_wait), [])


class TestStackWatchdog(unittest.TestCase):
    """start_stack_watchdog replaces faulthandler.dump_traceback_later, which
    crashed the Vita (TEST_REPORT 7aj)."""

    def test_snapshots_name_the_busy_function_and_stop_cleanly(self):
        import tempfile
        import threading
        import time

        ns = load_launcher()
        release = threading.Event()

        def busy_function_under_watch():
            release.wait(5)

        worker = threading.Thread(target=busy_function_under_watch, name="busy-worker")
        worker.start()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "stacks.txt")
            stop = ns["start_stack_watchdog"](path, 0.05, "test")
            time.sleep(0.3)
            stop()
            release.set()
            worker.join()
            text = Path(path).read_text("utf-8")
            size = os.path.getsize(path)
            time.sleep(0.15)
            self.assertEqual(os.path.getsize(path), size, "watchdog kept writing after stop()")

        self.assertIn("boot_stacks: every 0.1 s test", text)
        self.assertIn("==== snapshot 1", text)
        self.assertIn("busy_function_under_watch", text)
        self.assertIn("busy-worker", text)
        self.assertNotIn("renpy-vita-stack-watchdog", text)  # never its own stack

    def test_file_restarts_past_max_bytes(self):
        """A game runs for hours: the file stays bounded and keeps the newest
        snapshots."""
        import tempfile
        import time

        ns = load_launcher()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "stacks.txt")
            stop = ns["start_stack_watchdog"](path, 0.02, "cap", max_bytes=2000)
            time.sleep(0.5)
            stop()
            text = Path(path).read_text("utf-8")

        self.assertTrue(text.startswith("boot_stacks: every 0.0 s cap"), text[:80])
        self.assertIn("dropped: file passed 2000 bytes", text)
        self.assertNotIn("==== snapshot 1 at", text)
        self.assertLess(len(text.encode("utf-8")), 2000 + 20000)


    def test_heartbeat_and_broken_timed_wait_fallback(self):
        """On the Vita, Event.wait(timeout) returned at once (TEST_REPORT
        7al) and the watchdog spun. It must detect that, say so live, pace
        itself with time.sleep, and send a heartbeat every round."""
        import sys
        import tempfile
        import threading
        import time
        import types

        calls = {"beats": 0, "logs": []}
        fake = types.ModuleType("_renpyvita")
        fake.heartbeat = lambda: calls.__setitem__("beats", calls["beats"] + 1)
        fake.log = lambda msg: calls["logs"].append(msg)

        class BrokenEvent:
            """wait(timeout) returns immediately, like the Vita's did."""

            def __init__(self):
                self._flag = threading.Event()

            def wait(self, timeout=None):
                return self._flag.is_set()

            def is_set(self):
                return self._flag.is_set()

            def set(self):
                self._flag.set()

        ns = load_launcher()
        sys.modules["_renpyvita"] = fake
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "stacks.txt")
                stop = ns["start_stack_watchdog"](path, 0.1, "test", stop_event=BrokenEvent())
                time.sleep(0.55)
                stop()
                text = Path(path).read_text("utf-8")
        finally:
            del sys.modules["_renpyvita"]

        snapshots = text.count("==== snapshot")
        self.assertIn("WARNING timed wait returned after", text)
        self.assertTrue(any("timed waits are broken" in m for m in calls["logs"]), calls["logs"])
        self.assertLessEqual(snapshots, 7, "watchdog spun instead of sleeping")
        self.assertGreaterEqual(snapshots, 2)
        self.assertGreaterEqual(calls["beats"], snapshots)


class TestOverlay(unittest.TestCase):
    """The Select overlay's Python half (D-051). Ren'Py itself is replaced by
    a stub module holding config.pad_bindings, as Ren'Py's 00keymap sets it."""

    def setUp(self):
        import sys
        import types

        self.sys = sys
        self.saved = {k: sys.modules.get(k) for k in ("renpy", "_renpyvita_overlay")}
        renpy = types.ModuleType("renpy")
        renpy.config = types.SimpleNamespace(pad_bindings={
            "pad_back_press": ["rollback"],
            "repeat_pad_back_press": ["rollback"],
            "pad_a_press": ["dismiss", "button_select"],
            "pad_b_press": ["game_menu"],
        })
        sys.modules["renpy"] = renpy
        self.ns = load_launcher()

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                self.sys.modules.pop(k, None)
            else:
                self.sys.modules[k] = v

    def test_select_opens_the_overlay_and_other_buttons_keep_their_bindings(self):
        m = self.ns["overlay_map_pad_event"]
        self.assertEqual(m("pad_back_press"), ["renpyvita_overlay"])
        self.assertEqual(list(m("repeat_pad_back_press")), [])  # no auto-repeat of Select
        # Cross is also Enter (input_enter, D-054).
        self.assertEqual(list(m("pad_a_press")), ["dismiss", "button_select", "input_enter"])
        # Triangle keeps its binding unless a text input is on screen.
        self.assertEqual(list(m("pad_y_press")), [])
        self.assertEqual(list(m("pad_b_press")), ["game_menu"])
        self.assertEqual(list(m("pad_unknown_press")), [])

    def test_callbacks_pickle_by_reference(self):
        # Ren'Py's renpy.backup pickles renpy.config, which holds these
        # callbacks; the launcher file is executed from source more than once,
        # so they must be importable as the very same objects (TEST_REPORT 7bq).
        import pickle

        other_copy = load_launcher()  # a second execution, as on the device
        mod = self.ns["overlay_register_module"]()
        for name in ("overlay_map_pad_event", "overlay_install", "overlay_open"):
            f = getattr(mod, name)
            self.assertIs(pickle.loads(pickle.dumps(f)), f)
            self.assertIsNot(f, other_copy[name])


class TestTriangleIcon(unittest.TestCase):
    """The keyboard hint's Triangle button icon (TEST_REPORT 7bx)."""

    def decode(self, data):
        import struct
        import zlib

        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        w, h = struct.unpack(">II", data[16:24])
        i, idat = 8, b""
        while i < len(data):
            n = struct.unpack(">I", data[i:i + 4])[0]
            if data[i + 4:i + 8] == b"IDAT":
                idat += data[i + 8:i + 8 + n]
            i += 12 + n
        raw = zlib.decompress(idat)
        rows = [raw[y * (w * 4 + 1) + 1:(y + 1) * (w * 4 + 1)] for y in range(h)]
        return w, h, lambda x, y: tuple(rows[y][x * 4:x * 4 + 4])

    def test_disc_and_green_triangle(self):
        ns = load_launcher()
        size = 44
        w, h, px = self.decode(ns["triangle_icon_png"](size))
        self.assertEqual((w, h), (size, size))
        self.assertEqual(px(0, 0)[3], 0)                  # corner: outside the disc
        self.assertEqual(px(size // 2, 3), (242, 242, 242, 255))   # disc above the apex
        green = ns["KEYBOARD_GREEN"]
        # The bottom edge of the triangle crosses the vertical centre line.
        column = [px(size // 2, y) for y in range(size)]
        self.assertTrue(any(abs(r - green[0]) < 8 and abs(g - green[1]) < 8 and abs(b - green[2]) < 8 and a == 255
                            for r, g, b, a in column))


class TestMovieCache(unittest.TestCase):
    """Converted movies replace their originals through
    config.file_open_callback (D-059, TEST_REPORT 7bz)."""

    def setUp(self):
        import sys
        import tempfile
        import types

        self.sys = sys
        self.saved = {k: sys.modules.get(k) for k in ("renpy", "_renpyvita_overlay")}
        self.saved_env = os.environ.get("RENPY_VITA_MOVIE_CACHE")
        self.tmp = tempfile.mkdtemp()
        self.logo_name = load_launcher()["movie_cache_name"]("images/anim/Logo.webm")
        os.makedirs(os.path.join(self.tmp, "movies"))
        with open(os.path.join(self.tmp, "movies", self.logo_name), "wb") as f:
            f.write(b"converted")
        rows = [
            "# RenPy-Vita movie cache 1",
            "# path\tsize\tmtime\tfingerprint\tverdict\tcodec\tWxH\tduration\tsettings\tout_WxH\torigin",
            "images/anim/Logo.webm\t10\t1\t0\tconv\tvp9\t1056x950\t2.0\tx\t604x544\tvita",
            "images/anim/missing.webm\t10\t1\t0\tconv\tvp9\t1920x1080\t2.0\tx\t960x540\tvita",
            "images/anim/todo.webm\t10\t1\t0\ttodo\tvp9\t1920x1080\t2.0\t-\t0x0\t-",
            "../escape.webm\t10\t1\t0\tconv\tvp9\t1920x1080\t2.0\tx\t960x540\tvita",
        ]
        with open(os.path.join(self.tmp, "movies.txt"), "w") as f:
            f.write("\n".join(rows) + "\n")
        renpy = types.ModuleType("renpy")
        renpy.config = types.SimpleNamespace(file_open_callback=None, pad_bindings={})
        renpy.loader = types.SimpleNamespace(open_file=lambda path, mode: ("opened", path, mode))
        sys.modules["renpy"] = renpy
        self.renpy = renpy
        self.launcher = load_launcher()
        self.launcher["overlay_register_module"]()
        os.environ["RENPY_VITA_MOVIE_CACHE"] = self.tmp

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)
        for k, v in self.saved.items():
            if v is None:
                self.sys.modules.pop(k, None)
            else:
                self.sys.modules[k] = v
        if self.saved_env is None:
            os.environ.pop("RENPY_VITA_MOVIE_CACHE", None)
        else:
            os.environ["RENPY_VITA_MOVIE_CACHE"] = self.saved_env

    def test_only_present_converted_movies_are_mapped(self):
        self.assertEqual(self.launcher["movie_cache_install"](), 1)
        cb = self.renpy.config.file_open_callback
        self.assertIs(cb, self.sys.modules["_renpyvita_overlay"].movie_file_open)
        opened = cb("images/anim/logo.webm")  # Ren'Py's lower_map may change the case
        self.assertEqual(opened[1], self.tmp + "/movies/" + self.logo_name)  # flat cache (7cb)
        self.assertIsNone(cb("images/anim/missing.webm"))
        self.assertIsNone(cb("images/anim/todo.webm"))
        self.assertIsNone(cb("../escape.webm"))

    def test_game_callback_kept_for_everything_else(self):
        self.renpy.config.file_open_callback = lambda name: "game:" + name
        self.launcher["movie_cache_install"]()
        cb = self.renpy.config.file_open_callback
        self.assertEqual(cb("script.rpyc"), "game:script.rpyc")
        self.assertEqual(cb("images/anim/Logo.webm")[0], "opened")
        # Installing again (a display restart) does not chain to itself.
        self.launcher["movie_cache_install"]()
        self.assertEqual(self.renpy.config.file_open_callback("script.rpyc"), "game:script.rpyc")

    def test_no_cache(self):
        os.environ.pop("RENPY_VITA_MOVIE_CACHE", None)
        self.assertEqual(self.launcher["movie_cache_install"](), 0)
        self.assertIsNone(self.renpy.config.file_open_callback)


class TestTolerantWalkdir(unittest.TestCase):
    """renpy.loader.walkdir skips entries the memory card lists but cannot
    stat, instead of stopping Ren'Py (TEST_REPORT 7ca)."""

    def test_unreadable_entries_skipped_and_reported(self):
        import os as real_os
        import tempfile
        import types

        tmp = tempfile.mkdtemp()
        try:
            for rel in ("script.rpyc", "a/ok.rpy", "a/broken.rpy", "locked/x.rpy"):
                full = real_os.path.join(tmp, *rel.split("/"))
                real_os.makedirs(real_os.path.dirname(full), exist_ok=True)
                open(full, "w").close()

            class Entry:
                def __init__(self, de):
                    self.name, self.path, self._de = de.name, de.path, de

                def is_dir(self):
                    if self.name == "broken.rpy":
                        raise OSError(22, "Invalid argument", self.path)
                    return self._de.is_dir()

            def scandir(path):
                if path.endswith("locked"):
                    raise OSError(22, "Invalid argument", path)
                return [Entry(de) for de in real_os.scandir(path)]

            fake_os = types.SimpleNamespace(scandir=scandir, path=real_os.path)
            loader = types.ModuleType("renpy.loader")
            loader.os = fake_os
            loader.renpy = types.SimpleNamespace(config=types.SimpleNamespace(developer=False))
            renpy = types.SimpleNamespace(loader=loader)
            launcher = load_launcher()
            self.assertTrue(launcher["install_tolerant_walkdir"](renpy))
            self.assertFalse(launcher["install_tolerant_walkdir"](renpy))  # once
            found = sorted(loader.walkdir(tmp))
            self.assertEqual(found, ["a/ok.rpy", "script.rpyc"])
            self.assertEqual(sorted(real_os.path.basename(p) for p in loader._renpyvita_unreadable),
                             ["broken.rpy", "locked"])
            self.assertEqual(loader.walkdir.__module__, "renpy.loader")
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class TestDeepFiles(unittest.TestCase):
    """Copies of game files nested too deep for the Vita are listed and
    opened through renpy.loader's callbacks (D-061, TEST_REPORT 7cc)."""

    def test_listed_and_opened(self):
        import shutil
        import tempfile
        import types
        import unicodedata

        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "deep"))
            open(os.path.join(tmp, "deep", "aa.dat"), "wb").close()
            with open(os.path.join(tmp, "deep.txt"), "w") as f:
                f.write("# RenPy-Vita deep files 1\n# path\tsize\tfile\n"
                        "00src/phone/apps/Calendar/calendar.rpyc\t0\taa.dat\n"
                        "00src/phone/apps/missing.rpyc\t0\tbb.dat\n"
                        "../escape.rpyc\t0\taa.dat\n"
                        "# signature 0123456789abcdef 3\n")
            loader = types.ModuleType("renpy.loader")
            loader.game_files = []
            loader.scandirfiles_callbacks = []
            loader.file_open_callbacks = ["filesystem"]
            loader.unicodedata = unicodedata
            loader.open_file = lambda path, mode: ("opened", path, mode)
            renpy = types.SimpleNamespace(loader=loader)
            launcher = load_launcher()
            self.assertEqual(launcher["install_deep_files"](renpy, tmp), 1)
            self.assertEqual(launcher["install_deep_files"](renpy, tmp), 1)  # again: no duplicates
            self.assertEqual(len(loader.scandirfiles_callbacks), 1)
            self.assertEqual(loader.file_open_callbacks[0], loader.load_from_renpyvita_deep)
            self.assertEqual(len(loader.file_open_callbacks), 2)
            added = []
            loader.scandirfiles_from_renpyvita_deep(lambda dn, fn, files, seen: added.append((dn, fn)), set())
            self.assertEqual(added, [(None, "00src/phone/apps/Calendar/calendar.rpyc")])
            self.assertEqual(loader.load_from_renpyvita_deep("00src/phone/apps/calendar/CALENDAR.rpyc"),
                             ("opened", tmp + "/deep/aa.dat", "rb"))
            self.assertIsNone(loader.load_from_renpyvita_deep("script.rpyc"))
            self.assertEqual(loader.load_from_renpyvita_deep.__module__, "renpy.loader")
            self.assertEqual(launcher["install_deep_files"](renpy, None), 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def fake_renpy_module(name, source=""):
    """A module named like Ren'Py's, holding `source`'s definitions (so their
    __module__ is `name`, as upstream's are)."""

    import types

    mod = types.ModuleType(name)
    exec(compile(source, name, "exec"), mod.__dict__)
    return mod


def assert_backup_pickles(test, mod):
    """renpy.backup pickles every module global, functions and classes by
    reference (TEST_REPORT 7cd: a wrapper that kept the upstream function
    under another name failed there). Checks that for mod's functions and
    classes, with mod registered under its name."""

    import pickle
    import sys
    import types

    names = mod.__name__.split(".")
    saved = {}
    for i in range(1, len(names) + 1):
        dotted = ".".join(names[:i])
        saved[dotted] = sys.modules.get(dotted)
        sys.modules[dotted] = mod if i == len(names) else types.ModuleType(dotted)
    try:
        for k, v in vars(mod).items():
            if isinstance(v, (types.FunctionType, type)) and not k.startswith("__"):
                try:
                    pickle.dumps(v, protocol=pickle.HIGHEST_PROTOCOL)
                except Exception as exc:  # noqa: BLE001 - reported
                    test.fail("renpy.backup could not pickle %s.%s: %r" % (mod.__name__, k, exc))
    finally:
        for dotted, old in saved.items():
            if old is None:
                sys.modules.pop(dotted, None)
            else:
                sys.modules[dotted] = old


RENPY_SRC = Path(os.environ.get("RENPYVITA_RENPY_SRC", str(Path(__file__).resolve().parents[3] / "build-cpython" / "renpy-src")))


def upstream_fontgroup_namespace():
    """renpy.text.font's FontGroup class from the pinned tree, alone, with a
    stand-in renpy.config."""

    import ast
    import types

    tree = ast.parse((RENPY_SRC / "renpy" / "text" / "font.py").read_text("utf-8"))
    cls = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "FontGroup"][0]
    ns = {"renpy": types.SimpleNamespace(config=types.SimpleNamespace(font_name_map={}))}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "font.py:FontGroup", "exec"), ns)
    return ns


@unittest.skipUnless((RENPY_SRC / "renpy" / "text" / "font.py").exists(), "pinned Ren'Py tree not found")
class TestFontGroupRanges(unittest.TestCase):
    """Large FontGroup ranges are kept as ranges, with upstream's results
    (D-062, TEST_REPORT 7cd)."""

    def setUp(self):
        self.upstream = upstream_fontgroup_namespace()
        self.ours = upstream_fontgroup_namespace()
        exec(compile(load_launcher()["FONTGROUP_RANGES"], "FONTGROUP_RANGES", "exec"), self.ours)
        self.ours["_renpyvita_range_min"] = 64  # small, so ranges and dict entries mix

    def both(self, calls):
        """Runs calls on upstream's and our FontGroups: (upstream groups, ours)."""

        results, errors = [], []
        for ns in (self.upstream, self.ours):
            groups, raised = {}, []
            for name, method, args in calls:
                g = groups.setdefault(name, ns["FontGroup"]())
                args = [groups.setdefault(a[1:], ns["FontGroup"]()) if isinstance(a, str) and a.startswith("@") else a
                        for a in args]
                try:
                    getattr(g, method)(*args)
                except Exception as exc:  # noqa: BLE001 - compared below
                    raised.append(str(exc))
            results.append(groups)
            errors.append(raised)
        self.assertEqual(errors[1], errors[0], calls)
        return results[0], results[1]

    def segments(self, group, text):
        try:
            return list(group.segment(text))
        except Exception as exc:  # noqa: BLE001 - compared
            return ("raised", str(exc))

    def test_wanigame_groups(self):
        self.ours["_renpyvita_range_min"] = 4096  # the real threshold
        calls = [("base", "add", ["sky.otf", 0x20, 0x7E]), ("base", "add", ["sky.otf", 0x4E00, 0x9FFF]),
                 ("base", "add", ["jp.ttf", 0x0000, 0x10FFFF])]
        up, ours = self.both(calls)
        self.assertEqual(len(ours["base"].map), 0x7E - 0x20 + 1)  # the two big ranges are ranges
        text = "Hi あア漢 \u0e01!"
        self.assertEqual(self.segments(ours["base"], text), self.segments(up["base"], text))

    def test_random_sequences_match_upstream(self):
        import random

        rng = random.Random(1234)
        fonts = ["a.ttf", "b.ttf", "c.ttf", "d.ttf"]
        for _ in range(300):
            calls = []
            for _ in range(rng.randint(1, 7)):
                group = rng.choice(["g", "h"])
                kind = rng.random()
                if kind < 0.12:
                    calls.append((group, "add", [rng.choice(fonts), None, None]))
                elif kind < 0.2:
                    calls.append((group, "add", ["@" + ("h" if group == "g" else "g"), None, None]))
                elif kind < 0.3:
                    calls.append((group, "remap", [[rng.randint(0, 400) for _ in range(3)], rng.randint(0, 400)]))
                else:
                    start = rng.randint(0, 400)
                    end = start + rng.choice([0, 5, 40, 63, 64, 100, 300])
                    target = rng.choice([None, None, None, rng.randint(0, 400)])
                    calls.append((group, "add", [rng.choice(fonts), start, end, target, rng.random() < 0.5]))
            up, ours = self.both(calls)
            text = "".join(chr(rng.randint(0, 520)) for _ in range(40))
            for name in up:
                self.assertEqual(self.segments(ours[name], text), self.segments(up[name], text), calls)
                self.assertEqual(ours[name].char_map, up[name].char_map, calls)

    def test_installed_once_into_the_module(self):
        import types

        font = fake_renpy_module("renpy.text.font")
        font.renpy = upstream_fontgroup_namespace()["renpy"]
        tree_source = (RENPY_SRC / "renpy" / "text" / "font.py").read_text("utf-8")
        start = tree_source.index("class FontGroup(object):")
        end = tree_source.index("\ndef ", start) if "\ndef " in tree_source[start:] else len(tree_source)
        exec(compile(tree_source[start:end], "renpy.text.font", "exec"), font.__dict__)
        renpy = types.SimpleNamespace(text=types.SimpleNamespace(font=font))
        launcher = load_launcher()
        self.assertTrue(launcher["install_fontgroup_ranges"](renpy))
        self.assertFalse(launcher["install_fontgroup_ranges"](renpy))
        self.assertEqual(font.FontGroup.add.__module__, "renpy.text.font")
        g = font.FontGroup().add("x.ttf", 0, 0x10FFFF)
        self.assertEqual(g.map, {})
        self.assertEqual(list(g.segment("abc")), [("x.ttf", "abc")])
        assert_backup_pickles(self, font)


def upstream_source_segment(relpath, qualname):
    """Source text of a top-level function or a class method in the pinned tree."""

    import ast

    text = (RENPY_SRC / relpath).read_text("utf-8")
    tree = ast.parse(text)
    parts = qualname.split(".")
    body = tree.body
    node = None
    for part in parts:
        node = [n for n in body if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name == part][0]
        body = node.body
    return ast.get_source_segment(text, node)


RENPY7_SRC = Path(os.environ.get("RENPYVITA_RENPY7_SRC", str(Path(__file__).resolve().parents[3] / "build-cpython" / "r7" / "renpy-src")))


@unittest.skipUnless((RENPY7_SRC / "renpy" / "display" / "im.py").exists(), "pinned Ren'Py 7 tree not found")
class TestImageHalf7(unittest.TestCase):
    """IMAGE_HALF_7 (TEST_REPORT 7cv): Ren'Py 7.8.7's Cache.get with the
    same marked RenPy-Vita changes as IMAGE_HALF's 8.5.3 copy."""

    def test_copy_is_upstream_apart_from_the_marked_changes(self):
        import ast
        import re
        import textwrap

        src = load_launcher()["IMAGE_HALF_7"]
        ours = src[src.index("def _renpyvita_cache_get("):src.index("\n\nCache.get = _renpyvita_cache_get")]
        ours = re.sub(r"\n *# RenPy-Vita \{.*?# RenPy-Vita \}", "", ours, flags=re.S)

        text = (RENPY7_SRC / "renpy" / "display" / "im.py").read_text("utf-8")
        tree = ast.parse(text)
        cls = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Cache"][0]
        get = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "get"][0]
        # The make_render closure is _renpyvita_make_render (shared with
        # Ren'Py 8); the one load_texture line is inside a marked block.
        closure = [n for n in get.body if isinstance(n, ast.FunctionDef) and n.name == "make_render"][0]
        lines = text.splitlines(True)
        theirs = textwrap.dedent("".join(lines[get.lineno - 1:closure.lineno - 1] +
                                         lines[closure.end_lineno:get.end_lineno]))
        theirs = theirs.replace("            ce.texture = renpy.display.draw.load_texture(texsurf)\n", "")

        def norm(x):
            return [line.rstrip() for line in x.replace("def _renpyvita_cache_get(", "def get(").splitlines()
                    if line.strip()]

        self.assertEqual(norm(ours), norm(theirs))

    def test_layered_auto_copy_is_upstream_apart_from_the_lazy_name(self):
        """LAYERED_AUTO_7 (TEST_REPORT 7cx, 7dc): RawAttributeGroup.execute
        from 7.8.7's 00layeredimage.rpy, with renpy.displayable(i) -> a lazy
        name and the walk of every image name -> the names with the prefix."""
        import textwrap

        text = (RENPY7_SRC / "renpy" / "common" / "00layeredimage.rpy").read_text("utf-8")
        start = text.index("    class RawAttributeGroup(object):")
        body = text[text.index("        def execute(self):", start):]
        body = body[:body.index("\n    ", body.index("return rv"))]
        theirs = textwrap.dedent(body).strip()
        ours = load_launcher()["LAYERED_AUTO_7"].strip()
        for a, b in (("Attribute(group, attrs[0], renpy.displayable(i), **properties)",
                      "Attribute(group, attrs[0], _RenpyVitaLazyName(i), **properties)"),
                     ("for i in renpy.list_images():", "for i in _renpyvita_images_with_prefix(pattern):")):
            self.assertEqual(theirs.count(a), 1, a)
            theirs = theirs.replace(a, b)
        self.assertEqual(ours, theirs)

    def test_install_picks_the_engine_version(self):
        """Ren'Py 8's im has Cache._make_render (IMAGE_HALF); 7.8.7's has not
        (IMAGE_HALF_7, whose get renders through _renpyvita_make_render)."""
        import types

        for has_make_render in (True, False):
            class Cache(object):
                pass

            class CacheEntry(object):
                pass

            if has_make_render:
                Cache._make_render = staticmethod(lambda ce: None)
            im = types.ModuleType("im")
            im.Cache, im.CacheEntry = Cache, CacheEntry
            pkg = types.SimpleNamespace(display=types.SimpleNamespace(im=im))
            self.assertTrue(load_launcher()["install_image_half"](pkg, True))
            self.assertIs(Cache.get, im._renpyvita_cache_get)
            self.assertIs(CacheEntry.size, im._renpyvita_entry_size)
            names = Cache.get.__code__.co_names
            if has_make_render:
                self.assertIs(Cache._make_render, im._renpyvita_make_render)
                self.assertIn("_make_render", names)
            else:
                self.assertFalse(hasattr(Cache, "_make_render"))
                self.assertIn("_renpyvita_make_render", names)


@unittest.skipUnless((RENPY_SRC / "renpy" / "display" / "im.py").exists(), "pinned Ren'Py tree not found")
class TestImageHalf(unittest.TestCase):
    """Half-size textures for games drawn at twice the screen's resolution
    (D-063, TEST_REPORT 7ce), on upstream's Cache/CacheEntry classes."""

    # sha256 of upstream's Cache.get, Cache._make_render and CacheEntry.size
    # in the pinned Ren'Py: IMAGE_HALF copies them; if upstream changes, copy
    # the new code into IMAGE_HALF and update these.
    UPSTREAM = {
        "Cache.get": "ca9c8197d18a9df7f5b0ff20dbedf422a1818e6af9bdee34ebacdfb63f9c6c6c",
        "Cache._make_render": "2d96fec877e1633cbd6485bb57e2a6cc89ca4eda51327c9f7b8294466a545f87",
        "CacheEntry.size": "ec95c9a6c59b074b2031df6bd493192e03a013e409842edf0565b05cf19aa03f",
    }

    def test_upstream_unchanged(self):
        import hashlib

        for name, digest in self.UPSTREAM.items():
            text = upstream_source_segment("renpy/display/im.py", name)
            self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), digest, name)

    def make_im(self, per_virt=0.5, enabled=True):
        import ast
        import threading
        import time
        import types

        test = self

        class Matrix2D:
            def __init__(self, xdx, xdy, ydx, ydy):
                self.m = (xdx, xdy, ydx, ydy)

        class Render:
            def __init__(self, w, h):
                self.width, self.height = w, h
                self.forward = self.reverse = None
                self.children = []
                self.properties = {}
                self.cached_texture = None

            def blit(self, what, pos):
                self.children.append((what, pos))

            def add_property(self, k, v):
                self.properties[k] = v

            def get_size(self):
                return (self.width, self.height)

        class Texture:
            def __init__(self, size, properties):
                self.size = size
                self.properties = properties

            def get_size(self):
                return self.size

        class Draw:
            draw_per_virt = per_virt

            def __init__(self):
                self.loads = []

            def load_texture(self, surf, transient=False, properties={}):
                self.loads.append(dict(properties))
                w, h = surf.get_size()
                if properties.get("renpyvita_half"):
                    w, h = (w + 1) // 2, (h + 1) // 2
                return Texture((w, h), properties)

            def ready_one_texture(self):
                return False

            def mutated_surface(self, surf):
                pass

        class ExceptionInfo:
            def __init__(self, *args):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        log = []
        config = types.SimpleNamespace(optimize_texture_bounds=True, debug_image_cache=False, cache_surfaces=False,
                                       expand_texture_bounds=0, image_cache_size=None, image_cache_size_mb=80)
        renpy = types.SimpleNamespace(
            emscripten=True, config=config, game=types.SimpleNamespace(ExceptionInfo=ExceptionInfo),
            display=types.SimpleNamespace(draw=Draw(), log=types.SimpleNamespace(write=log.append),
                                          render=types.SimpleNamespace(Render=Render, mutated_surface=lambda s: None),
                                          matrix=types.SimpleNamespace(Matrix2D=Matrix2D)),
            gl2=types.SimpleNamespace(gl2texture=types.SimpleNamespace(_vita_upload_stats=[5, 0.5, 0.5, 0])))

        text = (RENPY_SRC / "renpy" / "display" / "im.py").read_text("utf-8")
        tree = ast.parse(text)
        wanted = {"CacheEntry", "Cache", "expand_bounds", "ensure_bounds_divide_evenly"}
        nodes = [n for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name in wanted]
        self.assertEqual({n.name for n in nodes}, wanted)
        source = "\n\n".join(ast.get_source_segment(text, n) for n in nodes)

        # Stand-ins defined in the module itself, so they pickle by reference.
        im = fake_renpy_module("renpy.display.im", """from typing import Any


class Surface:
    def __init__(self, size, bounding=None):
        self.size = size
        self.bounding = bounding or (0, 0) + size

    def get_size(self):
        return self.size

    def get_bounding_rect(self):
        return self.bounding

    def subsurface(self, rect):
        return Surface(tuple(rect[2:]))


class ImageBase:
    cache = True
    mipmap = None
    pixel_perfect = False
    optimize_bounds = True
    oversample = 1

    def __init__(self, surf, filename="x.png"):
        self.surf = surf
        self.filename = filename

    def load(self):
        return self.surf

    def get_oversample(self):
        return self.oversample


class UnoptimizedTexture(ImageBase):
    pass
""")
        im.__dict__.update(renpy=renpy, threading=threading, time=time)
        Surface, ImageBase, UnoptimizedTexture = im.Surface, im.ImageBase, im.UnoptimizedTexture
        exec(compile(source, "renpy.display.im", "exec"), im.__dict__)
        pkg = types.SimpleNamespace(display=types.SimpleNamespace(im=im))
        self.assertEqual(load_launcher()["install_image_half"](pkg, enabled), enabled)
        cache = im.Cache()
        return im, cache, renpy, log, Surface, ImageBase, UnoptimizedTexture, test

    def test_full_screen_image(self):
        im, cache, renpy, log, Surface, ImageBase, _, _ = self.make_im()
        image = ImageBase(Surface((1920, 1080)))
        rv = cache.get(image, render=True)
        self.assertEqual(renpy.display.draw.loads, [{"renpyvita_half": True}])
        self.assertEqual(rv.get_size(), (1920, 1080))
        (child, pos), = rv.children
        self.assertEqual(pos, (0, 0))
        self.assertEqual(child.get_size(), (1920, 1080))
        self.assertEqual(child.forward.m, (0.5, 0, 0, 0.5))
        self.assertEqual(child.reverse.m, (2.0, 0, 0, 2.0))
        self.assertEqual(child.children[0][0].get_size(), (960, 540))
        self.assertIs(rv.cached_texture, child.children[0][0])
        self.assertEqual(cache.cache_size, int(960 * 540 * 1.34))  # a quarter of upstream's count
        entry = cache.cache[image]
        cache.kill(entry)
        self.assertEqual(cache.cache_size, 0)
        self.assertTrue(any("loaded at half size" in line for line in log))
        self.assertTrue(any("x.png 1920x1080 loaded in" in line and "texture 960x540" in line for line in log))
        im._renpyvita_half_stats["since"] -= 11  # the summary comes every 10 s
        # 3 uploads since the first load, which saw patch 0004's 4 counters;
        # patch 0007 adds the premultiply loop's own seconds (D-066).
        renpy.gl2.gl2texture._vita_upload_stats = [8, 0.53, 0.506, 3, 0.012]
        cache.get(ImageBase(Surface((640, 360)), "y.png"), render=True)
        summary = [line for line in log if line.startswith("images: last")]
        self.assertEqual(len(summary), 1, log)
        self.assertIn("2 loaded", summary[0])
        self.assertIn("2 at half size; 3 uploaded (premultiply avg 10.0 ms of which loop 4.0 ms, upload avg 2.0 ms, "
                      "3 at half size)", summary[0])
        assert_backup_pickles(self, im)

    def test_sprite_with_transparent_margins_and_odd_size(self):
        im, cache, renpy, _, Surface, ImageBase, _, _ = self.make_im()
        image = ImageBase(Surface((1001, 1080), bounding=(301, 40, 399, 1001)))
        rv = cache.get(image, render=True)
        self.assertEqual(rv.get_size(), (1001, 1080))
        (child, pos), = rv.children
        self.assertEqual(pos, (301, 40))
        self.assertEqual(child.get_size(), (399, 1001))
        self.assertEqual(child.children[0][0].get_size(), (200, 501))
        self.assertEqual(child.reverse.m, (399 / 200, 0, 0, 1001 / 501))
        self.assertIsNone(rv.cached_texture)  # bounds are not the whole image, as upstream

    def test_oversampled_image(self):
        im, cache, renpy, _, Surface, ImageBase, _, _ = self.make_im()
        image = ImageBase(Surface((3840, 2160)))
        image.oversample = 2
        rv = cache.get(image, render=True)
        self.assertEqual(rv.get_size(), (1920.0, 1080.0))
        (child, pos), = rv.children
        self.assertEqual(child.get_size(), (1920.0, 1080.0))
        self.assertEqual(child.children[0][0].get_size(), (1920, 1080))
        self.assertEqual(child.reverse.m, (1.0, 0, 0, 1.0))

    def test_left_alone(self):
        # A game at most 1.96x the screen (e.g. 1280x720): upstream's path.
        im, cache, renpy, _, Surface, ImageBase, Unoptimized, _ = self.make_im(per_virt=0.75)
        rv = cache.get(ImageBase(Surface((1280, 720))), render=True)
        self.assertEqual(renpy.display.draw.loads, [{}])
        self.assertEqual(rv.children[0][0].get_size(), (1280, 720))
        self.assertEqual(cache.cache_size, int(1280 * 720 * 1.34))
        # Shader inputs keep full size.
        im, cache, renpy, _, Surface, ImageBase, Unoptimized, _ = self.make_im()
        cache.get(Unoptimized(Surface((1920, 1080))), render=True)
        self.assertEqual(renpy.display.draw.loads, [{}])
        # Switched off.
        im, cache, renpy, log, Surface, ImageBase, Unoptimized, _ = self.make_im(enabled=False)
        cache.get(ImageBase(Surface((1920, 1080))), render=True)
        self.assertEqual(renpy.display.draw.loads, [{}])
        self.assertTrue(any("full size (images-full-size.txt)" in line for line in log), log)
        im._renpyvita_half_stats["since"] -= 11
        cache.get(ImageBase(Surface((64, 64)), "y.png"), render=True)
        summary = [line for line in log if line.startswith("images: last")]
        self.assertEqual(len(summary), 1, log)
        self.assertTrue(summary[0].startswith("images: last 11 s: 2 loaded"), summary)

    def test_choice_per_game_and_for_every_game(self):
        """Options > Images writes images-full-size.txt into the game's cache
        folder; the same file in the data folder applies to every game (D-064)."""
        import tempfile

        choice = load_launcher()["image_half_choice"]
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, "RenPy-Vita")
            cache = os.path.join(data, "cache", "Some Game")
            os.makedirs(cache)
            self.assertEqual(choice(data, cache), (True, ""))
            self.assertEqual(choice(data, None), (True, ""))
            with open(os.path.join(cache, "images-full-size.txt"), "w") as f:
                f.write("x")
            self.assertEqual(choice(data, cache), (False, "chosen in the launcher's Options"))
            self.assertEqual(choice(data, os.path.join(data, "cache", "Other")), (True, ""))
            with open(os.path.join(data, "images-full-size.txt"), "w") as f:
                f.write("")
            half, why = choice(data, os.path.join(data, "cache", "Other"))
            self.assertFalse(half)
            self.assertIn("for every game", why)
        # The reason reaches the log line.
        im, cache, renpy, log, Surface, ImageBase, _, _ = self.make_im(enabled=False)
        import types

        pkg = types.SimpleNamespace(display=types.SimpleNamespace(im=im))
        load_launcher()["install_image_half"](pkg, False, "chosen in the launcher's Options")
        cache.get(ImageBase(Surface((1920, 1080))), render=True)
        self.assertTrue(any("full size (chosen in the launcher's Options)" in line for line in log), log)

    def test_large_shader_inputs_are_named_once(self):
        """D-067: an UnoptimizedTexture stays full size (D-063); a large one
        is named in the log, once, so a device log says what costs 16 MB."""
        im, cache, renpy, log, Surface, ImageBase, UnoptimizedTexture, _ = self.make_im()
        big = UnoptimizedTexture(Surface((1975, 2183)), "images/bg_metro_base.png")
        cache.get(big, render=True)
        cache.kill(cache.cache[big])
        cache.get(big, render=True)
        cache.get(UnoptimizedTexture(Surface((512, 512)), "small.png"), render=True)
        named = [line for line in log if "kept at full size" in line]
        self.assertEqual(named, ["images: images/bg_metro_base.png 1975x2183 kept at full size: "
                                 "a shader or mesh input (UnoptimizedTexture)"])
        self.assertNotIn({"renpyvita_half": True}, renpy.display.draw.loads)

    def test_canvases_follow_the_image_choice(self):
        """Native patch 0008 (D-067): Render.canvas() is uploaded at half size
        exactly when images are; a render module without the patch is left
        alone."""
        import types

        im = types.ModuleType("renpy.display.im")
        im._renpyvita_cache_get = True  # IMAGE_HALF already installed
        render = types.SimpleNamespace(_renpyvita_canvas_half=False)
        pkg = types.SimpleNamespace(display=types.SimpleNamespace(im=im, render=render))
        install = load_launcher()["install_image_half"]
        self.assertTrue(install(pkg, True))
        self.assertIs(render._renpyvita_canvas_half, True)
        self.assertFalse(install(pkg, False, "chosen in the launcher's Options"))
        self.assertIs(render._renpyvita_canvas_half, False)
        old = types.SimpleNamespace()
        install(types.SimpleNamespace(display=types.SimpleNamespace(im=im, render=old)), True)
        self.assertFalse(hasattr(old, "_renpyvita_canvas_half"))

    def test_surfaces_stay_full_size(self):
        im, cache, renpy, _, Surface, ImageBase, _, _ = self.make_im()
        surf = Surface((1920, 1080))
        self.assertIs(cache.get(ImageBase(surf)), surf)
        self.assertEqual(renpy.display.draw.loads, [])


class TestMovieScale(unittest.TestCase):
    """A converted movie is drawn at its original's size (D-062, TEST_REPORT 7cd)."""

    def test_playing_oversample_scaled(self):
        import shutil
        import tempfile
        import types

        tmp = tempfile.mkdtemp()
        try:
            cols = ["sz", "mt", "0" * 16]
            with open(os.path.join(tmp, "movies.txt"), "w", encoding="utf-8") as f:
                f.write("# RenPy-Vita movie cache 1\n# path...\n")
                for path, verdict, size, out in (("images/Intro.webm", "conv", "1920x1080", "960x540"),
                                                 ("images/small.webm", "conv", "640x360", "640x360"),
                                                 ("images/hw.mp4", "hw", "1280x720", "0x0")):
                    f.write("\t".join([path] + cols + [verdict, "vp9", size, "3.0", "s", out, "vita"]) + "\n")
            video = fake_renpy_module("renpy.display.video", "def find_oversampled(new, filename):\n"
                                      "    new.playing_oversample = 2.0 if '@2' in filename else 1.0\n"
                                      "    return filename\n")
            find_oversampled = video.find_oversampled
            renpy = types.SimpleNamespace(display=types.SimpleNamespace(video=video))
            launcher = load_launcher()
            self.assertEqual(launcher["install_movie_scale"](renpy, tmp), 1)
            self.assertEqual(launcher["install_movie_scale"](renpy, tmp), 1)  # again: same wrapper
            self.assertIs(video._renpyvita_upstream_find_oversampled, find_oversampled)
            movie = types.SimpleNamespace()
            self.assertEqual(video.find_oversampled(movie, "<loop 1.0>/images/intro.webm"),
                             "<loop 1.0>/images/intro.webm")
            self.assertEqual(movie.playing_oversample, 0.5)
            for name in ("images/small.webm", "images/hw.mp4", "images/other@2.webm"):
                video.find_oversampled(movie, name)
                self.assertEqual(movie.playing_oversample, 2.0 if "@2" in name else 1.0, name)
            video.find_oversampled(movie, ["images/intro.webm"])  # a playlist: left alone
            self.assertEqual(movie.playing_oversample, 1.0)
            self.assertEqual(video.find_oversampled.__module__, "renpy.display.video")
            assert_backup_pickles(self, video)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMovieScale7(unittest.TestCase):
    """Ren'Py 7.8.7 has no find_oversampled: Movie.render is wrapped so a
    converted movie without size= is drawn at its original's size
    (TEST_REPORT 7dr)."""

    SOURCE = (
        "class Render(object):\n"
        "    def __init__(self, w, h):\n"
        "        self.size = (w, h); self.forward = self.reverse = None; self.children = []\n"
        "    def get_size(self):\n"
        "        return self.size\n"
        "    def blit(self, r, pos):\n"
        "        self.children.append((r, pos))\n"
        "class Tex(object):\n"
        "    def __init__(self, w, h):\n"
        "        self.size = (w, h)\n"
        "    def get_size(self):\n"
        "        return self.size\n"
        "texture = {}\n"
        "class Movie(object):\n"
        "    def __init__(self, channel, size=None, start=False):\n"
        "        self.channel, self.size, self.start = channel, size, start\n"
        "    def render(self, width, height, st, at):\n"
        "        if self.start:\n"
        "            return Render(300, 200)  # the start image\n"
        "        return Render(*texture[self.channel].get_size()) if self.size is None else Render(*self.size)\n")

    def test_converted_movies_drawn_at_their_original_size(self):
        import shutil
        import tempfile
        import types

        tmp = tempfile.mkdtemp()
        try:
            cols = ["sz", "mt", "0" * 16]
            with open(os.path.join(tmp, "movies.txt"), "w", encoding="utf-8") as f:
                f.write("# RenPy-Vita movie cache 1\n# path...\n")
                for path, size, out in (("videos/Intro.webm", "1920x1080", "960x540"),
                                        ("videos/small.webm", "640x360", "640x360")):
                    f.write("\t".join([path] + cols + ["conv", "vp9", size, "3.0", "s", out, "vita"]) + "\n")
            video = fake_renpy_module("renpy.display.video", self.SOURCE)
            playing = {}
            matrix = types.SimpleNamespace(Matrix2D=lambda *m: m)
            video.renpy = types.SimpleNamespace(
                audio=types.SimpleNamespace(music=types.SimpleNamespace(get_playing=playing.get)),
                display=types.SimpleNamespace(render=types.SimpleNamespace(Render=video.Render), matrix=matrix))
            upstream = video.Movie.__dict__["render"]
            renpy = types.SimpleNamespace(display=types.SimpleNamespace(video=video))
            launcher = load_launcher()
            self.assertEqual(launcher["install_movie_scale"](renpy, tmp), 1)
            self.assertEqual(launcher["install_movie_scale"](renpy, tmp), 1)  # again: wrapped once
            self.assertIs(video.Movie.render.__defaults__[0], upstream)

            video.texture["m"] = video.Tex(960, 540)
            playing["m"] = "<loop 0.0>/videos/intro.webm"
            rv = video.Movie("m").render(1920, 1080, 0, 0)
            self.assertEqual(rv.get_size(), (1920.0, 1080.0))
            self.assertEqual((rv.forward, rv.reverse), ((0.5, 0.0, 0.0, 0.5), (2.0, 0.0, 0.0, 2.0)))
            self.assertEqual(rv.children[0][0].get_size(), (960, 540))

            # Left alone: size= (already fitted), the start image, a movie
            # that is not converted or not smaller, nothing playing.
            self.assertEqual(video.Movie("m", size=(800, 450)).render(1920, 1080, 0, 0).get_size(), (800, 450))
            self.assertEqual(video.Movie("m", start=True).render(1920, 1080, 0, 0).get_size(), (300, 200))
            for name in ("videos/small.webm", "videos/other.webm", None, ["videos/intro.webm"]):
                playing["m"] = name
                self.assertEqual(video.Movie("m").render(1920, 1080, 0, 0).get_size(), (960, 540), name)
            assert_backup_pickles(self, video)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMovieStats(unittest.TestCase):
    """Counts of the movie frames Ren'Py takes, with the decoder's and the
    uploads' numbers, every 10 s of movie (D-065, TEST_REPORT 7cg)."""

    def test_counts_and_report(self):
        import sys
        import types
        from unittest import mock

        clock = [1000.0]
        log = []
        frames = []  # (tex, new) returned by upstream, one per call
        video = fake_renpy_module("renpy.display.video",
                                  "def get_movie_texture(channel, mask_channel=None, side_mask=False, mipmap=None):\n"
                                  "    return frames.pop(0)\n")
        video.frames = frames
        video.renpy = types.SimpleNamespace(display=types.SimpleNamespace(
            log=types.SimpleNamespace(write=log.append)))
        upstream = video.get_movie_texture
        renpy = types.SimpleNamespace(display=types.SimpleNamespace(video=video))
        launcher = load_launcher()
        self.assertTrue(launcher["install_movie_stats"](renpy))
        self.assertTrue(launcher["install_movie_stats"](renpy))  # again: same wrapper
        self.assertIs(video._renpyvita_upstream_get_movie_texture, upstream)
        video._renpyvita_time = types.SimpleNamespace(time=lambda: clock[0])

        # Counters as the Vita gives them: decoder totals (decoded, decode us,
        # converted, convert us) and patch 0004's uploads (count, premultiply s,
        # upload s, half) with patch 0007's premultiply loop s.
        vstats = [(100, 2_000_000, 100, 1_000_000)]
        uploads = [[10, 1.0, 0.5, 0, 0.2]]
        fake_vita = types.SimpleNamespace(video_stats=lambda: vstats[0])
        gl2texture = types.SimpleNamespace(_vita_upload_stats=uploads[0])
        gl2 = types.SimpleNamespace(gl2texture=gl2texture)
        renpy_pkg = types.ModuleType("renpy")
        renpy_pkg.gl2 = gl2
        modules = {"_renpyvita": fake_vita, "renpy": renpy_pkg, "renpy.gl2": gl2, "renpy.gl2.gl2texture": gl2texture}
        with mock.patch.dict(sys.modules, modules):
            frames.append(("t0", True))
            self.assertEqual(video.get_movie_texture("movie"), ("t0", True))
            # During the window: the decoder and the uploads move on.
            vstats[0] = (340, 2_000_000 + 240 * 25_000, 330, 1_000_000 + 230 * 11_000)
            uploads[0][:] = [10 + 40, 1.0 + 40 * 0.008, 0.5 + 40 * 0.014, 0, 0.2 + 40 * 0.003]
            # Calls every 0.125 s (exact in binary), a new frame every other
            # call, one call 0.625 s late: 10 s at the last call.
            for i in range(76):
                clock[0] += 0.625 if i == 40 else 0.125
                frames.append(("t", i % 2 == 0))
                video.get_movie_texture("movie", None, False, None)
        reports = [line for line in log if line.startswith("movies: last")]
        self.assertEqual(len(reports), 1, log)
        line = reports[0]
        self.assertTrue(line.startswith("movies: last 10.0 s: "), line)
        self.assertIn("240 decoded (25.0 ms each), 230 converted (11.0 ms each)", line)
        self.assertIn("Ren'Py took 39 new frames (longest wait 750 ms)", line)
        self.assertIn("191 dropped unseen", line)
        self.assertIn("40 textures uploaded in all (premultiply 8.0 ms of which loop 3.0 ms, upload 14.0 ms each)",
                      line)

        # Without the Vita's counters (Vita3K builds have them; the PC does not).
        log.clear()
        clock[0] += 100.0  # a new movie later: a fresh window
        for i in range(81):
            frames.append(("t", True))
            video.get_movie_texture("movie")
            clock[0] += 0.125
        reports = [line for line in log if line.startswith("movies: last")]
        self.assertEqual(len(reports), 1, log)
        self.assertIn("Ren'Py took 81 new frames (longest wait 125 ms)", reports[0])
        self.assertNotIn("decoded", reports[0])
        assert_backup_pickles(self, video)


class TestPresplashThrottle(unittest.TestCase):
    """The presplash redraws at most twice a second (D-062, TEST_REPORT 7cd)."""

    def test_throttled(self):
        import types

        clock = [100.0]
        drawn = []
        presplash = fake_renpy_module("renpy.display.presplash", "pump_count = 0\n"
                                      "def pump_window():\n"
                                      "    global pump_count\n"
                                      "    pump_count += 1\n"
                                      "    drawn.append(time.time())\n")
        presplash.time = types.SimpleNamespace(time=lambda: clock[0])
        presplash.drawn = drawn
        renpy = types.SimpleNamespace(display=types.SimpleNamespace(presplash=presplash))
        launcher = load_launcher()
        self.assertTrue(launcher["install_presplash_throttle"](renpy))
        self.assertFalse(launcher["install_presplash_throttle"](renpy))
        for _ in range(32):  # 4 s of calls every 0.125 s (exact in binary)
            presplash.pump_window()
            clock[0] += 0.125
        self.assertEqual(presplash.pump_count, 32)  # progress still counts every call
        self.assertEqual(drawn, [100.0 + 0.5 * i for i in range(8)])
        assert_backup_pickles(self, presplash)


class TestEngineCompat(unittest.TestCase):
    """Internals restored for games built with an earlier Ren'Py 8.x
    (TEST_REPORT 7bu). A stub renpy.loader holds the module globals the real
    one has; the restored function must clear them in place, pickle by
    reference (renpy.backup) and never replace an existing function."""

    def setUp(self):
        import sys
        import types

        self.sys = sys
        self.saved = {k: sys.modules.get(k) for k in ("renpy", "renpy.loader")}
        renpy = types.ModuleType("renpy")
        loader = types.ModuleType("renpy.loader")
        loader.game_files = [(None, "images/a.png")]
        loader.common_files = [("/common", "_developer/x.rpy")]
        renpy.loader = loader
        sys.modules["renpy"] = renpy
        sys.modules["renpy.loader"] = loader
        self.renpy = renpy
        self.launcher = load_launcher()

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                self.sys.modules.pop(k, None)
            else:
                self.sys.modules[k] = v

    def test_cleardirfiles_restored_and_clears_in_place(self):
        import pickle

        loader = self.renpy.loader
        game_files = loader.game_files
        self.assertEqual(self.launcher["install_engine_compat"](self.renpy), ["renpy.loader.cleardirfiles"])
        loader.cleardirfiles()
        self.assertEqual(loader.game_files, [])
        self.assertEqual(loader.common_files, [])
        self.assertIs(loader.game_files, game_files)  # same list object, as 8.5's index_files()
        self.assertEqual(loader.cleardirfiles.__module__, "renpy.loader")
        self.assertIs(pickle.loads(pickle.dumps(loader.cleardirfiles)), loader.cleardirfiles)
        # Installing twice adds nothing.
        self.assertEqual(self.launcher["install_engine_compat"](self.renpy), [])

    def test_existing_function_kept(self):
        def own():
            return "engine's own"

        self.renpy.loader.cleardirfiles = own
        self.assertEqual(self.launcher["install_engine_compat"](self.renpy), [])
        self.assertIs(self.renpy.loader.cleardirfiles, own)


class TestNullStdio(unittest.TestCase):
    """The Vita starts Python without stdio (sys.stdout is None). The
    launcher applies upstream's null_files() rule before renpy.log captures
    the real files (TEST_REPORT 7bu)."""

    def setUp(self):
        import sys

        self.sys = sys
        self.saved = (sys.stdout, sys.stderr)

    def tearDown(self):
        self.sys.stdout, self.sys.stderr = self.saved

    def test_missing_stdio_discards_writes(self):
        self.sys.stdout = None
        self.sys.stderr = None
        replaced = load_launcher()["install_null_stdio"]()
        out, err = self.sys.stdout, self.sys.stderr
        self.sys.stdout, self.sys.stderr = self.saved
        self.assertEqual(sorted(replaced), ["stderr", "stdout"])
        self.assertIsNone(out.write("==PERSISTENCE DELIVERED==\n"))
        out.flush()
        err.write("x")

    def test_real_stdio_kept(self):
        import io
        import os

        r, w = os.pipe()
        try:
            with io.open(w, "w", closefd=False) as f:
                self.sys.stdout = f
                self.sys.stderr = f
                self.assertEqual(load_launcher()["install_null_stdio"](), [])
                self.assertIs(self.sys.stdout, f)
                self.sys.stdout, self.sys.stderr = self.saved
        finally:
            os.close(r)
            os.close(w)


if __name__ == "__main__":
    unittest.main()
