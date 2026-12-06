"""The Ren'Py 8 hook for Python modules shipped as .pyc only, and the screen
clip and the focus fixes (runtime/python/vita_launcher.py, TEST_REPORT 7dg / 7dh / 7dt /
7du / 7dv):

- install_pyc_imports, on the pinned 8.5.3 renpy/importer.py (executed on a
  stand-in renpy.loader whose "archive" is a dict): a package shipped as .pyc
  only imports, a .py of the same module still wins, bytecode of another
  Python version is refused;
- install_screen_clip: while the screen has bars, the bars are painted
  black over the frame (7dt; the frame itself is not cropped), and the
  replacement pickles by reference (renpy.backup);
- install_focus_fixes (7du): hover and unhover actions run for a touch start
  no transition; a d-pad move that finds nothing from a button with an
  unhovered action unfocuses it and is tried again on the next layout;
- install_predict_slice (7dv): after an inexpensive idle frame, the image
  look-ahead runs for a slice, until it has only its expensive part left.

    PYTHONPATH=. python3 -m unittest tests.host.test_game_engine_compat
"""

import importlib.util
import io
import marshal
import os
import pickle
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"
RENPY_SRC = Path(os.environ.get("RENPYVITA_RENPY_SRC", str(Path(__file__).resolve().parents[3] / "build-cpython" / "renpy-src")))
IMPORTER = RENPY_SRC / "renpy" / "importer.py"


def launcher():
    ns = {"__name__": "vita_launcher_engine_compat_test"}
    exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
    return ns


def pyc(source, magic=None):
    code = compile(source, "<archive>", "exec")
    header = (magic or importlib.util.MAGIC_NUMBER) + b"\x01\x00\x00\x00" + b"\x00" * 8
    return header + marshal.dumps(code)


class ArchiveImporter(object):
    """renpy.importer on a stand-in loader serving `files` (name -> bytes)."""

    def __init__(self, files):
        self.files = files
        loader = types.SimpleNamespace(
            game_files=[("archive", n) for n in sorted(files)],
            scandirfiles=lambda: None,
            transpath=lambda name: None,  # not a loose file
            load=lambda name, tl=True: io.BytesIO(self.files[name]),
            TreeEntry=dict,
            tree={},
        )
        self.renpy = types.ModuleType("renpy")
        self.renpy.loader = loader
        saved = {k: sys.modules.get(k) for k in ("renpy", "renpy.loader")}
        sys.modules["renpy"] = self.renpy
        sys.modules["renpy.loader"] = loader
        try:
            mod = types.ModuleType("renpy.importer")
            exec(compile(IMPORTER.read_text("utf-8"), str(IMPORTER), "exec"), mod.__dict__)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        self.renpy.importer = mod

    def __enter__(self):
        self.finder = self.renpy.importer.RenpyImporter()
        self.finder.add_prefix("")
        sys.meta_path.insert(0, self.finder)
        return self

    def __exit__(self, *exc):
        sys.meta_path.remove(self.finder)
        for name in list(sys.modules):
            if name == "rvpkg" or name.startswith("rvpkg.") or name in ("rvsrc", "rvold"):
                del sys.modules[name]


