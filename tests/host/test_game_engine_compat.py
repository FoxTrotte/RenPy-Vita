"""The Ren'Py 8 hook for Python modules shipped as .pyc only, and the screen
clip (runtime/python/vita_launcher.py, TEST_REPORT 7dg / 7dh):

- install_pyc_imports, on the pinned 8.5.3 renpy/importer.py (executed on a
  stand-in renpy.loader whose "archive" is a dict): a package shipped as .pyc
  only imports, a .py of the same module still wins, bytecode of another
  Python version is refused;
- install_screen_clip: the screen render clips only while the screen has
  bars, and the replacement pickles by reference (renpy.backup).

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


class TestScreenClip(unittest.TestCase):

    def setUp(self):
        sys.modules.pop("_renpyvita_layers", None)
        self.addCleanup(sys.modules.pop, "_renpyvita_layers", None)
        self.ns = launcher()
        self.size = (1024, 768)
        render = types.SimpleNamespace(render_screen=lambda root, w, h: FakeRender(*self.size))
        self.renpy = types.SimpleNamespace(display=types.SimpleNamespace(render=render, draw=None))
        self.assertTrue(self.ns["install_screen_clip"](self.renpy))

    def draw(self, box, size=(960, 544)):
        self.renpy.display.draw = types.SimpleNamespace(physical_box=box, physical_size=size)

    def test_bars_clip(self):
        self.draw((117, 0, 725, 544))  # a 4:3 game on the Vita
        rv = self.renpy.display.render.render_screen(None, 1024, 768)
        self.assertTrue(rv.xclipping and rv.yclipping)

    def test_full_screen_not_clipped(self):
        self.draw((0, 0, 960, 544))
        rv = self.renpy.display.render.render_screen(None, 1024, 768)
        self.assertFalse(rv.xclipping or rv.yclipping)

    def test_other_size_not_clipped(self):
        self.draw((117, 0, 725, 544))
        self.size = (1024, 900)
        rv = self.renpy.display.render.render_screen(None, 1024, 768)
        self.assertFalse(rv.xclipping or rv.yclipping)

    def test_unknown_draw_clips(self):
        self.renpy.display.draw = object()  # e.g. the software renderer
        rv = self.renpy.display.render.render_screen(None, 1024, 768)
        self.assertTrue(rv.xclipping)

    def test_pickled_by_reference(self):
        fn = self.renpy.display.render.render_screen
        self.assertIs(pickle.loads(pickle.dumps(fn)), fn)
        self.assertFalse(self.ns["install_screen_clip"](self.renpy))


if __name__ == "__main__":
    unittest.main()
