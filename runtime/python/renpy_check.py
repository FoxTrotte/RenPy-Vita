"""Whitelisted unpickling of compiled-script payloads (device check script).

This file is shipped in the VPK as ``app0:/renpy_check.py`` and executed by
``runtime/python/pyhost.c`` in a private namespace. It is deliberately *not*
on ``sys.path``, so it is never importable as a module: the C side reads it
as data and calls ``run()`` explicitly.

Why a separate file
    Keeping the check in Python means the host test suite executes exactly
    the same source the console runs, instead of a copy of a C string.

Security model (docs/DECISIONS.md D-016)
    Compiled Ren'Py scripts are pickles. A pickle can name any global, and
    ``pickle`` will import and call it. Game files are untrusted, so this
    unpickler resolves only:

    * ``renpy`` and any ``renpy.*`` name - the engine's own classes, which
      is what a compiled script legitimately references;
    * an explicit allowlist of inert constructors that real upstream scripts
      do reference (``builtins.list`` for ``collections.defaultdict(list)``,
      container types, and the ``datetime`` constructors upstream's own
      unpickler special-cases in ``renpy/compat/pickle.py``).

    Everything else is refused with ``pickle.UnpicklingError``, which means
    a crafted ``.rpyc`` cannot reach ``os``, ``subprocess``, ``builtins.eval``
    or any third-party module. The set is expanded only when the validation
    corpus shows a real script needs a name, and every addition gets a test.

``run()`` returns a plain dict of JSON-ish values; the C side logs them and
decides PASS/FAIL. No game data is executed and nothing is written to disk.
"""

from __future__ import annotations

import io
import pickle

# Prefix rule: "renpy" itself and "renpy.<anything>".
_ALLOWED_PREFIXES = ("renpy",)

# Exact (module, name) pairs for inert, non-code-executing constructors.
_ALLOWED_NAMES = frozenset(
    {
        # Container/type constructors seen in real scripts, e.g.
        # collections.defaultdict(list) pickles "builtins.list" as its
        # default factory (docs/RPYC_VALIDATION.md example).
        ("builtins", "list"),
        ("builtins", "dict"),
        ("builtins", "set"),
        ("builtins", "frozenset"),
        ("builtins", "tuple"),
        ("builtins", "bytearray"),
        ("builtins", "bytes"),
        ("builtins", "str"),
        ("builtins", "int"),
        ("builtins", "float"),
        ("builtins", "complex"),
        ("builtins", "bool"),
        ("builtins", "object"),
        ("builtins", "range"),
        ("builtins", "slice"),
        ("collections", "defaultdict"),
        ("collections", "OrderedDict"),
        ("collections", "deque"),
        ("collections", "Counter"),
        # Upstream's own unpickler rewrites these in renpy/compat/pickle.py.
        ("datetime", "date"),
        ("datetime", "time"),
        ("datetime", "datetime"),
        ("datetime", "timedelta"),
        ("datetime", "timezone"),
    }
)

# The script version the pinned baseline writes (renpy/__init__.py).
EXPECTED_SCRIPT_VERSION = 5003000


class RestrictedUnpickler(pickle.Unpickler):
    """A pickle.Unpickler that can only resolve engine and inert names."""

    def find_class(self, module, name):
        if not _is_allowed(module, name):
            raise pickle.UnpicklingError(
                "blocked global %s.%s" % (module, name)
            )

        return super().find_class(module, name)


def _is_allowed(module, name):
    """The one policy both unpicklers use (phase 11 and phase 12)."""

    if (module, name) in _ALLOWED_NAMES:
        return True
    for prefix in _ALLOWED_PREFIXES:
        if module == prefix or module.startswith(prefix + "."):
            return True
    return False


def _load(data):
    return RestrictedUnpickler(io.BytesIO(data)).load()


def _read_script_slot(raw):
    """Return a decompressed script slot from a whole ``.rpyc``, via upstream.

    ``renpy.script.Script.read_rpyc_data`` is upstream's own container parser
    (the same code ``Script.load_file`` uses). ``Script.__init__`` needs
    ``renpy.game`` and ``renpy.config``, i.e. a running engine, but
    ``read_rpyc_data`` never touches ``self``; calling it unbound keeps this
    check to the parser alone instead of faking engine state.
    """

    import renpy.script

    for slot in (2, 1):
        try:
            data = renpy.script.Script.read_rpyc_data(None, io.BytesIO(raw), slot)
        except Exception:
            data = None
        if data:
            return slot, data

    raise ValueError("no readable script slot")


