# -*- coding: utf-8 -*-
# RenPy-Vita: checks of the Ren'Py 7.8.7 engine under Python 2.7 (D-068,
# docs/RENPY7_PLAN.md). Python 2 twin of runtime/python/renpy_check.py.
# Executed as data, on the host twin by
# tests/device/renpy7_native/run_host_twin7.py and on the device by
# renpy7.bin; each function returns {"ok": bool, "lines": [...]}.
from __future__ import print_function


def run_engine_import(native):
    """R7-2: import the whole Ren'Py 7 engine.

    1. ``renpy.import_all()``, upstream's own entry point for importing the
       engine (renpy.bootstrap calls it), in upstream's order: native
       modules read attributes such as ``renpy.error`` at import time, so
       importing them alone and out of order fails for reasons the engine
       never meets (TEST_REPORT 7ad, 8.5.3). It also runs ``post_import()``.
    2. Every native module in `native` (the static inittab's list) is then
       imported by name, so one import_all() does not reach is still
       exercised, and each failure is reported on its own line.

    Nothing here opens SDL video or audio, GL or a game directory.
    """
    import sys
    import time
    import traceback

    lines = []
    result = {"ok": False, "lines": lines}

    import_all_ok = False
    t0 = time.time()
    try:
        import renpy
        renpy.import_all()
        import_all_ok = True
    except BaseException as exc:  # reported with its traceback
        lines.append("FAIL renpy.import_all(): %s: %s" % (type(exc).__name__, exc))
        for tb_line in traceback.format_exc().splitlines()[-24:]:
            lines.append("  " + tb_line)
    lines.append("renpy.import_all(): %s in %.2f s" % ("ok" if import_all_ok else "FAILED", time.time() - t0))

    failed = []
    for name in native:
        try:
            __import__(name)
            mod = sys.modules[name]
        except BaseException as exc:
            failed.append(name)
            lines.append("FAIL import %s: %s: %s" % (name, type(exc).__name__, exc))
            for tb_line in traceback.format_exc().splitlines()[-8:]:
                lines.append("  " + tb_line)
            continue
        where = getattr(mod, "__file__", None) or "built-in"
        lines.append("ok   %s (%s)" % (name, where))

    lines.append("native modules: %d of %d imported" % (len(native) - len(failed), len(native)))
    try:
        import renpy
        lines.append("Ren'Py %s (%s), Python %s" % (renpy.version_only, renpy.version_name,
                                                             sys.version.split()[0]))
    except BaseException:
        pass
    result["ok"] = import_all_ok and not failed
    return result


RENPY7_BASE = "app0:/r7"  # renpy.py and renpy/common of 7.8.7 (tools/stage_engine_data.py)
DATA = "ux0:data/RenPy-Vita"


def _launch_game(game, fixture_src=None):
    """Load app0:/vita_launcher.py as data and run the game in `game` with
    upstream start-up on the Ren'Py 7.8.7 engine (renpy7.zip, app0:/r7).
    With `fixture_src` the game is first copied there fresh; a user's game
    is used where it is. As renpy_check.py's _launch_game (Ren'Py 8)."""
    import time
    import traceback

    lines = []
    result = {"ok": False, "lines": lines}
    try:
        launcher = {"__name__": "vita_launcher"}
        with open("app0:/vita_launcher.py", "rb") as f:
            exec(compile(f.read(), "app0:/vita_launcher.py", "exec"), launcher)
        if launcher["is_vita_paths"]():
            launcher["install_vita_paths"]()
        if fixture_src is not None:
            t0 = time.time()
            launcher["remove_tree"](game)
            launcher["copy_tree"](fixture_src, game)
            lines.append("fixture copied to %s in %.2f s" % (game, time.time() - t0))
        booted = launcher["boot_game"](RENPY7_BASE, game, DATA, fixture=fixture_src is not None)
        lines.extend(booted["lines"])
        for mark in booted.get("marks", []):
            lines.append("mark: " + mark)
        result["ok"] = booted["ok"]
        if booted.get("reason"):
            result["reason"] = booted["reason"]
    except BaseException as exc:  # reported with its traceback
        lines.append("FAIL %s: %s" % (type(exc).__name__, exc))
        for tb_line in traceback.format_exc().splitlines()[-24:]:
            lines.append("  " + tb_line)
    return result


def run_boot_fixture():
    """R7-3: the Ren'Py 7 boot fixture (tests/fixtures/boot_game7: a scene,
    a dissolve, a line of dialogue, then it quits by itself), copied fresh
    from app0:/r7/fixture to ux0:data/RenPy-Vita/r7fixture (outside the
    games folder, so it never appears in the picker's list), then booted.
    One game per process: upstream's import_all() is not idempotent
    (D-038)."""
    return _launch_game(DATA + "/r7fixture/boot_game7", RENPY7_BASE + "/fixture/boot_game7")


def run_game(game_base):
    """R7-3: the Ren'Py 7 game the picker chose, in place; saves go to
    ux0:data/RenPy-Vita/saves (D-039)."""
    try:
        text = basestring  # noqa: F821 - Python 2
    except NameError:
        text = str
    if not isinstance(game_base, text) or not game_base:
        return {"ok": False, "lines": ["FAIL run_game() needs the game's base folder"]}
    return _launch_game(game_base)
