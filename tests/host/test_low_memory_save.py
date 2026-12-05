"""install_rollback_cap and install_low_memory_save
(runtime/python/vita_launcher.py, TEST_REPORT 7dm): a game's
config.rollback_length above Ren'Py's default is capped once the config is
final; a save that runs out of memory trims the rollback log and tries
once more, and if that fails the game goes on with a note instead of
Ren'Py's error screen.

    PYTHONPATH=. python3 -m unittest tests.host.test_low_memory_save
"""

import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


def load_launcher():
    ns = {"__name__": "vita_launcher_low_memory_save_test"}
    exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
    lines = []
    ns["live"] = lines.append
    ns["time_monotonic"] = lambda: 0.0
    return ns, lines


class Entry(object):
    def __init__(self, hard):
        self.hard_checkpoint = hard


class Log(object):
    def __init__(self, n, hard_every=1):
        self.log = [Entry(i % hard_every == 0) for i in range(n)]
        self.rollback_block = 0
        self.rollback_limit = sum(1 for e in self.log if e.hard_checkpoint)


class TestRollbackCap(unittest.TestCase):

    def make(self, asked):
        ns, lines = load_launcher()

        class Cache(object):
            def init(self):
                pass

        config = types.SimpleNamespace(rollback_length=asked)
        renpy = types.SimpleNamespace(config=config,
                                      display=types.SimpleNamespace(im=types.SimpleNamespace(Cache=Cache)))
        self.assertTrue(ns["install_rollback_cap"](renpy, 128))
        self.assertFalse(ns["install_rollback_cap"](renpy, 128))  # once
        Cache().init()
        return config, lines

    def test_summertime_saga_21_asks_for_512(self):
        config, lines = self.make(512)
        self.assertEqual(config.rollback_length, 128)
        self.assertIn("the game asks for 512", lines[0])

    def test_a_game_asking_for_less_keeps_its_own(self):
        config, lines = self.make(50)
        self.assertEqual(config.rollback_length, 50)
        self.assertEqual(lines, [])


class TestLowMemorySave(unittest.TestCase):

    def make(self, failures, entries=200, hard_every=1):
        ns, lines = load_launcher()
        self.calls = []
        self.notes = []
        self.log = Log(entries, hard_every)
        state = {"left": failures}

        def save(slotname, extra_info="", mutate_flag=False, include_screenshot=True):
            self.calls.append((slotname, len(self.log.log), mutate_flag))
            if state["left"]:
                state["left"] -= 1
                raise MemoryError()
            return "saved"

        loadsave = types.ModuleType("renpy.loadsave")
        loadsave.save = save
        exports = types.SimpleNamespace(save=save, notify=self.notes.append)
        self.renpy = types.SimpleNamespace(loadsave=loadsave, exports=exports,
                                           game=types.SimpleNamespace(log=self.log))
        self.assertTrue(ns["install_low_memory_save"](self.renpy))
        self.assertFalse(ns["install_low_memory_save"](self.renpy))  # once
        self.assertIs(exports.save, loadsave.save)  # renpy.save as well
        self.assertIsNot(loadsave.save, save)
        # pickles by reference (Ren'Py's reload backup)
        self.assertEqual((loadsave.save.__module__, loadsave.save.__qualname__), ("renpy.loadsave", "save"))
        return ns, lines

    def test_a_save_with_memory_is_upstream_save(self):
        _, lines = self.make(0)
        self.assertEqual(self.renpy.exports.save("1-1", "name"), "saved")
        self.assertEqual(self.calls, [("1-1", 200, False)])
        self.assertEqual(len(self.log.log), 200)
        self.assertIn("rollback log 200 entries", lines[0])

    def test_out_of_memory_once_trims_the_log_and_saves(self):
        ns, lines = self.make(1)
        self.assertEqual(self.renpy.exports.save("1-1", extra_info="name"), "saved")
        keep = ns["SAVE_RETRY_ROLLBACK"]
        self.assertEqual(self.calls, [("1-1", 200, False), ("1-1", keep, False)])
        self.assertEqual(self.log.rollback_limit, keep)  # one hard checkpoint per entry here
        self.assertEqual(self.notes, [])
        self.assertIn("dropped the %d oldest" % (200 - keep), lines[0])
        self.assertIn("second try", lines[1])

    def test_still_out_of_memory_goes_on_with_a_note(self):
        _, lines = self.make(2)
        self.assertIsNone(self.renpy.exports.save("1-1"))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.notes), 1)
        self.assertIn("out of memory", self.notes[0])
        self.assertIn("not saved", lines[-1])

    def test_autosave_keeps_upstream_handling(self):
        self.make(1)
        with self.assertRaises(MemoryError):
            self.renpy.loadsave.save("_auto", mutate_flag=True)
        with self.assertRaises(MemoryError):
            self.make(1)
            self.renpy.loadsave.save("_auto", "", True)
        self.assertEqual(len(self.log.log), 200)  # not trimmed

    def test_trim_keeps_the_hard_checkpoint_bookkeeping(self):
        ns, _ = load_launcher()
        log = Log(10, hard_every=2)  # 5 hard checkpoints
        log.rollback_block = 1
        self.assertEqual(ns["trim_rollback"](log, 4), 6)
        self.assertEqual(len(log.log), 4)
        # 3 hard checkpoints dropped: the block absorbs one, the limit two
        self.assertEqual((log.rollback_block, log.rollback_limit), (0, 3))
        self.assertEqual(ns["trim_rollback"](log, 0), 3)  # the current entry stays
        self.assertEqual(len(log.log), 1)


if __name__ == "__main__":
    unittest.main()