@unittest.skipUnless(IMPORTER.exists(), "pinned Ren'Py 8 tree not found")
class TestPycImports(unittest.TestCase):

    FILES = {
        "rvpkg/__init__.pyc": pyc("VALUE = 'package'\nfrom rvpkg.sub import THING\n"),
        "rvpkg/sub.pyc": pyc("THING = 41 + 1\n"),
        "rvpkg/deep/mod.pyc": pyc("WHERE = __name__\n"),  # namespace package rvpkg.deep
        "rvsrc.py": b"SOURCE = True\n",
        "rvsrc.pyc": pyc("SOURCE = False\n"),
        "rvold.pyc": pyc("X = 1\n", magic=b"\x03\xf3\r\n"),  # Python 2.7
    }

    def test_upstream_finds_no_pyc_module(self):
        with ArchiveImporter(self.FILES):
            with self.assertRaises(ModuleNotFoundError):
                __import__("rvpkg")

    def test_package_from_pyc(self):
        imp = ArchiveImporter(self.FILES)
        self.assertTrue(launcher()["install_pyc_imports"](imp.renpy))
        with imp:
            import rvpkg
            import rvpkg.deep.mod
            self.assertEqual(rvpkg.VALUE, "package")
            self.assertEqual(rvpkg.THING, 42)
            self.assertEqual(rvpkg.deep.mod.WHERE, "rvpkg.deep.mod")
            self.assertEqual(rvpkg.__file__, "$game/rvpkg/__init__.py")
            self.assertEqual(rvpkg.__cached__, "$game/rvpkg/__init__.pyc")
            self.assertIsNone(imp.finder.get_source("rvpkg.sub"))

    def test_source_wins(self):
        imp = ArchiveImporter(self.FILES)
        launcher()["install_pyc_imports"](imp.renpy)
        with imp:
            import rvsrc
            self.assertTrue(rvsrc.SOURCE)

    def test_other_python_refused(self):
        imp = ArchiveImporter(self.FILES)
        launcher()["install_pyc_imports"](imp.renpy)
        with imp:
            with self.assertRaises(ImportError) as cm:
                __import__("rvold")
            self.assertIn("another Python version", str(cm.exception))

    def test_installed_once(self):
        imp = ArchiveImporter(self.FILES)
        ns = launcher()
        self.assertTrue(ns["install_pyc_imports"](imp.renpy))
        self.assertFalse(ns["install_pyc_imports"](imp.renpy))


class FakeRender(object):
    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.xclipping = False
        self.yclipping = False
        self.children = []

    def blit(self, source, pos, focus=True, main=True, index=None):
        self.children.append((source, pos, focus, main))
        return 0


class FakeSolid(object):
    def __init__(self, color):
        self.color = color

    def render(self, width, height, st, at):
        r = FakeRender(width, height)
        r.color = self.color
        return r


