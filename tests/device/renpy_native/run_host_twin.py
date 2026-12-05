"""Run a renpy_check.py function on the host twin, as the Vita app does.

    host-python/bin/python3.12 -S tests/device/renpy_native/run_host_twin.py \
        <host-twin/site> <function>

<function> is a renpy_check.py function, or run_game: the picker's launch
path on a copy of the boot fixture under emulated device paths.

renpy_check.py is executed as data in __main__'s namespace, exactly like
pyhost_exec_check_script() on the device; the function's "lines" are printed
with the same "engine:" prefix the device log uses.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def ensure_base(build, base):
    """Same layout as the device: <base>/renpy.py + <base>/renpy/common from
    the pinned tree (build_host_twin.sh recreates the twin folder empty)."""
    import shutil
    if not os.path.isdir(os.path.join(base, "renpy", "common")):
        os.makedirs(os.path.join(base, "renpy"), exist_ok=True)
        shutil.copytree(os.path.join(build, "renpy-src", "renpy", "common"),
                        os.path.join(base, "renpy", "common"))
        shutil.copy(os.path.join(build, "renpy-src", "renpy.py"), base)

site, func = sys.argv[1], sys.argv[2]
sys.path.insert(0, site)

# Emulate the Vita's posix module: attributes its newlib build lacks are
# removed so stdlib code takes the same branches it takes on the device.
# Extend this list only from device evidence (a log line naming the gap).
VITA_MISSING_OS = (
    "waitpid",   # TEST_REPORT 7ad: subprocess.py line 106 on device
)
for _name in VITA_MISSING_OS:
    if hasattr(os, _name):
        delattr(os, _name)

# On the host the native modules are .so files inside the package tree.
import json
_ext = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(site))),
                                   "renpy-native", "extensions.json")))
NATIVE = [m["name"] for m in _ext["modules"]
          if m["name"] not in ("renpy.tfd", "renpy.gl2.assimp")]
src = open(os.path.join(REPO, "runtime", "python", "renpy_check.py")).read()
ns = {"__name__": "__main__"}
exec(compile(src, "renpy_check.py", "exec"), ns)
if func == "run_engine_import":
    result = ns[func](NATIVE)
elif func == "run_gl_bridge":
    # Host: desktop GL via the host SDL; the device path is VitaGL.
    ns["run_engine_import"](NATIVE)
    result = ns[func](shaders_path=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(site))),
        "renpy-src", "renpy", "common", "_shaders.rpym"), frames_per_color=5)
elif func == "play":
    ensure_base(os.path.dirname(os.path.dirname(os.path.abspath(site))),
                os.path.join(os.path.dirname(os.path.abspath(site)), "base"))
    # A real game folder, in place, with the device's launcher settings
    # (texture cap, image cache, mipmaps): TWIN_GAME=<base dir>.
    build = os.path.dirname(os.path.dirname(os.path.abspath(site)))
    twin = os.path.dirname(os.path.abspath(site))
    base = os.path.join(twin, "base")
    lns = {"__name__": "vita_launcher"}
    exec(compile(open(os.path.join(REPO, "runtime", "python", "vita_launcher.py")).read(),
                 "vita_launcher.py", "exec"), lns)
    if os.environ.get("TWIN_FAKE_IME"):
        # Stand-in for the Vita keyboard (pyhost.c ime_open/ime_poll): "types"
        # TWIN_FAKE_IME and presses OK after a few polls (TEST_REPORT 7bt).
        import types
        fake = types.ModuleType("_renpyvita")
        state = {"polls": 0, "open": False}
        # Straight to fd 1: Ren'Py redirects sys.stdout into its log, which the
        # launcher mirrors back through _renpyvita.log (a print() would loop).
        fake.log = lambda msg: os.write(1, ("engine: " + msg + "\n").encode("utf-8", "replace"))
        fake.heartbeat = lambda: None

        def ime_open(title, text, max_length):
            state.update(open=True, polls=0)
            fake.log("fake ime opened title=%r text=%r max=%d" % (
                title.decode("utf-16-le"), text.decode("utf-16-le"), max_length))
            return True

        def ime_poll():
            state["polls"] += 1
            if state["polls"] < 5:
                return None
            state["open"] = False
            return (True, os.environ["TWIN_FAKE_IME"].encode("utf-16-le"))

        fake.ime_open, fake.ime_poll = ime_open, ime_poll
        sys.modules["_renpyvita"] = fake
    result = lns["boot_game"](base, os.environ["TWIN_GAME"], os.path.join(twin, "data"))
elif func in ("boot_game", "compile_modules"):
    # Same layout as the device: <base>/renpy.py + <base>/renpy/common from
    # the pinned tree, and a fresh copy of the fixture game.
    import shutil
    build = os.path.dirname(os.path.dirname(os.path.abspath(site)))
    twin = os.path.dirname(os.path.abspath(site))
    base = os.path.join(twin, "base")
    ensure_base(build, base)
    fixture = "boot_game" if func == "boot_game" else "compile_modules"
    game = os.path.join(twin, "games", fixture)
    if os.environ.get("TWIN_KEEP_GAME") != "1" or not os.path.isdir(game):
        shutil.rmtree(game, ignore_errors=True)
        shutil.copytree(os.path.join(REPO, "tests", "fixtures", fixture), game)
    # Note: never run run_engine_import/run_gl_bridge before this in the
    # same process. Upstream renpy.import_all() is not idempotent (its second
    # call tries to pickle the Backup object post_import() copied into
    # renpy.exports), and bootstrap() calls it itself. D-038.
    lns = {"__name__": "vita_launcher"}
    exec(compile(open(os.path.join(REPO, "runtime", "python", "vita_launcher.py")).read(),
                 "vita_launcher.py", "exec"), lns)
    result = lns["boot_game"](base, game, os.path.join(twin, "data"), fixture=(fixture == "boot_game"))
    for m in result.get("marks", []):
        print("engine: mark:", m)
elif func in ("run_boot_fixture", "run_game"):
    # Emulate the device's path model: a sandbox whose sub-directories are
    # literally named "app0:" (the VPK contents) and "ux0:data" (writable),
    # entered as cwd, with the launcher's device-path rules installed. Then
    # run the exact device entry point.
    import shutil
    build = os.path.dirname(os.path.dirname(os.path.abspath(site)))
    root = os.path.join(os.path.dirname(os.path.abspath(site)), "vita-root")
    shutil.rmtree(root, ignore_errors=True)
    app0 = os.path.join(root, "app0:")
    shutil.copytree(os.path.join(build, "engine-data"), app0)
    shutil.copy(os.path.join(REPO, "runtime", "python", "vita_launcher.py"), app0)
    os.makedirs(os.path.join(root, "ux0:data", "RenPy-Vita"))
    os.chdir(root)
    lns = {"__name__": "vita_launcher"}
    exec(compile(open("app0:/vita_launcher.py").read(), "vita_launcher.py", "exec"), lns)
    lns["install_vita_paths"]()
    if func == "run_boot_fixture":
        result = ns["run_boot_fixture"]()
    else:
        # A "user's game" as the picker hands it over: copied by the user
        # (here: the boot fixture, under a folder name with a space), run in
        # place through renpy_check.run_game().
        user_game = "ux0:data/RenPy-Vita/games/Boot Fixture"
        shutil.copytree(os.path.join(REPO, "tests", "fixtures", "boot_game"), user_game)
        result = ns["run_game"](user_game)
        result["lines"].append("game folder after the run: %s" % sorted(os.listdir(user_game)))
elif func == "run_python":
    # A host test's script, after the engine is imported as on the device
    # (TWIN_PYTHON=<file>; it sets ``result`` like the functions above).
    # Used by tests/host/test_render_canvas_half.py (D-067).
    imported = ns["run_engine_import"](NATIVE)
    if not imported.get("ok"):
        result = imported
    else:
        tns = {"__name__": "__twin_test__"}
        exec(compile(open(os.environ["TWIN_PYTHON"]).read(), os.environ["TWIN_PYTHON"], "exec"), tns)
        result = tns["result"]
else:
    result = ns[func]()
for line in result.get("lines", []):
    print("engine:", line)
print("engine: RESULT:", "PASS" if result.get("ok") else "FAIL")
sys.exit(0 if result.get("ok") else 1)
