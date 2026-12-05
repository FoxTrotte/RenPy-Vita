"""install_no_auto_mipmap (runtime/python/vita_launcher.py, NO AUTO MIPMAPS,
TEST_REPORT 7dk): once the game's config is final, config.mipmap "auto"
becomes False and GL2Draw.auto_mipmap is kept False at every interaction;
a game asking for mipmap=True keeps it.

    PYTHONPATH=. python3 -m unittest tests.host.test_no_auto_mipmap
"""

import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


class TestNoAutoMipmap(unittest.TestCase):

    def make(self, mipmap):
        ns = {"__name__": "vita_launcher_mipmap_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        self.lines = []
        ns["live"] = self.lines.append

        class Cache(object):
            def init(self):
                pass

        self.config = types.SimpleNamespace(mipmap=mipmap, interact_callbacks=[])
        self.draw = types.SimpleNamespace(auto_mipmap=True)  # 960x544 for 1920x1080: 50% < 75%
        self.renpy = types.SimpleNamespace(config=self.config,
                                           display=types.SimpleNamespace(im=types.SimpleNamespace(Cache=Cache),
                                                                         draw=None))
        self.assertTrue(ns["install_no_auto_mipmap"](self.renpy))
        self.assertFalse(ns["install_no_auto_mipmap"](self.renpy))  # once
        Cache().init()
        return Cache

    def interact(self):
        for cb in self.config.interact_callbacks:
            cb()

    def test_auto_becomes_false(self):
        self.make("auto")
        self.assertIs(self.config.mipmap, False)
        self.assertIn("'auto' -> False", self.lines[0])

    def test_auto_mipmap_kept_off_after_the_display_starts(self):
        cache = self.make("auto")
        self.renpy.display.draw = self.draw  # the display starts after Cache.init
        self.interact()
        self.assertIs(self.draw.auto_mipmap, False)
        self.draw.auto_mipmap = True  # a display reset recomputes it
        self.interact()
        self.assertIs(self.draw.auto_mipmap, False)
        cache().init()  # the error screen calls it again: one callback
        self.assertEqual(len(self.config.interact_callbacks), 1)

    def test_true_and_false_stay(self):
        self.make(True)
        self.assertIs(self.config.mipmap, True)
        self.make(False)
        self.assertIs(self.config.mipmap, False)
        self.assertEqual(self.lines, [])

    def test_ren_py_7_without_config_mipmap(self):
        self.config = None
        ns = {"__name__": "vita_launcher_mipmap_test7"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        ns["live"] = lambda line: None

        class Cache(object):
            def init(self):
                pass

        config = types.SimpleNamespace(interact_callbacks=[])
        renpy = types.SimpleNamespace(config=config, display=types.SimpleNamespace(
            im=types.SimpleNamespace(Cache=Cache), draw=types.SimpleNamespace()))
        ns["install_no_auto_mipmap"](renpy)
        Cache().init()
        for cb in config.interact_callbacks:
            cb()
        self.assertFalse(hasattr(config, "mipmap"))


if __name__ == "__main__":
    unittest.main()