class TestScreenClip(unittest.TestCase):
    """While the screen has bars, the frame is wrapped and the bars painted
    black over it (TEST_REPORT 7dt; 7dh clipped the screen render instead,
    which crops 3D-stage layers away)."""

    def setUp(self):
        sys.modules.pop("_renpyvita_layers", None)
        self.addCleanup(sys.modules.pop, "_renpyvita_layers", None)
        self.ns = launcher()
        self.size = (1024, 768)
        self.inner = []

        def render_screen(root, w, h):
            r = FakeRender(*self.size)
            self.inner.append(r)
            render.screen_render = r
            return r

        render = types.SimpleNamespace(render_screen=render_screen, Render=FakeRender, screen_render=None)
        imagelike = types.SimpleNamespace(Solid=FakeSolid)
        self.renpy = types.SimpleNamespace(display=types.SimpleNamespace(render=render, draw=None, imagelike=imagelike))
        self.assertTrue(self.ns["install_screen_clip"](self.renpy))

    def draw(self, box, size=(960, 544)):
        self.renpy.display.draw = types.SimpleNamespace(physical_box=box, physical_size=size)

    def assert_bars(self, rv, w, h):
        inner = self.inner[-1]
        self.assertIsNot(rv, inner)
        self.assertEqual((rv.width, rv.height), (w, h))
        self.assertIs(self.renpy.display.render.screen_render, rv)  # kept alive by mark_sweep
        self.assertEqual(rv.children[0][:2], (inner, (0, 0)))
        self.assertFalse(inner.xclipping or inner.yclipping)  # never cropped
        bars = rv.children[1:]
        self.assertEqual(len(bars), 4)
        e = max(w, h)
        rects = []
        for r, (x, y), focus, main in bars:
            self.assertEqual(r.color, "#000")
            self.assertFalse(focus or main)
            rects.append((x, y, r.width, r.height))
        # Every point within one screen size outside the game's screen is
        # covered, and no point inside it.
        def covered(px, py):
            return any(x <= px < x + rw and y <= py < y + rh for x, y, rw, rh in rects)
        for px, py in ((-1, -1), (-e + 1, h // 2), (w, 0), (w + e - 1, h + e - 1), (w // 2, -1), (w // 2, h),
                       (0, h + e - 1), (-1, h)):
            self.assertTrue(covered(px, py), (px, py))
        for px, py in ((0, 0), (w - 1, h - 1), (w // 2, h // 2), (0, h - 1), (w - 1, 0)):
            self.assertFalse(covered(px, py), (px, py))

    def test_bars_painted(self):
        self.draw((117, 0, 725, 544))  # a 4:3 game on the Vita
        self.assert_bars(self.renpy.display.render.render_screen(None, 1024, 768), 1024, 768)

    def test_thin_bars_painted(self):
        self.draw((0.0, 2.0, 960, 540))  # a 16:9 game on the Vita (Twofold)
        self.size = (2560, 1440)
        self.assert_bars(self.renpy.display.render.render_screen(None, 2560, 1440), 2560, 1440)

    def test_full_screen_unchanged(self):
        self.draw((0, 0, 960, 544))
        rv = self.renpy.display.render.render_screen(None, 1024, 768)
        self.assertIs(rv, self.inner[-1])
        self.assertEqual(rv.children, [])
        self.assertFalse(rv.xclipping or rv.yclipping)

    def test_other_size_unchanged(self):
        self.draw((117, 0, 725, 544))
        self.size = (1024, 900)
        rv = self.renpy.display.render.render_screen(None, 1024, 768)
        self.assertIs(rv, self.inner[-1])

    def test_unknown_draw_painted(self):
        self.renpy.display.draw = object()  # e.g. the software renderer
        self.assert_bars(self.renpy.display.render.render_screen(None, 1024, 768), 1024, 768)

    def test_solid_made_once(self):
        self.draw((117, 0, 725, 544))
        render_screen = self.renpy.display.render.render_screen
        render_screen(None, 1024, 768)
        solid = render_screen.__globals__["_SCREEN_CLIP"]["solid"]
        render_screen(None, 1024, 768)
        self.assertIs(render_screen.__globals__["_SCREEN_CLIP"]["solid"], solid)

    def test_pickled_by_reference(self):
        fn = self.renpy.display.render.render_screen
        self.assertIs(pickle.loads(pickle.dumps(fn)), fn)
        self.assertFalse(self.ns["install_screen_clip"](self.renpy))


class FakeFocus(object):
    def __init__(self, widget, x, y, w, h):
        self.widget = widget
        self.arg = None
        self.x, self.y, self.w, self.h = x, y, w, h

    def inset_rect(self):
        return (self.x, self.y, self.w, self.h)


class TestFocusFixes(unittest.TestCase):
    """Twofold's setup menu: buttons dissolve on hover and are insensitive
    while another one is hovered (TEST_REPORT 7du)."""

    def setUp(self):
        sys.modules.pop("_renpyvita_layers", None)
        self.addCleanup(sys.modules.pop, "_renpyvita_layers", None)
        self.ns = launcher()
        calls = self.calls = []

        class Button(object):
            def __init__(self, name, unhovered=None):
                self.name = name
                self.unhovered = unhovered
                self.style = types.SimpleNamespace(keyboard_focus=True)

            def focus(self, default=False):
                calls.append(("focus", self.name))
                interface.transition[None] = "dissolve-hover"

            def unfocus(self, default=False):
                calls.append(("unfocus", self.name))
                interface.transition[None] = "dissolve-unhover"

        self.Button = Button
        interface = self.interface = types.SimpleNamespace(transition={}, last_event=None, restarts=0)
        focus = self.focus = types.SimpleNamespace(focus_list=[], argument=None, grab=None, current=None,
                                                   pending_focus_type="mouse")
        focus.get_focused = lambda: focus.current

        def change_focus(f, default=False):
            if focus.current is not None:
                focus.current.unfocus(default)
            focus.current = f.widget if f is not None else None
            if f is not None:
                f.widget.focus(default)

        def focus_nearest(*args):
            calls.append(("upstream nearest",))  # finds nothing: the others are insensitive

        focus.change_focus = change_focus
        focus.focus_nearest = focus_nearest
        focus.take_focuses = lambda: calls.append(("take",))
        focus.before_interact = lambda roots: calls.append(("before",))

        def restart():
            interface.restarts += 1

        self.renpy = types.SimpleNamespace(
            display=types.SimpleNamespace(focus=focus, behavior=types.SimpleNamespace(Button=Button)),
            game=types.SimpleNamespace(interface=interface),
            config=types.SimpleNamespace(focus_crossrange_penalty=1024),
            exports=types.SimpleNamespace(restart_interaction=restart))
        self.assertTrue(self.ns["install_focus_fixes"](self.renpy))

    # Touch.

    def test_touch_hover_starts_no_transition(self):
        b = self.Button("b")
        self.interface.transition["screens"] = "kept"
        self.interface.last_event = types.SimpleNamespace(type=1024, touch=True)
        b.focus()
        self.assertEqual(self.interface.transition, {"screens": "kept"})
        b.unfocus()
        self.assertEqual(self.interface.transition, {"screens": "kept"})
        self.assertEqual(self.calls, [("focus", "b"), ("unfocus", "b")])  # the actions still ran

    def test_mouse_hover_keeps_its_transition(self):
        b = self.Button("b")
        self.interface.last_event = types.SimpleNamespace(type=1024, touch=False)
        b.focus()
        self.assertEqual(self.interface.transition, {None: "dissolve-hover"})
        self.interface.last_event = types.SimpleNamespace(type=768)  # a key: no touch attribute
        b.unfocus()
        self.assertEqual(self.interface.transition, {None: "dissolve-unhover"})

    def test_default_focus_untouched(self):
        self.interface.last_event = types.SimpleNamespace(type=1024, touch=True)
        self.Button("b").focus(default=True)
        self.assertEqual(self.interface.transition, {None: "dissolve-hover"})

    # D-pad.

    def down(self):
        # focus_down's arguments (focus.py key_handler), a simpler distance.
        return (0.1, 0.9, 0.9, 0.9, 0.1, 0.1, 0.9, 0.1,
                lambda ax0, ay0, ax1, ay1, bx0, by0, bx1, by1: (by0 - ay0) ** 2 + (bx0 - ax0) ** 2,
                lambda old, new: old[1] + old[3] <= new[1], 0, -1, 0, 0)

    def menu(self, unhovered="unhovered"):
        self.buttons = [self.Button(n, unhovered) for n in ("top", "middle", "bottom")]
        self.all = [FakeFocus(b, 100, 100 + 100 * i, 400, 80) for i, b in enumerate(self.buttons)]

    def test_down_reaches_a_button_the_hovered_one_disabled(self):
        self.menu()
        f = self.focus
        f.current = self.buttons[0]
        f.focus_list = [self.all[0]]  # the others insensitive
        f.focus_nearest(*self.down())
        self.assertIsNone(f.current)  # unfocused: its unhovered ran
        self.assertEqual(self.interface.restarts, 1)
        f.focus_list = self.all
        f.take_focuses()  # the same interaction: not yet
        self.assertIsNone(f.current)
        f.before_interact([])
        f.take_focuses()  # the next one's layout: every button sensitive
        self.assertIs(f.current, self.buttons[1])
        self.assertEqual(f.pending_focus_type, "keyboard")
        self.assertEqual([c for c in self.calls if c[0] != "take" and c[0] != "before"],
                         [("upstream nearest",), ("unfocus", "top"), ("focus", "middle")])

    def test_nothing_that_way_refocuses_the_same_button(self):
        self.menu()
        f = self.focus
        f.current = self.buttons[2]
        f.focus_list = [self.all[2]]
        f.focus_nearest(*self.down())
        f.focus_list = self.all
        f.before_interact([])
        f.take_focuses()
        self.assertIs(f.current, self.buttons[2])

    def test_no_unhovered_no_retry(self):
        self.menu(unhovered=None)
        f = self.focus
        f.current = self.buttons[2]
        f.focus_list = list(self.all)
        f.focus_nearest(*self.down())
        self.assertIs(f.current, self.buttons[2])
        self.assertEqual(self.interface.restarts, 0)
        self.assertEqual(self.calls, [("upstream nearest",)])

    def test_focus_taken_meanwhile_wins(self):
        self.menu()
        f = self.focus
        f.current = self.buttons[0]
        f.focus_list = [self.all[0]]
        f.focus_nearest(*self.down())
        f.current = self.buttons[2]  # e.g. the screen's default_focus
        f.focus_list = self.all
        f.before_interact([])
        f.take_focuses()
        self.assertIs(f.current, self.buttons[2])

    def test_pickled_by_reference(self):
        for fn in (self.focus.focus_nearest, self.focus.take_focuses, self.focus.before_interact,
                   self.Button.focus, self.Button.unfocus):
            self.assertIs(pickle.loads(pickle.dumps(fn)), fn)
        self.assertFalse(self.ns["install_focus_fixes"](self.renpy))


class TestPredictSlice(unittest.TestCase):
    """Ren'Py's look-ahead stops when an event is waiting; on the Vita a
    REDRAW always is in animated scenes (TEST_REPORT 7dv)."""

    def setUp(self):
        sys.modules.pop("_renpyvita_layers", None)
        self.addCleanup(sys.modules.pop, "_renpyvita_layers", None)
        self.ns = launcher()
        self.upstream_calls = []

    def install(self, r7=False, budget=10.0):
        calls = self.upstream_calls
        if r7:
            def idle_frame(self, can_block, expensive):
                calls.append(("r7", can_block, expensive))
        else:
            def idle_frame(self, expensive):
                calls.append(("r8", expensive))
        self.Interface = type("Interface", (object,), {"idle_frame": idle_frame, "prediction_coroutine": None})
        renpy = types.SimpleNamespace(display=types.SimpleNamespace(core=types.SimpleNamespace(Interface=self.Interface)))
        self.assertTrue(self.ns["install_predict_slice"](renpy, budget))
        self.assertFalse(self.ns["install_predict_slice"](renpy, budget))
        return self.Interface()

    def coroutine(self, results):
        sent = self.sent = []

        def gen():
            v = yield True  # primed by upstream (send(None))
            for r in results:
                sent.append(v)
                v = yield r
        g = gen()
        g.send(None)
        return g

    def test_statements_predicted_while_an_event_waits(self):
        i = self.install()
        i.prediction_coroutine = self.coroutine([True, True, True, False, False])
        i.idle_frame(False)
        self.assertEqual(self.upstream_calls, [("r8", False)])
        self.assertEqual(self.sent, [False] * 4)  # up to the first False: only the expensive part left
        self.assertIsNotNone(i.prediction_coroutine)

    def test_finished_coroutine_dropped(self):
        i = self.install()
        i.prediction_coroutine = self.coroutine([True, None])
        i.idle_frame(False)
        self.assertIsNone(i.prediction_coroutine)

    def test_expensive_frames_left_to_upstream(self):
        i = self.install()
        i.prediction_coroutine = self.coroutine([True, True])
        i.idle_frame(True)
        self.assertEqual(self.sent, [])

    def test_budget_ends_the_slice_after_one_step(self):
        i = self.install(budget=0.0)
        i.prediction_coroutine = self.coroutine([True, True, True])
        i.idle_frame(False)
        self.assertEqual(self.sent, [False])  # at least one step

    def test_renpy7_signature(self):
        i = self.install(r7=True)
        i.prediction_coroutine = self.coroutine([True, False])
        i.idle_frame(True, False)
        self.assertEqual(self.upstream_calls, [("r7", True, False)])
        self.assertEqual(self.sent, [False, False])
        i.prediction_coroutine = self.coroutine([True])
        i.idle_frame(True, True)
        self.assertEqual(self.sent, [])

    def test_no_coroutine(self):
        i = self.install()
        i.idle_frame(False)
        self.assertIsNone(i.prediction_coroutine)

    def test_pickled_by_reference(self):
        self.install()
        fn = self.Interface.__dict__["idle_frame"]
        self.assertIs(pickle.loads(pickle.dumps(fn)), fn)


if __name__ == "__main__":
    unittest.main()
