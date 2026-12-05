"""The loose file index (runtime/python/vita_launcher.py, LOOSE FILE INDEX,
TEST_REPORT 7db): renpy.loader.transfn answers from Ren'Py's own listing of
the search folders instead of a stat per folder for every name.

    PYTHONPATH=. python3 -m unittest tests.host.test_loose_file_index
"""

import os
import sys
import tempfile
import types
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


def upstream_transfn(loader, config):
    """Ren'Py 7.8.7's transfn (renpy/loader.py), on the stand-ins."""
    def transfn(name):
        name = name.lstrip('/')
        if config.reject_backslash and "\\" in name:
            raise Exception("Backslash in filename, use '/' instead: %r" % name)
        name = loader.lower_map.get(unicodedata.normalize('NFC', name.lower()), name)
        if isinstance(name, bytes):
            name = name.decode("utf-8")
        for d in config.searchpath:
            fn = os.path.join(config.basedir, d, name)
            loader.add_auto(fn)
            if os.path.isfile(fn):
                return fn
        raise Exception("Couldn't find file '%s'." % name)
    return transfn


class TestLooseFileIndex(unittest.TestCase):

    def setUp(self):
        self.base = tempfile.mkdtemp()
        for rel in ("game/script.rpyc", "game/images/Bg Room.png", "game/.hidden/x.png", "common/_font.ttf",
                    "game/cache/bytecode-27.rpyb", "game/saves/persistent"):
            path = os.path.join(self.base, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()
        config = types.SimpleNamespace(searchpath=["game", "common"], basedir=self.base, reject_backslash=True)
        self.auto = []
        loader = types.SimpleNamespace(lower_map={}, add_auto=self.auto.append, game_files=[], common_files=[])
        loader.transfn = self.upstream = upstream_transfn(loader, config)
        self.renpy = types.SimpleNamespace(loader=loader, config=config, autoreload=False)
        self.scan()
        ns = {"__name__": "vita_launcher_loose_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        sys.modules.pop("_renpyvita_layers", None)
        self.saved = sys.modules.get("renpy")
        sys.modules["renpy"] = self.renpy
        self.assertTrue(ns["install_loose_file_index"](self.renpy))
        self.transfn = loader.transfn
        self.stats = []
        real = os.path.isfile
        self.real_isfile = real

        def counting(fn):
            self.stats.append(fn)
            return real(fn)
        os.path.isfile = counting

    def tearDown(self):
        os.path.isfile = self.real_isfile
        sys.modules.pop("_renpyvita_layers", None)
        if self.saved is None:
            sys.modules.pop("renpy", None)
        else:
            sys.modules["renpy"] = self.saved

    def scan(self):
        """loader.scandirfiles_from_filesystem + the archives' entries."""
        loader, config = self.renpy.loader, self.renpy.config
        game, common = [], []
        for d in config.searchpath:
            top = os.path.join(config.basedir, d)
            for root, dirs, names in os.walk(top):
                dirs[:] = [x for x in dirs if not x.startswith(".")]
                for n in names:
                    if not n.startswith("."):
                        rel = os.path.relpath(os.path.join(root, n), top).replace(os.sep, "/")
                        if rel.startswith("cache/") or rel.startswith("saves/"):
                            continue  # as loader.scandirfiles' add
                        (common if d == "common" else game).append((top, rel))
        game.append((None, "images/in_archive.png"))
        loader.game_files, loader.common_files = game, common
        loader.lower_map = {unicodedata.normalize("NFC", fn.lower()): fn for _, fn in game + common}

    def same(self, name):
        try:
            want = self.upstream(name)
        except Exception as exc:  # noqa: BLE001 - compared
            want = "%s" % exc
        try:
            got = self.transfn(name)
        except Exception as exc:  # noqa: BLE001 - compared
            got = "%s" % exc
        self.assertEqual(got, want, name)
        return got

    def test_loose_files_are_found_as_upstream(self):
        for name in ("script.rpyc", "/script.rpyc", "images/bg room.png", "IMAGES/Bg Room.png", "_font.ttf"):
            self.assertTrue(self.same(name).startswith(self.base), name)

    def test_missing_names_cost_no_stat(self):
        for name in ("backgrounds/location_x_night.jpg", "images/in_archive.png", "script.rpy"):
            self.stats[:] = []
            with self.assertRaises(Exception):
                self.transfn(name)
            self.assertEqual(self.stats, [], name)
            self.same(name)

    def test_special_names_go_upstream(self):
        for name in (".hidden/x.png", "images/../script.rpyc", "a\\b.png"):
            self.same(name)

    def test_device_paths_are_found_as_upstream(self):
        """TEST_REPORT 7dc: the overlay's font is app0:/fonts/... on the
        Vita, where the launcher's path rules make device paths absolute and
        os.path.join restart at them. Here: those rules on a copy of
        posixpath and a folder named "dev:" in the current directory."""
        import posixpath
        ns = {"__name__": "vita_launcher_paths_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        vita = types.ModuleType("posixpath_vita")
        vita.__dict__.update(posixpath.__dict__)
        ns["install_vita_paths"](vita)
        cwd = os.getcwd()
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "dev:", "fonts"))
        open(os.path.join(tmp, "dev:", "fonts", "Montserrat-Bold.ttf"), "w").close()
        saved = posixpath.isabs, posixpath.join
        os.chdir(tmp)
        try:
            posixpath.isabs, posixpath.join = vita.isabs, vita.join
            self.assertEqual(self.same("dev:/fonts/Montserrat-Bold.ttf"), "dev:/fonts/Montserrat-Bold.ttf")
            self.same("dev:/fonts/missing.ttf")
        finally:
            posixpath.isabs, posixpath.join = saved
            os.chdir(cwd)

    def test_a_script_compiled_after_the_scan_is_found(self):
        """TEST_REPORT 7df: a .rpy compiled at start writes its .rpyc after
        the scan; paging reads it again through the loader."""
        path = os.path.join(self.base, "game", "late.rpyc")
        open(path, "w").close()
        self.assertEqual(self.transfn("late.rpyc"), path)

    def test_cache_and_saves_are_found_as_upstream(self):
        """The scan leaves them out; Ren'Py's bytecode cache is game/cache/
        (the first twin run compiled every Python block without it)."""
        self.assertEqual(self.same("cache/bytecode-27.rpyb"),
                         os.path.join(self.base, "game", "cache", "bytecode-27.rpyb"))
        self.same("saves/persistent")

    def test_a_file_removed_after_the_scan_is_missing(self):
        os.remove(os.path.join(self.base, "game", "script.rpyc"))
        with self.assertRaises(Exception):
            self.transfn("script.rpyc")

    def test_a_new_scan_is_used(self):
        path = os.path.join(self.base, "game", "late.png")
        open(path, "w").close()
        with self.assertRaises(Exception):
            self.transfn("late.png")  # not in the listing of the start
        self.scan()  # Ren'Py lists the folders again (cleardirfiles)
        self.assertEqual(self.transfn("late.png"), path)

    def test_a_folder_added_to_the_search_path_goes_upstream(self):
        self.transfn("script.rpyc")  # the index of the start
        os.makedirs(os.path.join(self.base, "mods"))
        open(os.path.join(self.base, "mods", "m.png"), "w").close()
        self.renpy.config.searchpath.append("mods")
        self.assertEqual(self.same("m.png"), os.path.join(self.base, "mods", "m.png"))

    def test_autoreload_watches_every_candidate_as_upstream(self):
        self.renpy.autoreload = True
        self.auto[:] = []
        with self.assertRaises(Exception):
            self.transfn("nowhere.png")
        self.assertEqual(self.auto, [os.path.join(self.base, d, "nowhere.png") for d in ("game", "common")])

    def test_before_the_scan_upstream_answers(self):
        self.renpy.loader.game_files, self.renpy.loader.common_files = [], []
        self.stats[:] = []
        self.same("script.rpyc")
        self.assertTrue(self.stats)


if __name__ == "__main__":
    unittest.main()
