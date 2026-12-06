# RenPy-Vita screen clip check (TEST_REPORT 7dh, 7dt): a 4:3 game with sprites
# past both edges; since 7dt the bars are painted black over them. Run on either twin with TWIN_GAME=<this folder>, play
# (RENPY_VITA_SCREEN_CLIP=0 for upstream); zz_clip_probe.rpy logs "clip:".
image redbox = Solid("#ff0000", xysize=(300, 200))
image bluebox = Solid("#0000ff", xysize=(300, 200))

label start:
    scene expression Solid("#00ff00")
    show redbox at Transform(xpos=-150, ypos=100)
    show bluebox at Transform(xpos=650, ypos=300)
    pause 30
    return

label main_menu:
    jump start
