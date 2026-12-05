"""install_image_cache_cap (runtime/python/vita_launcher.py, IMAGE CACHE
CAP, TEST_REPORT 7de, 7dj): the image cache limit, computed by Cache.init
from the game's config (the same code in Ren'Py 7.8.7 and 8.5.3), is capped
at the Vita's image budget; a smaller limit stays.

    PYTHONPATH=. python3 -m unittest tests.host.test_image_cache_cap
"""

import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


class TestImageCacheCap(unittest.TestCase):

    def make(self, image_cache_size=None, image_cache_size_mb=400):
        ns = {"__name__": "vita_launcher_cap_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        self.lines = []
        ns["live"] = self.lines.append
        config = types.SimpleNamespace(image_cache_size=image_cache_size, image_cache_size_mb=image_cache_size_mb,
                                       screen_width=1024, screen_height=768)

        class Cache(object):  # 7.8.7's Cache.init
            cache_limit = 0

            def init(self):
                if config.image_cache_size is not None:
                    self.cache_limit = 2 * config.image_cache_size * config.screen_width * config.screen_height
                else:
                    self.cache_limit = int(config.image_cache_size_mb * 1024 * 1024 // 4)

        renpy = types.SimpleNamespace(display=types.SimpleNamespace(im=types.SimpleNamespace(Cache=Cache)))
        self.assertTrue(ns["install_image_cache_cap"](renpy, 40))
        self.assertFalse(ns["install_image_cache_cap"](renpy, 40))  # once
        c = Cache()
        c.init()
        return c.cache_limit

    def test_summertime_sagas_64_screens_are_capped(self):
        self.assertEqual(self.make(image_cache_size=64), 40 * 1048576 // 4)
        self.assertIn("asks for 384 MB", self.lines[0])

    def test_summertime_saga_21s_512_mb_are_capped(self):
        self.assertEqual(self.make(image_cache_size_mb=512), 40 * 1048576 // 4)
        self.assertIn("asks for 512 MB", self.lines[0])

    def test_a_smaller_limit_stays(self):
        self.assertEqual(self.make(image_cache_size_mb=16), 16 * 1048576 // 4)
        self.assertEqual(self.lines, [])


if __name__ == "__main__":
    unittest.main()
