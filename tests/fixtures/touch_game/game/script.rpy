# RenPy-Vita touch fixture. Synthetic; contains no game content.
#
# Checks that the Vita's front touchscreen reaches Ren'Py as a mouse
# (milestone 19, TEST_REPORT 7bq): a tap on "Tap me" runs a button action, a
# finger held on the orange box and moved drags it, and releasing it over
# the green square drops it there. Every event is written to Ren'Py's
# log.txt as a TOUCH-TEST line, which the RenPy-Vita log mirrors. No
# screens.rpy, so the game starts at label start. "RenPy-Vita menu" opens
# the Select overlay by touch; quit with "Quit" or the overlay.

define config.screen_width = 1920
define config.screen_height = 1080
define config.save_directory = "RenPyVitaTouchFixture"

init python:
    def touch_mark(what):
        renpy.display.log.write("TOUCH-TEST: %s" % (what,))

    def touch_dragged(drags, drop):
        d = drags[0]
        touch_mark("box dropped at (%d, %d) on %s" % (d.x, d.y, drop.drag_name if drop else "nothing"))
        return None

    def open_vita_overlay():
        # The same function the Select button runs (vita_launcher, D-051).
        import sys
        overlay = sys.modules.get("_renpyvita_overlay")
        if overlay is None:
            touch_mark("overlay module missing")
        else:
            touch_mark("overlay opened by touch")
            overlay.overlay_open()

    # Unattended self-test of the Select overlay (only when game/selftest.txt
    # exists): posts the events the Vita's controller produces - Select
    # through the overlay's own pad map, then d-pad down and Cross - and walks
    # Continue, Restart Current Game and Exit to RenPy-Vita menu.
    import os as _touch_os
    import sys as _touch_sys
    import time as _touch_time

    def _pad(name):
        import renpy.pygame as pygame
        overlay = _touch_sys.modules.get("_renpyvita_overlay")
        names = [name] + list(overlay.overlay_map_pad_event(name) if overlay else ())
        pygame.event.post(pygame.event.Event(renpy.display.core.EVENTNAME,
                                             {"eventnames": names, "controller": name, "up": False}))
        touch_mark("selftest posted %s -> %s" % (name, names))

    _SELFTEST_STEPS = [(3, "pad_back_press"), (12, "pad_a_press"),
                       (14, "pad_back_press"), (16, "pad_dpdown_press"), (17, "pad_a_press"),
                       (23, "pad_back_press"), (25, "pad_dpdown_press"), (26, "pad_dpdown_press"), (27, "pad_a_press")]

    def _selftest_tick():
        state = _touch_sys.modules.setdefault("_touch_selftest_state", type(_touch_sys)("_touch_selftest_state"))
        if not hasattr(state, "t0"):
            state.t0 = _touch_time.monotonic()
            state.step = 0
        elapsed = _touch_time.monotonic() - state.t0
        while state.step < len(_SELFTEST_STEPS) and elapsed >= _SELFTEST_STEPS[state.step][0]:
            _pad(_SELFTEST_STEPS[state.step][1])
            state.step += 1

    if renpy.loadable("selftest.txt"):
        config.periodic_callbacks.append(_selftest_tick)

    def touch_dropped(drop, drags):
        touch_mark("%s received %s" % (drop.drag_name, drags[0].drag_name))
        return None

screen touch_test():
    add Solid("#203040")
    text "RenPy-Vita touch test" xalign 0.5 ypos 40 size 64 color "#ffffff"
    text "Tap the button, drag the orange box onto the green square." xalign 0.5 ypos 130 size 36 color "#c8d4dc"

    textbutton "Tap me":
        xpos 160 ypos 420
        text_size 60
        background Solid("#2c3648")
        hover_background Solid("#e8a33d")
        padding (40, 24)
        action Function(touch_mark, "button tapped")

    draggroup:
        drag:
            drag_name "box"
            xpos 760 ypos 420
            dragged touch_dragged
            child Solid("#e8a33d", xysize=(220, 220))
        drag:
            drag_name "target"
            draggable False
            droppable True
            dropped touch_dropped
            xpos 1440 ypos 640
            child Solid("#2c8a4a", xysize=(320, 320))

    textbutton "RenPy-Vita menu":
        xpos 160 ypos 660
        text_size 48
        background Solid("#2c3648")
        hover_background Solid("#fad11d")
        padding (32, 18)
        action Function(open_vita_overlay)

    textbutton "Quit":
        xpos 160 ypos 900
        text_size 48
        background Solid("#5a2c2c")
        hover_background Solid("#e85a3d")
        padding (32, 18)
        action Quit(confirm=False)

label start:
    $ touch_mark("ready")
    call screen touch_test
    return