def _load_script(data):
    """Unpickle a script slot with upstream's Unpickler plus the whitelist.

    ``renpy.compat.pickle.Unpickler`` is what the engine itself uses: it
    rewrites ``datetime`` and ``_ast`` names for old scripts. Subclassing it
    keeps that behaviour while replacing the unrestricted ``super()`` lookup
    with the same policy phase 11 uses.
    """

    from renpy.compat.pickle import Unpickler as RenpyUnpickler

    class ScriptUnpickler(RenpyUnpickler):
        def find_class(self, module, name):
            if not _is_allowed(module, name):
                raise pickle.UnpicklingError(
                    "blocked global %s.%s" % (module, name)
                )
            return super().find_class(module, name)

    return ScriptUnpickler(
        io.BytesIO(data),
        fix_imports=True,
        encoding="utf-8",
        errors="surrogateescape",
    ).load()


def run_script(raw_ast, raw_hostile):
    """Parse real ``.rpyc`` containers with upstream ``renpy.script``.

    ``raw_ast`` and ``raw_hostile`` are whole file contents read by the C
    side. The first must parse and unpickle into ``renpy.ast.Say``/``Menu``;
    the second must be refused by the whitelist. Nothing is executed and no
    engine state is created.
    """

    result = {
        "ok": False,
        "script_version": None,
        "format": "",
        "slot": None,
        "data_version": None,
        "statement_count": 0,
        "statement_types": "",
        "hostile_rejected": False,
        "error": "",
        "hostile_error": "",
    }

    ast_ok = False

    try:
        # renpy.object must be imported before renpy.ast: renpy/parameter.py
        # subclasses renpy.object.Object while its module body executes, and
        # renpy/ast.py imports parameter. (Found on device in TEST_REPORT 7z.)
        import renpy.object
        import renpy.ast
        import renpy.script

        result["script_version"] = renpy.script.script_version
        result["format"] = (
            "rpyc2"
            if raw_ast[: len(renpy.script.RPYC2_HEADER)] == renpy.script.RPYC2_HEADER
            else "legacy"
        )

        slot, payload = _read_script_slot(raw_ast)
        result["slot"] = slot

        data, statements = _load_script(payload)
        result["data_version"] = data.get("version")
        result["statement_count"] = len(statements)
        result["statement_types"] = ",".join(type(s).__name__ for s in statements)
        ast_ok = (
            result["data_version"] == EXPECTED_SCRIPT_VERSION
            and len(statements) == 2
            and type(statements[0]) is renpy.ast.Say
            and type(statements[1]) is renpy.ast.Menu
        )
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        result["error"] = "%s: %s" % (type(exc).__name__, exc)

    try:
        _, hostile_payload = _read_script_slot(raw_hostile)
    except Exception as exc:  # noqa: BLE001 - a broken fixture is not a pass
        result["hostile_error"] = "unreadable container: %s: %s" % (
            type(exc).__name__,
            exc,
        )
        return result

    try:
        _load_script(hostile_payload)
        result["hostile_error"] = "payload was ACCEPTED"
    except pickle.UnpicklingError as exc:
        result["hostile_rejected"] = True
        result["hostile_error"] = str(exc)
    except Exception as exc:  # noqa: BLE001 - not proof the whitelist worked
        result["hostile_error"] = "unexpected %s: %s" % (type(exc).__name__, exc)

    result["ok"] = ast_ok and result["hostile_rejected"]
    return result


def run(payload, hostile):
    """Load the synthetic script payload and refuse the hostile one.

    ``payload`` is a decompressed slot from a valid ``.rpyc`` that references
    ``renpy.ast.Say`` and ``renpy.ast.Menu``. ``hostile`` is a payload that
    would call ``os.system()`` if unpickled without the whitelist.
    """

    import renpy.ast

    result = {
        "ast_ok": False,
        "ast_version": None,
        "ast_types": "",
        "hostile_rejected": False,
        "error": "",
    }

    try:
        data, statements = _load(payload)
        result["ast_version"] = data.get("version")
        result["ast_types"] = ",".join(type(s).__name__ for s in statements)
        result["ast_ok"] = (
            result["ast_version"] == EXPECTED_SCRIPT_VERSION
            and len(statements) == 2
            and type(statements[0]) is renpy.ast.Say
            and type(statements[1]) is renpy.ast.Menu
        )
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        result["error"] = "%s: %s" % (type(exc).__name__, exc)

    try:
        _load(hostile)
    except Exception:  # noqa: BLE001 - refusal is the expected outcome
        result["hostile_rejected"] = True

    return result


