# RenPy-Vita focus check (TEST_REPORT 7du): a menu built like Twofold's
# first-run setup. Each button dissolves on hover and unhover, and while one
# is hovered the others are insensitive. Driven once by a touchscreen tap and
# once by the d-pad. Upstream, without a mouse, the tap is lost (the hover
# dissolve swallows its release) and the d-pad cannot leave the first
# button. Run on either twin with TWIN_GAME=<a copy of this folder>, play
# (RENPY_VITA_FOCUS_FIX=0 for upstream); logs "focus:" lines and quits.
define config.screen_width = 800
define config.screen_height = 600
define config.has_autosave = False
define config.save_directory = "renpyvita-focus-check"

screen fc_menu():
    default h = -1
    vbox:
        xalign 0.5
        ypos 100
        spacing 20
        for i, label in enumerate(("One", "Two", "Three")):
            textbutton label:
                xysize (400, 80)
                background "#333"
                hover_background "#c03030"
                insensitive_background "#111"
                action [Return(i), SensitiveIf(h == i or h == -1)]
                hovered [SetScreenVariable("h", i), With(Dissolve(.15))]
                unhovered [SetScreenVariable("h", -1), With(Dissolve(.2))]

init python:
    import os, time

    fc = {"scenario": None, "t0": None, "done": set()}
    # The d-pad: down three times (top, middle, bottom), up once, then A.
    FC_PAD = [(1.0, "focus_down"), (2.0, "focus_down"), (3.0, "focus_down"), (4.0, "focus_up"), (5.0, "button_select")]

    def fc_log(msg):
        os.write(1, ("focus: " + msg + "\n").encode("utf-8"))

    def fc_mouse(kind, vpos):
        # As the Vita's SDL sends a touch: a move then a press, then a release,
        # flagged as touch; the pointer position follows the finger.
        import pygame_sdl2 as pg
        pos = tuple(int(v) for v in renpy.display.draw.untranslate_point(*vpos))
        renpy.test.testmouse.mouse_pos = vpos
        # SDL's pointer too (Ren'Py 7 refocuses at it after a restart); the
        # warp's own, untouched, move is dropped.
        pg.mouse.set_pos(pos)
        pg.event.get(pg.MOUSEMOTION)
        if kind == "down":
            pg.event.post(pg.event.Event(pg.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(0, 0, 0), touch=True, which=0))
            pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=pos, button=1, touch=True, which=0))
        else:
            pg.event.post(pg.event.Event(pg.MOUSEBUTTONUP, pos=pos, button=1, touch=True, which=0))

    def fc_tick():
        if renpy.get_screen("fc_menu") is None or fc["scenario"] is None:
            return
        if fc["t0"] is None:
            fc["t0"] = time.time()
        t = time.time() - fc["t0"]
        done = fc["done"]
        if fc["scenario"] == "touch":
            # A 0.1 s tap on the third button, where the layout put it.
            if t >= 1.0 and "down" not in done:
                done.add("down")
                f = max(renpy.display.focus.focus_list, key=lambda f: f.y)
                fc["tap"] = (int(f.x + f.w / 2), int(f.y + f.h / 2))
                fc_mouse("down", fc["tap"])
            elif t >= 1.1 and "up" not in done:
                done.add("up")
                fc_mouse("up", fc["tap"])
        else:
            for at, name in FC_PAD:
                if t >= at and name + str(at) not in done:
                    done.add(name + str(at))
                    renpy.queue_event(name)
                    break
        if t >= 8.0 and "timeout" not in done:
            done.add("timeout")
            renpy.end_interaction(-1)

    config.periodic_callbacks.append(fc_tick)

    def fc_run(scenario, expected):
        fc.update(scenario=scenario, t0=None, done=set())
        picked = renpy.call_screen("fc_menu")
        fc["scenario"] = None
        fc_log("%s: picked %r, expected %r: %s" % (scenario, picked, expected, "ok" if picked == expected else "FAIL"))

label start:
    $ fc_run("touch", 2)
    $ fc_run("pad", 1)
    $ renpy.quit()

label main_menu:
    jump start
