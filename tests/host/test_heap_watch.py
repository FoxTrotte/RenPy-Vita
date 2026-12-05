"""install_heap_watch (runtime/python/vita_launcher.py, HEAP WATCH,
TEST_REPORT 7dl): once the game's config is final, a periodic callback
checks the Python heap every few seconds and, above HEAP_WATCH_FULL, writes
the big-heap marker the picker reads for the game's next start (once; not
in big-heap mode).

    PYTHONPATH=. python3 -m unittest tests.host.test_heap_watch
"""

import os
import shutil
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"
MIB = 1048576


class TestHeapWatch(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="heap_watch_")
        self.marker = os.path.join(self.tmp, "game", "cache", "renpyvita-bigheap.txt")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, used_mib, big=0):
        ns = {"__name__": "vita_launcher_heap_watch_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        self.lines = []
        ns["live"] = self.lines.append
        self.clock = [100.0]
        ns["time_monotonic"] = lambda: self.clock[0]
        self.used = [used_mib * MIB]
        self.calls = [0]

        def heap_info():
            self.calls[0] += 1
            return 170 * MIB, self.used[0], big

        class Cache(object):
            def init(self):
                pass

        self.config = types.SimpleNamespace(periodic_callbacks=[], gamedir=os.path.join(self.tmp, "game"))
        renpy = types.SimpleNamespace(config=self.config,
                                      display=types.SimpleNamespace(im=types.SimpleNamespace(Cache=Cache)))
        self.assertTrue(ns["install_heap_watch"](renpy, heap_info))
        self.assertFalse(ns["install_heap_watch"](renpy, heap_info))  # once
        Cache().init()
        Cache().init()  # the error screen calls it again: one callback
        self.assertEqual(len(self.config.periodic_callbacks), 1)
        return self.config.periodic_callbacks[0]

    def test_below_the_limit_no_marker_and_throttled(self):
        tick = self.make(140)  # 82%: WaniGame's peak was 80%
        for _ in range(10):
            tick()
        self.assertEqual(self.calls[0], 1)  # every 5 s, not every call
        self.clock[0] += 5.0
        tick()
        self.assertEqual(self.calls[0], 2)
        self.assertFalse(os.path.exists(self.marker))

    def test_summertime_saga_21_writes_the_marker_once(self):
        tick = self.make(140)
        tick()
        self.used[0] = 157 * MIB  # its plateau in device run O
        self.clock[0] += 5.0
        tick()
        self.assertTrue(os.path.exists(self.marker))
        self.assertIn("157 of 170 MiB", self.lines[0])
        self.clock[0] += 50.0
        tick()
        self.assertEqual(self.calls[0], 2)  # done after the marker

    def test_big_heap_mode_writes_no_marker(self):
        tick = self.make(160, big=2)
        tick()
        self.assertFalse(os.path.exists(self.marker))
        self.assertIn("in big-heap mode", self.lines[0])


if __name__ == "__main__":
    unittest.main()
