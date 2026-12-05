# RenPy-Vita canvas fixture (D-067, TEST_REPORT 7cj). Synthetic; contains no
# game content.
#
# A creator-defined displayable draws on Render.canvas() at 1920x1080, as a
# drawing game's paper does: a grid of 10-pixel lines, a filled circle and a
# diagonal. With half-size images on (the default for a 1920x1080 game on the
# Vita), native patch 0008 uploads the canvas at 960x540 and draws it at its
# full layout size. The game logs "CANVAS-TEST: ready", keeps the picture on
# screen for 6 s (capture the Vita3K window then: Ren'Py's own screenshot
# reads back black there), saves canvas-half.png or canvas-full.png in its
# save folder (ux0:data/RenPy-Vita/images-full-size.txt turns half size off),
# writes CANVAS-TEST lines to Ren'Py's log and quits. compare_screens.py
# then checks that the half-size canvas lands where the full-size one does.

define config.screen_width = 1920
define config.screen_height = 1080
define config.save_directory = "RenPyVitaCanvasFixture"

init python:
    import os as _canvas_os

    def canvas_mark(what):
        renpy.display.log.write("CANVAS-TEST: %s" % (what,))

    class CanvasTest(renpy.Displayable):
        """Draws the same picture every frame, redrawing it as a drawing game
        does after each stroke."""

        def __init__(self, **properties):
            super(CanvasTest, self).__init__(**properties)
            self.frames = 0

        def render(self, width, height, st, at):
            r = renpy.Render(1920, 1080)
            c = r.canvas()
            c.rect("#ede6e6", (0, 0, 1920, 1080))
            for x in range(120, 1920, 240):
                c.line("#0f0f0d", (x, 0), (x, 1079), 10)
            for y in range(108, 1080, 216):
                c.line("#0f0f0d", (0, y), (1919, y), 10)
            c.circle("#c03030", (960, 540), 200)
            c.line("#3040c0", (100, 100), (1800, 1000), 10)
            self.frames += 1
            renpy.redraw(self, 0)
            return r

label start:
    python:
        import renpy.display.render as _canvas_render
        _canvas_mode = "half" if getattr(_canvas_render, "_renpyvita_canvas_half", False) else "full"
        _canvas_test = CanvasTest()
        canvas_mark("mode %s, screen pixels per game pixel %.3f" % (
            _canvas_mode, getattr(renpy.display.draw, "draw_per_virt", 0.0)))
    show expression _canvas_test as canvas_test
    $ renpy.pause(0.5, hard=True)
    $ canvas_mark("ready: the canvas stays on screen for 6 s (window capture)")
    $ renpy.pause(6.0, hard=True)
    python:
        _canvas_path = _canvas_os.path.join(config.savedir, "canvas-%s.png" % _canvas_mode)
        renpy.screenshot(_canvas_path)
        canvas_mark("%d frames drawn; screenshot %s: %s" % (
            _canvas_test.frames, _canvas_path, _canvas_os.path.exists(_canvas_path)))
        canvas_mark("done")
    $ renpy.quit()
