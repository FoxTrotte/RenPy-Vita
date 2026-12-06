# RenPy-Vita perspective check (TEST_REPORT 7dt): a 16:9 game drawn with
# Ren'Py's 3D-stage camera (`perspective True`) while the window has bars,
# as on the Vita (960x544 for a 16:9 game: 2-pixel bars). The 7dh screen
# clip cropped such a layer away entirely: Twofold showed black behind its
# text. Run on either twin with TWIN_GAME=<a copy of this folder>, play
# (RENPY_VITA_SCREEN_CLIP=0 for upstream); logs "persp:" lines and quits.
define config.screen_width = 1280
define config.screen_height = 720
define config.has_autosave = False
define config.save_directory = "renpyvita-perspective-check"

image pc_bg = Solid("#3060c0")
image pc_box = Solid("#c03030", xysize=(400, 300))

init python:
    import os

    def persp_sample(tag):
        d = renpy.display.draw
        surf = d.screenshot(renpy.display.render.screen_render)
        sw, sh = surf.get_size()
        centre = tuple(surf.get_at((sw // 2, sh // 2)))[:4]
        corner = tuple(surf.get_at((sw // 10, sh // 10)))[:4]
        os.write(1, ("persp: %s: physical_box %r; centre %r (the box), corner %r (the background)\n" % (
            tag, d.physical_box, centre, corner)).encode("utf-8"))

label start:
    $ renpy.set_physical_size((960, 544))
    scene pc_bg
    show pc_box:
        align (0.5, 0.5)
    $ renpy.pause(1.0, hard=True)
    $ persp_sample("flat")
    camera:
        perspective True
    show pc_box:
        align (0.5, 0.5) zpos -200
    $ renpy.pause(1.0, hard=True)
    $ persp_sample("perspective camera, box at zpos -200")
    $ renpy.quit()

label main_menu:
    jump start
