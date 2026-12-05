# RenPy-Vita text input fixture. Synthetic; contains no game content.
#
# Checks Ren'Py text input on the Vita (milestone 20, TEST_REPORT 7bt, 7bx):
# over renpy.input a hint "Press (Triangle) to open the keyboard" shows in
# the top right corner; Triangle opens the system keyboard pre-filled with
# the default ("Bob"); its text replaces the input's, cut to the input's
# length (12); Cross submits. Results go to Ren'Py's log.txt as INPUT-TEST
# lines. With game/selftest.txt the game checks that the hint is still up
# after 4 seconds (it went away after half a second, TEST_REPORT 7db),
# presses Triangle, then Cross itself (unattended runs).

define config.screen_width = 1920
define config.screen_height = 1080
define config.save_directory = "RenPyVitaInputFixture"

init python:
    import sys as _input_sys
    import time as _input_time

    def input_mark(what):
        renpy.display.log.write("INPUT-TEST: %s" % (what,))

    def _input_pad(name):
        overlay = _input_sys.modules.get("_renpyvita_overlay")
        if name == "check_hint":
            active = overlay.keyboard_input_active() if overlay else None
            input_mark("hint shown after 4 s: %r" % (active,))
            return
        try:
            import renpy.pygame as pygame
        except ImportError:  # Ren'Py 7
            import pygame_sdl2 as pygame
        names = [name] + list(overlay.overlay_map_pad_event(name) if overlay else ())
        pygame.event.post(pygame.event.Event(renpy.display.core.EVENTNAME,
                                             {"eventnames": names, "controller": name, "up": False}))
        input_mark("selftest posted %s -> %s" % (name, names))

    _INPUT_STEPS = [(4, "check_hint"), (5, "pad_y_press"), (11, "pad_a_press")]

    def _input_selftest_tick():
        # Kept on the sys module (outside the store, so no rollback); a
        # dict, which Ren'Py 7 (Python 2) and 8 both make the same way.
        state = _input_sys.__dict__.setdefault("_input_selftest_state", {})
        if "t0" not in state:
            state["t0"] = _input_time.time()
            state["step"] = 0
        while state["step"] < len(_INPUT_STEPS) and _input_time.time() - state["t0"] >= _INPUT_STEPS[state["step"]][0]:
            _input_pad(_INPUT_STEPS[state["step"]][1])
            state["step"] += 1

    if renpy.loadable("selftest.txt"):
        config.periodic_callbacks.append(_input_selftest_tick)

label start:
    $ input_mark("ready")
    $ player = renpy.input("What is your name?", default="Bob", length=12)
    $ input_mark("name=%r" % (player,))
    "Hello, [player]!{w=3.0}{nw}"
    $ input_mark("done")
    $ renpy.quit()