def run_game_script(payload, slot):
    """Inspect a script slot compiled by the pinned upstream parser.

    ``payload`` is the decompressed slot from
    ``assets/generated/fixture_game.rpyc``, which
    ``tools/gen_real_rpyc_fixture.py`` compiles from
    ``tests/fixtures/game/script.rpy``. A container that merely unpickles is
    not enough: the tree must still describe the source that was compiled.

    ``slot`` is 1 (raw statements) or 2 (after upstream's static transforms,
    which wrap dialogue in ``TranslateSay``). Both must produce the same
    labels, dialogue and menu; the difference in node types is itself checked.
    """

    import renpy.object  # must precede renpy.ast (see run_script)
    import renpy.ast

    result = {
        "ok": False,
        "slot": slot,
        "version": None,
        "statement_count": 0,
        "top_types": "",
        "labels": "",
        "start_types": "",
        "say_text": "",
        "menu_items": 0,
        "menu_captions": "",
        "jump_target": "",
        "error": "",
    }

    try:
        data, statements = _load_script(payload)
        result["version"] = data.get("version") if isinstance(data, dict) else None
        result["statement_count"] = len(statements)
        result["top_types"] = ",".join(type(s).__name__ for s in statements)

        labels = [s for s in statements if isinstance(s, renpy.ast.Label)]
        result["labels"] = ",".join(str(s.name) for s in labels)

        start = next((s for s in labels if s.name == "start"), None)
        if start is not None:
            block = list(start.block)
            result["start_types"] = ",".join(type(s).__name__ for s in block)

            say = next((s for s in block if isinstance(s, renpy.ast.Say)), None)
            if say is not None:
                result["say_text"] = say.what

            menu = next((s for s in block if isinstance(s, renpy.ast.Menu)), None)
            if menu is not None:
                result["menu_items"] = len(menu.items)
                result["menu_captions"] = "|".join(
                    str(item[0]) for item in menu.items
                )
                for _caption, _condition, item_block in menu.items:
                    jump = next(
                        (s for s in item_block if isinstance(s, renpy.ast.Jump)),
                        None,
                    )
                    if jump is not None:
                        result["jump_target"] = jump.target
                        break

        transformed = "TranslateSay" in result["start_types"]
        if slot == 2:
            expected_transform = transformed
        else:
            expected_transform = not transformed

        result["ok"] = (
            result["version"] == EXPECTED_SCRIPT_VERSION
            and result["labels"] == "start,next"
            and result["say_text"] == "Hello from the fixture."
            and result["menu_items"] == 2
            and result["menu_captions"] == "Continue?|Stop."
            and result["jump_target"] == "next"
            and expected_transform
        )
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        result["error"] = "%s: %s" % (type(exc).__name__, exc)

    return result


