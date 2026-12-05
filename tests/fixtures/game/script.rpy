# Synthetic Ren'Py fixture for RenPy-Vita. Contains no game content.
#
# This file is compiled by the *pinned upstream parser* into
# assets/generated/fixture_game.rpyc (tools/gen_real_rpyc_fixture.py), so the
# device test loads genuine compiler output rather than a hand-built pickle.
# It deliberately uses only statements the runtime is expected to support
# first: label, scene, show, say, menu, jump and return.

label start:
    scene bg room
    show eileen happy
    "Hello from the fixture."
    menu:
        "Continue?":
            jump next
        "Stop.":
            return

label next:
    return
