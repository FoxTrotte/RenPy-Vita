# RenPy-Vita boot fixture for Ren'Py 7 (D-068, R7-3): tests/fixtures/boot_game
# with Python 2's clock. Synthetic; contains no game content.
#
# The smallest game that exercises a real start-up: the engine's own
# renpy/common scripts, a 1280x720 virtual screen scaled to the Vita's
# 960x544, an image built from displayables, text rendering (dialogue in the
# engine's default font) and an automatic quit, so an unattended device run
# ends by itself. No screens.rpy: dialogue uses the engine's built-in say
# fallback.

define config.screen_width = 1280
define config.screen_height = 720
define config.save_directory = "RenPyVitaBootFixture7"

image bg fixture = Solid("#20406a")
image card = Fixed(
    Solid("#e8a33d", xysize=(420, 260)),
    Text("RenPy-Vita", size=56, color="#20406a", xalign=0.5, yalign=0.5),
    xysize=(420, 260))

init python:
    import time as _boot_time

    def boot_mark(what):
        # One line in Ren'Py's own log.txt per milestone of the run.
        # Python 2 (Ren'Py 7) has no time.monotonic.
        clock = getattr(_boot_time, "monotonic", _boot_time.time)
        renpy.display.log.write("BOOT-FIXTURE: %s (t=%.2f)" % (what, clock()))

label start:
    $ boot_mark("label start reached")
    scene bg fixture
    show card at truecenter
    with dissolve
    $ boot_mark("scene shown")
    "Hello from RenPy-Vita. This line is drawn by the real Ren'Py engine.{w=3.0}{nw}"
    $ boot_mark("dialogue shown")
    $ renpy.quit()