def run_engine_import(native=None):
    """Phase 14: import the complete upstream engine on the device.

    1. ``renpy.import_all()`` - upstream's own "import the whole engine"
       entry point used by ``renpy.bootstrap`` - runs first, in upstream's
       order (native modules such as renpy.text.ftfont read attributes like
       ``renpy.error`` at import time, so importing them alone and out of
       order fails for reasons that never occur in the engine; first device
       run, TEST_REPORT 7ad). It also runs ``post_import()`` and creates
       ``store``.
    2. Every statically linked native module is then imported (most are
       already loaded by step 1), so a module import_all() does not reach is
       still exercised, and each failure is reported separately.

    Nothing here touches SDL video, GL or a game directory. The result is a
    dict with ``ok`` and ``lines`` (log lines, in order) so the C side can log
    every failure rather than the first one.
    """

    import sys
    import time
    import traceback

    lines = []
    result = {"ok": False, "lines": lines}

    import_all_ok = False
    t0 = time.monotonic()
    try:
        import renpy

        renpy.import_all()
        import_all_ok = True
    except BaseException as exc:  # noqa: BLE001 - reported with traceback
        lines.append("FAIL renpy.import_all(): %s: %s" % (type(exc).__name__, exc))
        for tb_line in traceback.format_exc().splitlines()[-24:]:
            lines.append("  " + tb_line)
    lines.append("renpy.import_all(): %s in %.2f s" % (
        "ok" if import_all_ok else "FAILED", time.monotonic() - t0))

    if native is None:
        # On the device the native modules are inittab builtins.
        native = [
            name for name in sys.builtin_module_names
            if name.startswith("renpy.") or name == "_renpy"
        ]
    native = sorted(native)
    preloaded = [name for name in native if name in sys.modules]
    failed = []
    t0 = time.monotonic()
    for name in native:
        if name in sys.modules:
            continue
        try:
            __import__(name)
        except BaseException as exc:  # noqa: BLE001 - reported per module
            failed.append(name)
            lines.append("FAIL import %s: %s: %s" % (name, type(exc).__name__, exc))
            continue
        lines.append("imported %s (not loaded by import_all)" % name)
    lines.append(
        "native modules: %d/%d loaded (%d by import_all), %.2f s for the rest"
        % (len(native) - len(failed), len(native), len(preloaded),
           time.monotonic() - t0)
    )

    if import_all_ok:
        store = sys.modules.get("store")
        renpy_modules = [m for m in sys.modules if m == "renpy" or m.startswith("renpy.")]
        lines.append("sys.modules: %d total, %d renpy.*; store names: %d" % (
            len(sys.modules), len(renpy_modules),
            len(vars(store)) if store is not None else -1))
        lines.append("renpy.version: %s" % getattr(renpy, "version", "?"))

    result["ok"] = (not failed) and import_all_ok and ("store" in sys.modules)
    return result


# Shader part combinations phase 15 compiles: the sets upstream itself asks
# for when drawing images, solids, text, transitions and common transforms
# (renpy/display/*.py, renpy/text/text.py add_shader() call sites).
GL_BRIDGE_SHADER_SETS = (
    ("renpy.geometry",),
    ("renpy.texture",),
    ("renpy.solid",),
    ("renpy.texture", "renpy.alpha"),
    ("renpy.texture", "renpy.matrixcolor"),
    ("renpy.texture", "renpy.matrixcolor", "renpy.alpha"),
    ("renpy.dissolve",),
    ("renpy.imagedissolve",),
    ("renpy.ftl",),
    ("renpy.blur",),
    ("renpy.alpha_mask",),
    ("renpy.mask",),
)

GL_COLOR_BUFFER_BIT = 0x4000
GL_VENDOR = 0x1F00
GL_RENDERER = 0x1F01
GL_VERSION = 0x1F02
GL_SHADING_LANGUAGE_VERSION = 0x8B8C


def _shader_module_source(text):
    """Return the code of the first ``init python:`` block of an .rpym file.

    renpy/common/_shaders.rpym is upstream engine code (not game code) that
    registers the built-in shader parts. Until renpy/common ships and the
    script loader runs (milestone 16), phase 15 runs that one block as-is.
    """

    lines = text.lstrip("\ufeff").splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == "init python:")
    body = []
    for line in lines[start + 1:]:
        if line and not line[0].isspace():
            break
        body.append(line)

    # Like Ren'Py's own python blocks: remove the indentation of the block's
    # first statement. (textwrap.dedent would use the smallest indentation
    # anywhere, including inside the GLSL triple-quoted strings.)
    first = next(l for l in body if l.strip())
    indent = first[: len(first) - len(first.lstrip())]
    out = []
    for line in body:
        if line.startswith(indent):
            out.append(line[len(indent):])
        else:
            out.append(line.lstrip())  # blank, or inside a string literal
    return "\n".join(out)


