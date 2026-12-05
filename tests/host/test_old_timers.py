"""install_old_timers (runtime/python/vita_launcher.py, OLD TIMERS,
TEST_REPORT 7df), on Ren'Py 7.8.7's own Timer and TimerState (the pinned
renpy/display/behavior.py, executed on stand-ins): for a game made with 7.4.11
or older, a timer replaced before its first event takes the new delay, as in
7.4.11; for a newer game, 7.8.7's render start stays.

    PYTHONPATH=. python3 -m unittest tests.host.test_old_timers
"""

import os
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"
RENPY7_SRC = Path(os.environ.get("RENPYVITA_RENPY7_SRC", str(Path(__file__).resolve().parents[3] / "build-cpython" / "r7" / "renpy-src")))
BEHAVIOR = RENPY7_SRC / "renpy" / "display" / "behavior.py"


def load_timer():
    """TimerState and Timer from 7.8.7's behavior.py, on stand-ins."""
    text = BEHAVIOR.read_text("utf-8")
    start = text.index("class TimerState(")
    end = text.index("\nclass ", text.index("class Timer(renpy.display.layout.Null)") + 10)
    timeouts = []

    class Null(object):
        def __init__(self, **properties):
            pass

        def render(self, width, height, st, at):
            return "rendered"

    renpy = types.SimpleNamespace(
        python=types.SimpleNamespace(AlwaysRollback=object),
        display=types.SimpleNamespace(layout=types.SimpleNamespace(Null=Null),
                                      core=types.SimpleNamespace(TIMEEVENT=1)),
        config=types.SimpleNamespace(modal_blocks_timer=False, script_version=None),
        game=types.SimpleNamespace(interface=types.SimpleNamespace(timeout=timeouts.append)),
    )
    ns = {"renpy": renpy, "__name__": "behavior",
          "run": lambda action, *args, **kwargs: action}  # behavior.run
    exec(compile(text[start:end], str(BEHAVIOR), "exec"), ns)
    renpy.display.behavior = types.SimpleNamespace(Timer=ns["Timer"])
    return renpy, ns["Timer"]


@unittest.skipUnless(BEHAVIOR.exists(), "pinned Ren'Py 7 tree not found")
class TestOldTimers(unittest.TestCase):

    def run_minigame(self, script_version):
        """The pizza minigame's screen: timer game.eta, rendered once with
        the first eta, then the screen updated (eta raised) before any event;
        returns when the timer fires."""
        import sys
        renpy, Timer = load_timer()
        renpy.config.script_version = script_version
        ns = {"__name__": "vita_launcher_timer_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        saved = sys.modules.get("renpy")
        sys.modules["renpy"] = renpy
        try:
            self.assertTrue(ns["install_old_timers"](renpy))
            self.assertFalse(ns["install_old_timers"](renpy))
            first = Timer(7.5, action="return")
            self.assertEqual(first.render(100, 100, 0.0, 0.0), "rendered")
            second = Timer(19.3, action="return", replaces=first)
            ev = types.SimpleNamespace(type=0, modal=False)
            second.event(ev, 0, 0, 0.1)
            for st in (5.0, 7.6, 10.0, 19.0, 19.5):
                if second.event(ev, 0, 0, st) == "return" or second.state.next_event is None:
                    return st
            return None
        finally:
            if saved is None:
                sys.modules.pop("renpy", None)
            else:
                sys.modules["renpy"] = saved

    def test_a_game_made_with_7_3_5_gets_the_full_time(self):
        self.assertEqual(self.run_minigame((7, 3, 5)), 19.5)

    def test_a_game_made_with_7_5_keeps_7_8_7s_timers(self):
        self.assertEqual(self.run_minigame((7, 5, 0)), 7.6)


if __name__ == "__main__":
    unittest.main()