def run_gl_bridge(shaders_path="app0:/assets/_shaders.rpym", frames_per_color=30):
    """Phase 15: Ren'Py's own display layer gets a GL context from VitaGL.

    1. renpy.pygame.display opens a window with the same GL attributes
       GL2Draw.select_gl_attributes(gles=True) requests; the SDL GL bridge
       (renderer/vitagl/sdl_gl_bridge.c) serves the context from VitaGL.
    2. renpy.uguu.gl.load() resolves Ren'Py's GL entry points through
       SDL_GL_GetProcAddress -> vglGetProcAddress, checked against upstream's
       own required_functions list.
    3. Three full-screen colours (red, green, blue) are cleared and swapped
       through Ren'Py's flip(), visible on the console.
    4. Upstream's built-in shader parts are registered and every combination
       in GL_BRIDGE_SHADER_SETS is generated by upstream ShaderCache and
       compiled + linked by upstream gl2shader.Program on VitaGL.
    """

    import sys
    import time
    import traceback

    lines = []
    result = {"ok": False, "lines": lines}
    window_ok = frames_ok = shaders_ok = False
    missing = ["(not checked)"]

    try:
        import renpy

        if "store" not in sys.modules:
            renpy.import_all()

        import renpy.pygame as pygame
        import renpy.uguu.gl
        import renpy.uguu.uguu as gl
        import renpy.gl2.gl2functions
        import renpy.gl2.gl2shadercache as shadercache

        # 1. Window and context.
        pygame.display.init()
        pygame.display.gl_reset_attributes()
        for attr in (pygame.GL_RED_SIZE, pygame.GL_GREEN_SIZE,
                     pygame.GL_BLUE_SIZE, pygame.GL_ALPHA_SIZE):
            pygame.display.gl_set_attribute(attr, 8)
        pygame.display.gl_set_attribute(pygame.GL_SWAP_CONTROL, 1)
        pygame.display.hint("SDL_OPENGL_ES_DRIVER", "1")
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 0)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_PROFILE_MASK,
                                        pygame.GL_CONTEXT_PROFILE_ES)

        t0 = time.monotonic()
        pygame.display.set_mode((960, 544), pygame.OPENGL | pygame.DOUBLEBUF)
        window = pygame.display.get_window()
        has_gl = bool(window.get_window_flags() & pygame.OPENGL)
        lines.append("window: size=%r drawable=%r opengl=%s (%.2f s)" % (
            window.get_size(), window.get_drawable_size(), has_gl,
            time.monotonic() - t0))
        window_ok = has_gl and tuple(window.get_drawable_size()) == (960, 544)

        # 2. GL entry points, judged by upstream's own list.
        renpy.uguu.gl.clear_missing_functions()
        renpy.uguu.gl.load()
        found = renpy.uguu.gl.found_functions
        required = set(renpy.gl2.gl2functions.required_functions)
        missing = sorted(required - found)
        lines.append("uguu: %d GL entry points resolved; required %d, missing %d" % (
            len(found), len(required), len(missing)))
        for name in missing:
            lines.append("FAIL missing required GL function: %s" % name)

        def gl_string(name):
            value = gl.glGetString(name)
            if isinstance(value, bytes):
                value = value.decode("utf-8", "replace")
            return value

        lines.append("GL_VERSION=%r GL_SHADING_LANGUAGE_VERSION=%r" % (
            gl_string(GL_VERSION), gl_string(GL_SHADING_LANGUAGE_VERSION)))
        lines.append("GL_RENDERER=%r GL_VENDOR=%r" % (
            gl_string(GL_RENDERER), gl_string(GL_VENDOR)))

        # 3. Visible frames through Ren'Py's own flip().
        frame_times = []
        for name, rgb in (("red", (1.0, 0.0, 0.0)), ("green", (0.0, 1.0, 0.0)),
                          ("blue", (0.0, 0.0, 1.0))):
            for _ in range(frames_per_color):
                t = time.monotonic()
                gl.glClearColor(rgb[0], rgb[1], rgb[2], 1.0)
                gl.glClear(GL_COLOR_BUFFER_BIT)
                pygame.display.flip()
                frame_times.append(time.monotonic() - t)
        err = gl.glGetError()
        frame_times.sort()
        lines.append("frames: %d cleared+swapped (red, green, blue), median %.2f ms, max %.2f ms, glGetError=0x%04x" % (
            len(frame_times), 1000 * frame_times[len(frame_times) // 2],
            1000 * frame_times[-1], err))
        frames_ok = err == 0

        # 4. Upstream shaders on VitaGL.
        with open(shaders_path, "r", encoding="utf-8") as f:
            code = _shader_module_source(f.read())
        exec(compile(code, "renpy/common/_shaders.rpym", "exec"),
             {"renpy": renpy.exports, "__name__": "store"})
        lines.append("shader parts registered: %d" % len(shadercache.shader_part))

        cache = shadercache.ShaderCache("cache/shaders.txt", True)
        compiled = 0
        for parts in GL_BRIDGE_SHADER_SETS:
            t = time.monotonic()
            try:
                cache.get(parts)
            except Exception as exc:  # noqa: BLE001 - reported per shader
                msg = str(exc).strip().splitlines()
                lines.append("FAIL shader %s: %s: %s" % (
                    "+".join(parts), type(exc).__name__, " | ".join(msg[:4])))
                continue
            compiled += 1
            lines.append("shader %s: compiled+linked in %.3f s" % (
                "+".join(parts), time.monotonic() - t))
        lines.append("shaders: %d/%d compiled" % (compiled, len(GL_BRIDGE_SHADER_SETS)))
        shaders_ok = compiled == len(GL_BRIDGE_SHADER_SETS)

        # Release the window and context: the game boot after this phase
        # opens Ren'Py's own (the Vita driver allows a single window).
        pygame.display.quit()
        lines.append("window released")

    except BaseException as exc:  # noqa: BLE001 - reported with traceback
        lines.append("FAIL %s: %s" % (type(exc).__name__, exc))
        for tb_line in traceback.format_exc().splitlines()[-20:]:
            lines.append("  " + tb_line)

    result["ok"] = window_ok and not missing and frames_ok and shaders_ok
    return result


def _launch_game(game, fixture_src=None):
    """Load app0:/vita_launcher.py as data and run the game in ``game`` with
    upstream start-up. With ``fixture_src`` the game is first copied there
    fresh (the bundled boot fixture); a user's game is used where it is."""

    import time
    import traceback

    data = "ux0:data/RenPy-Vita"
    lines = []
    result = {"ok": False, "lines": lines}

    try:
        launcher = {"__name__": "vita_launcher"}
        with open("app0:/vita_launcher.py", "r", encoding="utf-8") as f:
            exec(compile(f.read(), "app0:/vita_launcher.py", "exec"), launcher)

        if launcher["is_vita_paths"]():
            launcher["install_vita_paths"]()

        if fixture_src is not None:
            t0 = time.monotonic()
            launcher["remove_tree"](game)
            launcher["copy_tree"](fixture_src, game)
            lines.append("fixture copied to %s in %.2f s" % (game, time.monotonic() - t0))

        booted = launcher["boot_game"]("app0:", game, data, fixture=fixture_src is not None)
        lines.extend(booted["lines"])
        for mark in booted.get("marks", []):
            lines.append("mark: " + mark)
        result["ok"] = booted["ok"]
    except BaseException as exc:  # noqa: BLE001 - reported with traceback
        lines.append("FAIL %s: %s" % (type(exc).__name__, exc))
        for tb_line in traceback.format_exc().splitlines()[-24:]:
            lines.append("  " + tb_line)

    return result


def run_boot_fixture():
    """Phase 16: boot the synthetic fixture game with upstream start-up.

    Copies app0:/fixture/boot_game to ux0:data/RenPy-Vita/games/boot_game
    (fresh each run; a game folder must be writable for Ren'Py's caches and
    log), then hands it to app0:/vita_launcher.py boot_game(), which runs
    upstream renpy.py main() -> renpy.bootstrap.bootstrap(). The game shows a
    scene, a dissolve and a line of dialogue, then quits by itself.

    Must be the first thing in the process to call renpy.import_all()
    (bootstrap() does): upstream's import_all() is not idempotent (D-038).
    """

    return _launch_game("ux0:data/RenPy-Vita/games/boot_game", "app0:/fixture/boot_game")


def run_game(game_base):
    """Milestone 18: run the user's game the picker chose (D-039).

    ``game_base`` is the Ren'Py base folder (the one containing game/),
    found by app/game_library.c. The folder is used in place and Ren'Py
    writes there exactly what it writes on a desktop (log.txt, game/cache/,
    and .rpyc files when it compiles a newer .rpy); saves go to
    ux0:data/RenPy-Vita/saves (D-039). Same D-038 rule: one game per
    process.
    """

    if not isinstance(game_base, str) or not game_base:
        return {"ok": False, "lines": ["FAIL run_game() needs the game's base folder"]}
    return _launch_game(game_base)
