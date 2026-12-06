# RenPy-Vita game launcher: starts a user's Ren'Py game with upstream's own
# start-up code.
#
# Executed as data by the native host (runtime/python/pyhost.c), exactly like
# renpy_check.py, and by tests/device/renpy_native/run_host_twin.py on the PC.
# It does not reimplement any part of Ren'Py start-up: it prepares the process
# the way a desktop launch would (environment, argv, the launcher module
# upstream calls renpy.__main__) and then calls upstream renpy.py's main(),
# which runs renpy.bootstrap.bootstrap() -> renpy.main.main().
#
# Platform choices made here (D-038):
#   RENPY_RENDERER=gles2      VitaGL is OpenGL ES 2.0; Ren'Py's gles2 path
#                             emits "#version 100" shaders (phase 15).
#   RENPY_PATH_TO_SAVES       saves under ux0:data/RenPy-Vita/saves/<game>,
#                             never inside the game folder.
#   TMPDIR                    tempfile needs a writable directory.
#
# Runs under Python 3 (Ren'Py 8, eboot.bin) and Python 2.7 (Ren'Py 7,
# renpy7.bin, D-068): the helpers below cover the differences. The engine
# hooks (compiled copies of Ren'Py 8.5.3 functions) are installed on Ren'Py 8
# only until each is checked against Ren'Py 7.8.7 (docs/RENPY7_PLAN.md R7-4).


# ---- Python 2 / 3 helpers (D-068) -------------------------------------------

def _text_types():
    try:
        return (str, unicode)  # noqa: F821 - Python 2
    except NameError:
        return (str,)


def _fspath(path):
    import os

    fspath = getattr(os, "fspath", None)  # Python 3.6+
    return fspath(path) if fspath is not None else path


def _to_text(s):
    """Text for io writes: Python 2's io files take unicode only (and its
    str is bytes)."""
    if isinstance(s, bytes):
        return s.decode("utf-8", "replace")
    return s


def _open_text(path, mode="r", errors="strict"):
    import io

    return io.open(path, mode, encoding="utf-8", errors=errors)


def _main_thread_ident():
    import threading

    main_thread = getattr(threading, "main_thread", None)  # Python 3.4+
    if main_thread is not None:
        return main_thread().ident
    for t in threading.enumerate():
        if isinstance(t, threading._MainThread):
            return t.ident
    return None


def _thread_ident():
    import threading

    get_ident = getattr(threading, "get_ident", None)  # Python 3.3+
    if get_ident is None:
        import thread  # Python 2
        get_ident = thread.get_ident
    return get_ident()


def _daemon_thread(target, name):
    import threading

    thread = threading.Thread(target=target, name=name)
    thread.daemon = True  # Python 2's Thread() takes no daemon argument
    return thread


def _stack_entry(entry):
    """(file, line, function) of a traceback.extract_stack entry: a
    FrameSummary on Python 3, a tuple on Python 2."""
    if hasattr(entry, "filename"):
        return entry.filename, entry.lineno, entry.name
    return entry[0], entry[1], entry[2]


def engine_hooks_supported(renpy_pkg):
    """True when the engine hooks below fit the running Ren'Py: 8.x. On
    Ren'Py 7 they stay off until ported (R7-4); upstream behaviour then."""
    return tuple(renpy_pkg.version_tuple)[:1] >= (8,)


def is_vita_paths():
    """True where paths are "<device>:<path>" (cwd "app0:"), i.e. on the Vita."""

    import os

    cwd = os.getcwd()
    return ":" in cwd and not cwd.startswith("/")


def install_vita_paths(posixpath=None):
    """Teach posixpath that "ux0:data/x" is an absolute path.

    On the Vita every real path starts with a device ("app0:", "ux0:", ...)
    and none starts with "/". Stock posixpath therefore treats them as
    relative: abspath("ux0:data/x") becomes "app0:/ux0:data/x" (cwd is
    "app0:"), join("app0:", "ux0:x") becomes "app0:/ux0:x", and realpath()
    strips the first character of what it thinks is an absolute path (D-029
    was the first symptom). Ren'Py calls these throughout start-up.

    Only isabs/abspath/join/realpath change, and only for device-prefixed
    paths; every other path keeps stock behaviour. Idempotent.
    """

    import re

    if posixpath is None:
        import posixpath  # noqa: PLW0621 - patched module, injectable for tests

    if getattr(posixpath, "_renpy_vita_paths", False):
        return

    device = re.compile(r"^[A-Za-z0-9_]+:")
    orig_isabs = posixpath.isabs
    orig_abspath = posixpath.abspath
    orig_join = posixpath.join
    orig_realpath = posixpath.realpath

    def is_device(p):
        if isinstance(p, bytes):
            try:
                p = p.decode("utf-8", "surrogateescape")
            except LookupError:  # Python 2 has no surrogateescape
                p = p.decode("utf-8", "replace")
        return isinstance(p, _text_types()) and device.match(p) is not None

    def isabs(s):
        return orig_isabs(s) or is_device(_fspath(s))

    def abspath(path):
        path = _fspath(path)
        if is_device(path):
            return posixpath.normpath(path)
        return orig_abspath(path)

    def join(a, *p):
        a = _fspath(a)
        parts = [_fspath(x) for x in p]
        # A device-prefixed component restarts the path, like "/x" does.
        for i in range(len(parts) - 1, -1, -1):
            if is_device(parts[i]):
                return orig_join(parts[i], *parts[i + 1:])
        return orig_join(a, *parts)

    def realpath(filename, *args, **kwargs):
        filename = _fspath(filename)
        if is_device(filename) or is_device(abspath(filename)):
            return abspath(filename)  # no symlinks on the Vita's filesystems
        return orig_realpath(filename, *args, **kwargs)

    posixpath.isabs = isabs
    posixpath.abspath = abspath
    posixpath.join = join
    posixpath.realpath = realpath
    posixpath._renpy_vita_paths = True


def copy_tree(src, dst):
    """Copy a directory tree with plain reads and writes (no chmod/utime,
    which the Vita's filesystems may refuse). ``dst`` must not exist."""

    import os

    os.makedirs(dst)
    for entry in sorted(os.listdir(src)):
        s = src + "/" + entry
        d = dst + "/" + entry
        if os.path.isdir(s):
            copy_tree(s, d)
        else:
            with open(s, "rb") as fi, open(d, "wb") as fo:
                while True:
                    chunk = fi.read(1 << 20)
                    if not chunk:
                        break
                    fo.write(chunk)


def remove_tree(path):
    import os

    if not os.path.exists(path):
        return
    for entry in os.listdir(path):
        p = path + "/" + entry
        if os.path.isdir(p):
            remove_tree(p)
        else:
            os.unlink(p)
    os.rmdir(path)


def live(msg):
    """Write ``msg`` to the RenPy-Vita log immediately when running on the
    Vita host (``_renpyvita.log``); a no-op elsewhere."""

    try:
        import _renpyvita
    except ImportError:
        import os
        if os.environ.get("RENPY_VITA_LIVE_STDERR") == "1":
            # The PC twins have no Vita log: boot lines to stderr there.
            os.write(2, ("live: %s\n" % (msg,)).encode("utf-8", "replace"))
        return
    _renpyvita.log(msg)


def start_freeze_watch(frame_age, log, threshold=2.0, period=1.0, depth=12):
    """Log the main thread's Python stack while the screen stops changing.

    Device run 29 (TEST_REPORT 7cj) froze for up to 21 s with the main thread
    at full CPU, but boot_stacks.txt had dropped those snapshots by the end
    of the session (it restarts past 1 MiB), so nothing said where. Every
    ``period`` seconds this checks ``frame_age()`` (seconds since the last
    frame, < 0 before the first); from ``threshold`` seconds on it logs the
    innermost ``depth`` frames of the main thread, once per distinct stack,
    into the log, which is never cut. A main thread waiting for input
    (Ren'Py's event_wait) is idle, not frozen. Returns stop().

    Like the stack watchdog, it needs the GIL: while the main thread holds it
    in a long C call, the next line waits (gilwatch.c reports such holds).
    """

    import os
    import sys
    import threading
    import time
    import traceback

    main_ident = _main_thread_ident()
    stopped = threading.Event()

    def describe(frame):
        entries = [_stack_entry(e) for e in traceback.extract_stack(frame)[-depth:]]
        return entries, " <- ".join("%s:%d %s" % (os.path.basename(f), n, name)
                                    for f, n, name in reversed(entries))

    def run():
        last = None
        while not stopped.is_set():
            time.sleep(period)  # not Event.wait: see the stack watchdog (7al)
            if stopped.is_set():
                return
            try:
                age = frame_age()
                if age < threshold:
                    last = None
                    continue
                frame = sys._current_frames().get(main_ident)
                if frame is None:
                    continue
                entries, text = describe(frame)
                del frame
                if entries and entries[-1][2] == "event_wait":
                    continue
                if text != last:
                    last = text
                    log("freeze: no frame for %.1f s; main thread: %s" % (age, text))
            except Exception as exc:  # noqa: BLE001 - diagnostics only
                log("freeze: watch stopped: %r" % (exc,))
                return

    thread = _daemon_thread(run, "renpy-vita-freeze-watch")
    thread.start()

    def stop():
        stopped.set()
        thread.join(period + 1.0)

    return stop


def start_stack_watchdog(path, interval, title="", stop_event=None, max_bytes=1 << 20):
    """Write every thread's Python stack to ``path`` every ``interval``
    seconds, from a daemon thread, until the returned ``stop()`` is called.

    Deliberately not faulthandler.dump_traceback_later: its C watchdog walks
    other threads' frames without the GIL and crashed the Vita reading a
    frame that was being replaced (TEST_REPORT 7aj). sys._current_frames()
    runs under the GIL, so each snapshot is consistent. The cost: while the
    main thread holds the GIL inside a C call that never returns, no new
    snapshot is written; the last one (at most ``interval`` old) then shows
    the last Python line reached, and the missing snapshots are themselves
    evidence of such a hang.

    A game can run for hours, so once the file passes ``max_bytes`` it is
    restarted before the next snapshot: the newest snapshots are what a hang
    report needs.
    """

    import sys
    import threading
    import time
    import traceback

    if stop_event is None:  # injectable so tests can simulate a broken wait
        stop_event = threading.Event()
    raw = _open_text(path, "w")

    class TextFile(object):
        """The file, taking str on both Pythons."""
        def write(self, s):
            return raw.write(_to_text(s))

        def __getattr__(self, name):
            return getattr(raw, name)

    f = TextFile()
    header = "boot_stacks: every %.1f s %s\n" % (interval, title)
    f.write(header)
    f.flush()
    t0 = time_monotonic()

    def snapshot(n):
        me = _thread_ident()
        names = {t.ident: t.name for t in threading.enumerate()}
        out = ["", "==== snapshot %d at +%.1f s ====" % (n, time_monotonic() - t0)]
        for ident, frame in sys._current_frames().items():
            if ident == me:
                continue
            out.append("-- thread %s (%#x)" % (names.get(ident, "?"), ident))
            out.extend(l.rstrip("\n") for l in traceback.format_stack(frame)[-30:])
        if f.tell() > max_bytes:
            f.seek(0)
            f.truncate()
            f.write(header)
            f.write("(snapshots before %d dropped: file passed %d bytes)\n" % (n, max_bytes))
        f.write("\n".join(out) + "\n")
        f.flush()

    try:
        import _renpyvita  # the Vita host's builtin module (pyhost.c)
        heartbeat = _renpyvita.heartbeat
    except ImportError:
        heartbeat = None

    def run():
        n = 0
        use_sleep = False
        while True:
            if heartbeat is not None:
                heartbeat()  # proves a Python thread got the GIL (native hang watchdog)
            started = time_monotonic()
            if use_sleep:
                time.sleep(interval)
                stopped = stop_event.is_set()
            else:
                stopped = stop_event.wait(interval)
                waited = time_monotonic() - started
                if not stopped and waited < interval * 0.5:
                    # A timed wait that returns early would turn this loop
                    # into a busy spin (TEST_REPORT 7al). Report it once and
                    # pace with time.sleep from then on.
                    use_sleep = True
                    live("boot: WARNING Event.wait(%.1f) returned after %.3f s; "
                         "timed waits are broken, watchdog falls back to time.sleep" % (interval, waited))
                    f.write("WARNING timed wait returned after %.3f s (expected %.1f)\n" % (waited, interval))
            if stopped:
                return
            n += 1
            try:
                snapshot(n)
            except Exception as exc:  # noqa: BLE001 - diagnostics only
                try:
                    f.write("snapshot %d failed: %r\n" % (n, exc))
                    f.flush()
                except Exception:  # noqa: BLE001
                    return

    thread = _daemon_thread(run, "renpy-vita-stack-watchdog")
    thread.start()

    def stop():
        stop_event.set()
        thread.join(interval + 1.0)
        try:
            f.close()
        except Exception:  # noqa: BLE001
            pass

    return stop


# ---- RenPy-Vita overlay menu (milestone 19, TEST_REPORT 7bq, D-051) ---------
#
# Select opens a small modal menu over any game: Continue Game, Restart
# Current Game (Ren'Py's full restart: back to the game's title screen),
# Exit to RenPy-Vita menu (renpy.quit(); the native host then relaunches the
# app into the picker). Built from Ren'Py's own displayables, so it scales
# with the game's virtual screen and works with the d-pad, Cross, Circle and
# the touchscreen like any Ren'Py screen. Select ("pad_back") is rollback by
# default; L and the left trigger keep rollback.

OVERLAY_EVENT = "renpyvita_overlay"
OVERLAY_SCREEN = "_renpyvita_overlay"
_overlay_state = {"open": False, "installed": False}


def overlay_map_pad_event(name):
    """config.map_pad_event: Select opens the overlay; every other controller
    event keeps the game's own config.pad_bindings."""

    import renpy

    if name == "pad_back_press":
        return [OVERLAY_EVENT]
    if name == "repeat_pad_back_press":
        return []
    if name == "pad_y_press" and keyboard_input_active():
        return [KEYBOARD_EVENT]
    names = list(renpy.config.pad_bindings.get(name, ()))
    # Cross is also Enter (D-054): Ren'Py submits an input on "input_enter",
    # which upstream binds only to the keyboard's Return keys. Desktop Enter
    # maps to dismiss/button_select and input_enter alike, so this is the same.
    if name == "pad_a_press" and "input_enter" not in names:
        names.append("input_enter")
    return names


# The launcher's look (app/picker_view.c, D-040): a white card with rounded
# corners, pill-shaped rows (yellow when selected), Montserrat. Ren'Py has no
# rounded rectangle, so small anti-aliased ones are generated as PNG data
# once and stretched with Frame, which keeps the corners.
OVERLAY_FONT_HEAVY = "app0:/fonts/Montserrat-ExtraBold.ttf"
OVERLAY_FONT_BOLD = "app0:/fonts/Montserrat-Bold.ttf"
OVERLAY_FONT_FALLBACK = "DejaVuSans-Bold.ttf"  # Ren'Py's own (renpy/common)
OVERLAY_LABELS = (("Continue Game", "continue"),
                  ("Restart Current Game", "restart"),
                  ("Exit to RenPy-Vita menu", "exit"))
OVERLAY_HINT = "Select or Circle: back to the game"
_overlay_images = {}


def rounded_rect_png(size, radius, rgba):
    """PNG bytes of a size x size square with rounded corners (straight
    alpha, anti-aliased edge)."""

    import struct
    import zlib

    r, g, b, a = rgba
    lo, hi = float(radius), float(size - radius)
    raw = bytearray()
    for y in range(size):
        raw.append(0)  # filter: none
        py = y + 0.5
        dy = lo - py if py < lo else (py - hi if py > hi else 0.0)
        for x in range(size):
            px = x + 0.5
            dx = lo - px if px < lo else (px - hi if px > hi else 0.0)
            if dx == 0.0 and dy == 0.0:
                cover = 1.0
            else:
                cover = radius - (dx * dx + dy * dy) ** 0.5 + 0.5
                cover = 0.0 if cover < 0.0 else (1.0 if cover > 1.0 else cover)
            raw += bytearray((r, g, b, int(a * cover + 0.5)))  # bytes(tuple) is str(tuple) in Python 2

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _overlay_frame(name, radius, rgba):
    import renpy

    key = (name, radius)
    if key not in _overlay_images:
        size = 2 * radius + 4
        data = rounded_rect_png(size, radius, rgba)
        _overlay_images[key] = renpy.display.im.Data(data, "_renpyvita_%s_%d.png" % (name, radius))
    return renpy.display.imagelike.Frame(_overlay_images[key], radius + 1, radius + 1)


def overlay_font(path):
    """The app's font, or Ren'Py's bundled bold font where the app's files
    are not there (the PC twin): the keyboard hint is drawn without being
    asked for, and must never be the reason a game stops."""

    import os

    return path if os.path.exists(path) else OVERLAY_FONT_FALLBACK


def _overlay_scale():
    import renpy

    return float(renpy.config.screen_height) / 544.0  # Vita pixels -> virtual pixels


def _overlay_screen(**kwargs):
    import renpy

    ui = renpy.ui
    Solid = renpy.display.imagelike.Solid
    k = _overlay_scale()
    title = getattr(renpy.config, "name", "") or ""
    pill_h = int(44 * k)
    pill_r = pill_h // 2

    if _overlay_state.get("t0"):
        live("overlay: shown %.0f ms after Select" % ((time_monotonic() - _overlay_state.pop("t0")) * 1000.0))

    ui.add(Solid("#000000a0"))
    # Circle produces "game_menu" (config.pad_bindings), as do Start and Esc.
    ui.keymap(**{
        "game_menu": ui.returns("continue"),
        OVERLAY_EVENT: ui.returns("continue"),
    })
    ui.frame(xalign=0.5, yalign=0.5, background=_overlay_frame("card", int(24 * k), (255, 255, 255, 250)),
             xpadding=int(24 * k), top_padding=int(20 * k), bottom_padding=int(16 * k), xsize=int(420 * k))
    ui.vbox(spacing=int(9 * k), xfill=True)
    ui.text("RenPy-Vita", font=overlay_font(OVERLAY_FONT_BOLD), size=int(27 * k), color="#111111", xalign=0.5)
    if title:
        ui.text(title, font=overlay_font(OVERLAY_FONT_BOLD), size=int(15 * k), color="#5b6b74", xalign=0.5)
    ui.null(height=int(4 * k))
    for label, value in OVERLAY_LABELS:
        ui.button(clicked=ui.returns(value), xfill=True, ysize=pill_h, xpadding=pill_r,
                  background=_overlay_frame("pill", pill_r, (239, 239, 239, 255)),
                  hover_background=_overlay_frame("pill_on", pill_r, (250, 209, 29, 255)),
                  default_focus=(value == "continue"))
        ui.text(label.upper(), font=overlay_font(OVERLAY_FONT_HEAVY), size=int(17 * k), color="#111111", kerning=1.0 * k,
                xalign=0.5, yalign=0.5)
    ui.null(height=int(2 * k))
    ui.text(OVERLAY_HINT, font=overlay_font(OVERLAY_FONT_BOLD), size=int(12 * k), color="#7a8890", xalign=0.5)
    ui.close()


def time_monotonic():
    import time

    monotonic = getattr(time, "monotonic", None)  # Python 3.3+
    return monotonic() if monotonic is not None else time.time()


def overlay_warm_up():
    """Lays out every string of the overlay once, so its first opening does
    not wait for the fonts to load and the glyphs to rasterise (owner, 19a:
    "it hung for a bit before opening the first time")."""

    import renpy

    t0 = time_monotonic()
    k = _overlay_scale()
    bold, heavy = overlay_font(OVERLAY_FONT_BOLD), overlay_font(OVERLAY_FONT_HEAVY)
    texts = [("RenPy-Vita", bold, 27), (getattr(renpy.config, "name", "") or "x", bold, 15), (OVERLAY_HINT, bold, 12)]
    texts += [(label.upper(), heavy, 17) for label, _ in OVERLAY_LABELS]
    texts += [(w, bold, 14) for w in KEYBOARD_HINT_WORDS]
    for s, font, size in texts:
        renpy.display.render.render(renpy.text.text.Text(s, font=font, size=int(size * k)), 4000, 400, 0, 0)
    pill_r = int(44 * k) // 2
    _overlay_frame("card", int(24 * k), (255, 255, 255, 250))
    _overlay_frame("pill", pill_r, (239, 239, 239, 255))
    _overlay_frame("pill_on", pill_r, (250, 209, 29, 255))
    _keyboard_hint_widget()
    live("overlay: warmed up in %.0f ms (fonts, glyphs, corner images)" % ((time_monotonic() - t0) * 1000.0))


def _overlay_ask():
    import renpy

    return renpy.exports.call_screen(OVERLAY_SCREEN)


def overlay_open():
    """Keymap action for Select: runs the menu in a new context (Ren'Py's way
    to show a screen from inside an interaction), then acts on the choice."""

    import renpy

    if _overlay_state["open"]:
        return None
    _overlay_state["open"] = True
    _overlay_state["t0"] = time_monotonic()
    try:
        choice = renpy.exports.invoke_in_new_context(_overlay_ask)
    finally:
        _overlay_state["open"] = False
    live("overlay: %s" % (choice,))
    if choice == "restart":
        renpy.exports.full_restart()
    elif choice == "exit":
        renpy.exports.quit()
    return None


# ---- System keyboard for Ren'Py inputs (milestone 20, D-054) -----------------
#
# Ren'Py's Input displayable takes text from SDL text events; on the Vita
# nothing produces them. While an editable Input is on screen a hint in the
# top right corner says "Press (Triangle) to open the keyboard"; Triangle, or
# a tap on the hint, opens the Vita's own keyboard (sceImeDialog,
# _renpyvita.ime_open/ime_poll in pyhost.c) pre-filled with the input's text.
# OK replaces the text (with the input's allow/exclude/length rules), Cancel
# keeps it; Cross submits (input_enter). It never opens by itself: the player
# first reads what the game asks (owner, 21c), and an automatic opening came
# straight back after every close (the input is not drawn while the keyboard
# runs in its own context, so it looked new each time; TEST_REPORT 7bx).

KEYBOARD_EVENT = "renpyvita_keyboard"
KEYBOARD_SCREEN = "_renpyvita_keyboard"
KEYBOARD_TITLE = "Enter text"
_kb_state = {"input": None, "seen": 0.0, "open": False, "interaction": 0, "input_interaction": -1}


def keyboard_input_active():
    """An editable Input is on screen: drawn in the last half second, or
    part of the interaction still running. Ren'Py draws an Input once and
    reuses the drawing until its text changes (the caret blinks on its
    own), so drawing alone hid the hint after half a second (TEST_REPORT
    7db); every displayable of the scene gets per_interact at the start of
    each interaction (and of each restart), so an Input still there is
    seen again then."""
    inp = _kb_state["input"]
    if inp is None or not getattr(inp, "editable", False):
        return False
    return (_kb_state["input_interaction"] == _kb_state["interaction"] or
            time_monotonic() - _kb_state["seen"] < 0.5)


def _input_seen(inp):
    if inp.editable:
        _kb_state["input"] = inp
        _kb_state["seen"] = time_monotonic()
        _kb_state["input_interaction"] = _kb_state["interaction"]


def _input_render_tracker(orig):
    def render(self, width, height, st, at):
        rv = orig(self, width, height, st, at)
        _input_seen(self)
        return rv

    render._renpyvita = True
    return render


def _input_per_interact_tracker(orig):
    def per_interact(self):
        rv = orig(self)
        _input_seen(self)
        return rv

    per_interact._renpyvita = True
    return per_interact


def _input_pre_per_interact_tracker(orig):
    """renpy.display.behavior.input_pre_per_interact: core calls it once per
    interaction (and restart), just before per_interact goes to the scene."""
    def input_pre_per_interact():
        _kb_state["interaction"] += 1
        return orig()

    input_pre_per_interact._renpyvita = True
    return input_pre_per_interact


def _input_filter(inp, text):
    import re

    # re.Pattern is Python 3.7+; Python 2 (Ren'Py 7) has only the type of a
    # compiled pattern.
    pattern = getattr(re, "Pattern", None) or type(re.compile(""))
    out = []
    for c in text:
        allow, exclude = inp.allow, inp.exclude
        if allow:
            if isinstance(allow, pattern):
                if allow.search(c) is None:
                    continue
            elif c not in allow:
                continue
        if exclude:
            if isinstance(exclude, pattern):
                if exclude.search(c) is not None:
                    continue
            elif c in exclude:
                continue
        if c in "\r\n" and not getattr(inp, "multiline", False):
            continue
        out.append(c)
    text = "".join(out)
    if inp.length:
        text = text[:inp.length]
    return text


def _keyboard_poll():
    import _renpyvita

    r = _renpyvita.ime_poll()
    if r is None:
        return None
    accepted, raw = r
    return ("ok", raw.decode("utf-16-le", "replace")) if accepted else ("cancel", None)


def _keyboard_every_frame(trans, st, at):
    """Transform function: asks for the next frame straight away."""

    return 0


def _keyboard_screen(**kwargs):
    import renpy

    # Nothing to draw: the system dialog covers the game. Modal, so the
    # buttons pressed in the dialog do not also act on the game. The system
    # draws the dialog into each frame the game presents (VitaGL calls
    # sceCommonDialogUpdate in the swap), so the game must keep presenting
    # frames while it is open: a transform that wants every frame (an idle
    # Ren'Py draws nothing, and the keyboard would not draw or react).
    renpy.ui.add(renpy.display.transform.Transform(renpy.display.layout.Null(), function=_keyboard_every_frame))
    renpy.ui.timer(0.05, repeat=True, action=_keyboard_poll)


def _keyboard_ask(title, text, max_length):
    import renpy

    try:
        import _renpyvita

        opened = _renpyvita.ime_open(title.encode("utf-16-le"), text.encode("utf-16-le"), max_length)
    except Exception as exc:  # noqa: BLE001 - no Vita host (desktop twin) or a failure: the game goes on
        live("keyboard: unavailable (%r)" % (exc,))
        return ("failed", None)
    if not opened:
        return ("failed", None)
    return renpy.exports.call_screen(KEYBOARD_SCREEN)


def keyboard_open():
    """Keymap action for KEYBOARD_EVENT (Triangle) and the hint's tap."""

    import renpy

    inp = _kb_state["input"]
    if _kb_state["open"] or inp is None or not inp.editable:
        return None
    _kb_state["open"] = True
    try:
        max_length = inp.length if inp.length else 128
        result = renpy.exports.invoke_in_new_context(_keyboard_ask, KEYBOARD_TITLE, inp.content, max_length)
    finally:
        _kb_state["open"] = False
    live("keyboard: %s" % (result[0] if result else None,))
    if result and result[0] == "ok":
        text = _input_filter(inp, result[1])
        inp.caret_pos = len(text)
        inp.update_text(text, inp.editable)
        renpy.display.render.redraw(inp, 0)
    return None


KEYBOARD_HINT_SCREEN = "_renpyvita_keyboard_hint"
KEYBOARD_HINT_WORDS = ("Press", "to open the keyboard")
KEYBOARD_GREEN = (38, 178, 140)  # the Triangle button's colour


def triangle_icon_png(size):
    """PNG bytes of the Triangle button: a light disc with a green triangle
    outline (straight alpha, anti-aliased by distance)."""

    import struct
    import zlib

    c = size / 2.0
    radius = c - 0.5
    rt = radius * 0.55                      # triangle circumradius
    ri = rt / 2.0                           # inradius
    cy = c + radius * 0.07                  # optical centre, slightly low
    half_w = max(1.0, size * 0.045)         # half the stroke width
    normals = ((0.0, 1.0), (-0.8660254, -0.5), (0.8660254, -0.5))
    disc = (242, 242, 242)
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            d = ((px - c) ** 2 + (py - c) ** 2) ** 0.5
            a = radius - d + 0.5
            a = 0.0 if a < 0.0 else (1.0 if a > 1.0 else a)
            sd = max(nx * (px - c) + ny * (py - cy) - ri for nx, ny in normals)
            t = half_w - abs(sd) + 0.5
            t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
            rgb = [int(disc[i] + (KEYBOARD_GREEN[i] - disc[i]) * t + 0.5) for i in range(3)]
            raw += bytearray((rgb[0], rgb[1], rgb[2], int(255 * a + 0.5)))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _keyboard_hint_widget():
    """The hint: a dark pill in the top right corner, "Press (icon) to open
    the keyboard". A button for touch (opens the keyboard too), but never
    focused by the d-pad, so the game's own navigation is unchanged."""

    import renpy

    k = _overlay_scale()
    if "hint" not in _overlay_images:
        size = int(22 * k)
        _overlay_images["hint"] = renpy.display.im.Data(triangle_icon_png(size), "_renpyvita_triangle_%d.png" % size)
    text_size = int(14 * k)
    words = [renpy.text.text.Text(w, font=overlay_font(OVERLAY_FONT_BOLD), size=text_size, color="#ffffff", yalign=0.5)
             for w in KEYBOARD_HINT_WORDS]
    row = renpy.display.layout.MultiBox(layout="horizontal", spacing=int(6 * k), yalign=0.5)
    row.add(words[0])
    row.add(renpy.display.transform.Transform(_overlay_images["hint"], yalign=0.5))
    row.add(words[1])
    pill_h = int(32 * k)
    # style "default": none of the game's button look or sounds.
    return renpy.display.behavior.Button(
        row, style="default", clicked=keyboard_open, keyboard_focus=False,
        background=_overlay_frame("hint_pill", pill_h // 2, (16, 16, 16, 205)),
        xpadding=int(14 * k), ypadding=int(5 * k), ysize=pill_h,
        xalign=1.0, yalign=0.0, xoffset=-int(10 * k), yoffset=int(10 * k))


def _keyboard_hint_dynamic(st, at):
    """DynamicDisplayable function: the hint while an editable input was
    drawn in the last half second (the screens below draw before this one
    in each frame), nothing otherwise; looks again 5 times a second."""

    import renpy

    if keyboard_input_active() and not _kb_state["open"] and not _overlay_state["open"]:
        try:
            return _keyboard_hint_widget(), 0.2
        except Exception as exc:  # noqa: BLE001 - Triangle still works without the hint
            if not _kb_state.get("hint_failed"):
                _kb_state["hint_failed"] = True
                live("keyboard: hint not shown: %r" % (exc,))
    return renpy.display.layout.Null(), 0.2


def _keyboard_hint_screen(**kwargs):
    import renpy

    renpy.ui.add(renpy.display.layout.DynamicDisplayable(_keyboard_hint_dynamic))


# ---- Converted movies (milestone 23, D-059) ----------------------------------
#
# The launcher converts movies the Vita cannot play smoothly into its cache
# (app/movie_prep.c; tools/convert_movies.py does the same on a PC) and puts
# the game's cache folder in RENPY_VITA_MOVIE_CACHE. movies.txt lists them;
# Ren'Py opens the converted copy instead of the original through
# config.file_open_callback (renpy.loader asks it before the game's files).
# The game's own files are never touched.

_movie_state = {"map": {}, "previous": None, "logged": 0}


def movie_cache_name(game_path):
    """movie_cache_name in assets/movie_convert.c: FNV-1a 64 of the path under
    game/ (UTF-8), 16 hex digits + ".mkv" (flat cache, TEST_REPORT 7cb)."""

    h = 14695981039346656037
    for b in bytearray(_to_text(game_path).encode("utf-8")):  # ints on Python 2 too
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return "%016x.mkv" % h


def movie_cache_load(cache_dir):
    """{normalised path under game/: converted file} from movies.txt; the
    launcher validated it for this start."""

    import os
    import unicodedata

    mapping = {}
    try:
        with _open_text(cache_dir + "/movies.txt") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) != 11 or parts[4] != "conv" or ".." in parts[0].split("/"):
                    continue
                path = cache_dir + "/movies/" + movie_cache_name(parts[0])
                if os.path.exists(path):
                    mapping[unicodedata.normalize("NFC", parts[0].lower())] = path
    except (IOError, OSError):  # Python 2's IOError is not an OSError
        pass
    return mapping


def movie_file_open(name):
    """config.file_open_callback: a converted movie for its original's name,
    anything else as the game (or Ren'Py) would open it."""

    import unicodedata

    import renpy

    path = _movie_state["map"].get(unicodedata.normalize("NFC", _to_text(name).lower()))
    if path is not None:
        if _movie_state["logged"] < 12:
            _movie_state["logged"] += 1
            live("movies: playing the converted copy of %s" % (_to_text(name),))
        # Ren'Py 7.8.7's loader has no open_file: its callbacks return a file.
        open_file = getattr(renpy.loader, "open_file", None)
        return open_file(path, "rb") if open_file is not None else open(path, "rb")
    previous = _movie_state["previous"]
    return previous(name) if previous is not None else None


def movie_cache_install():
    """Called once the display starts (after the game's init code, so a
    game's own file_open_callback is kept and asked for everything else)."""

    import os
    import sys

    import renpy

    cache_dir = os.environ.get("RENPY_VITA_MOVIE_CACHE")
    if not cache_dir:
        return 0
    _movie_state["map"] = movie_cache_load(cache_dir)
    if not _movie_state["map"]:
        return 0
    current = renpy.config.file_open_callback
    if getattr(current, "__name__", "") != "movie_file_open":
        _movie_state["previous"] = current
        overlay = sys.modules.get("_renpyvita_overlay")
        renpy.config.file_open_callback = overlay.movie_file_open if overlay else movie_file_open
    live("movies: %d converted movies replace their originals (%s)" % (len(_movie_state["map"]), cache_dir))
    return len(_movie_state["map"])


def _renpyvita_keymap():
    import renpy

    k = renpy.display.behavior.Keymap(**{OVERLAY_EVENT: overlay_open, KEYBOARD_EVENT: keyboard_open})
    k._renpyvita = True
    return k


def overlay_layer_function():
    """config.overlay_functions entry: the keymap on the overlay layer, above
    the game's screens, so that a modal game screen (a custom name entry)
    does not block Select or the keyboard; the underlay copy covers the
    interactions that suppress the overlay layer (main and game menus)."""

    import renpy

    renpy.ui.add(_renpyvita_keymap())


def overlay_register_module():
    """Ren'Py's renpy.backup pickles every module's globals, renpy.config
    included, and pickles a function by reference (module + name). This file
    is executed from source more than once (renpy_check loads it into a
    namespace), so "vita_launcher.overlay_map_pad_event" can name a different
    copy and the pickle fails (TEST_REPORT 7bq). The overlay functions are
    therefore published as one importable module whose attributes are these
    very objects."""

    import sys
    import types

    name = "_renpyvita_overlay"
    mod = types.ModuleType(name)
    for f in (overlay_map_pad_event, overlay_install, overlay_open, _overlay_screen, _overlay_ask, overlay_warm_up,
              keyboard_open, _keyboard_screen, _keyboard_ask, _keyboard_poll, _keyboard_every_frame,
              _keyboard_hint_dynamic, _keyboard_hint_screen, overlay_layer_function, movie_file_open,
              keyboard_input_active):
        f.__module__ = name
        setattr(mod, f.__name__, f)
    sys.modules[name] = mod
    return mod


def overlay_install():
    """config.display_start_callbacks entry: defines the screens, adds the
    Select/keyboard keymaps and the input tracker (once; the display can
    restart)."""

    import sys

    import renpy

    if _overlay_state["installed"]:
        return
    # A Keymap matches keyboard and mouse events by compiling its names from
    # config.keymap; a name not listed there is an "Invalid key specifier"
    # (TEST_REPORT 7bq). No keys: only the controller event carries it.
    overlay = sys.modules.get("_renpyvita_overlay")
    renpy.config.keymap.setdefault(OVERLAY_EVENT, [])
    renpy.config.keymap.setdefault(KEYBOARD_EVENT, [])
    renpy.display.screen.define_screen(OVERLAY_SCREEN, _overlay_screen, modal="True", zorder="2000")
    renpy.display.screen.define_screen(KEYBOARD_SCREEN, _keyboard_screen, modal="True", zorder="2001")
    renpy.config.underlay.append(_renpyvita_keymap())
    renpy.config.overlay_functions.append(overlay.overlay_layer_function if overlay else overlay_layer_function)
    # The hint shows in every interaction, game menus included (a save name
    # is typed there): an always-shown screen, above the game's screens.
    renpy.display.screen.define_screen(KEYBOARD_HINT_SCREEN, _keyboard_hint_screen, zorder="1999")
    if KEYBOARD_HINT_SCREEN not in renpy.config.always_shown_screens:
        renpy.config.always_shown_screens.append(KEYBOARD_HINT_SCREEN)
    Input = renpy.display.behavior.Input
    if not getattr(Input.render, "_renpyvita", False):
        Input.render = _input_render_tracker(Input.render)
    behavior = renpy.display.behavior
    if hasattr(behavior, "input_pre_per_interact") and hasattr(Input, "per_interact"):
        if not getattr(Input.per_interact, "_renpyvita", False):
            Input.per_interact = _input_per_interact_tracker(Input.per_interact)
        if not getattr(behavior.input_pre_per_interact, "_renpyvita", False):
            behavior.input_pre_per_interact = _input_pre_per_interact_tracker(behavior.input_pre_per_interact)
    _overlay_state["installed"] = True
    # Only logged: a notice through the game's own notify screen failed in a
    # game whose missing files had broken that screen (TEST_REPORT 7cb); the
    # launcher warns about games nested too deep before they start.
    unreadable = getattr(renpy.loader, "_renpyvita_unreadable", None) or []
    if unreadable:
        live("files: %d entries of the game could not be read from the memory card" % len(unreadable))
    try:
        movie_cache_install()
    except Exception as exc:  # noqa: BLE001 - the originals still play
        live("movies: converted copies not used: %r" % (exc,))
    live("overlay: installed (Select opens the RenPy-Vita menu; Triangle opens the keyboard for text inputs)")
    try:
        overlay_warm_up()
    except Exception as exc:  # noqa: BLE001 - the overlay still works, only slower the first time
        live("overlay: warm-up skipped: %r" % (exc,))



# Internal Ren'Py functions that games built with an earlier release call
# directly but the bundled engine (8.5.3, or 7.8.7 for Ren'Py 7 games, D-068)
# no longer has (TEST_REPORT 7bu, 7cq). Each comes back with the earlier
# release's behaviour, compiled into the engine module's own namespace: it
# then pickles by reference like an upstream function (renpy.backup pickles
# every module global) and sees the module's globals. A function the engine
# has is never replaced, so each entry only acts on the engines that lack it.
ENGINE_COMPAT = (
    # In Ren'Py 7.3 (renpy/loadsave.py), gone by 7.8.7, which pickles through
    # renpy.compat.pickle (same protocol 2, cPickle unless
    # config.use_cpickle is off). Summertime Saga (7.3.5) binds it in
    # scripts/core/core.rpy at init: "pick = renpy.loadsave.dumps".
    ("loadsave", "dumps", '''def dumps(o):
    """Pickles o as Ren'Py 7.3's renpy.loadsave.dumps did. Restored by
    RenPy-Vita (removed upstream after 7.3)."""
    return renpy.compat.pickle.dumps(o)
'''),
    # In 8.3.7 (renpy/loader.py), gone in 8.5.3, which clears the same lists
    # in place in index_files(). WaniGame calls it before renpy.list_files()
    # to rescan for the player's saved drawings.
    ("loader", "cleardirfiles", '''def cleardirfiles():
    """Forgets the game and common file lists; the next listdirfiles() scans
    again. Restored by RenPy-Vita (removed upstream after 8.3)."""
    common_files.clear()
    game_files.clear()
'''),
)


# Ren'Py's walk of the game folder (renpy/loader.py walkdir, 8.5.3), with one
# change: an entry whose type cannot be read (os.scandir's is_dir() raising,
# a subfolder that cannot be opened) is reported and skipped instead of
# stopping Ren'Py before the script loads (TEST_REPORT 7ca: on the device a
# copy of WaniGame had entries the memory card lists but cannot stat,
# "OSError: [Errno 22] Invalid argument: .../calendar.rpy"). The files a
# walk skips are kept in _renpyvita_unreadable for the in-game notice.
TOLERANT_WALKDIR = '''def walkdir(path, elide=None):
    """Upstream walkdir; RenPy-Vita skips and reports unreadable entries."""
    if elide is None:
        # Only existence check the top level for speed.
        if not os.path.exists(path) and not renpy.config.developer:
            return

        path = os.path.normpath(path)
        elide = len(path) + 1
        top = True
    else:
        top = False

    try:
        entries = os.scandir(path)
    except OSError as e:
        if top:
            raise
        _renpyvita_report_unreadable(path, e)
        return

    for de in entries:
        if de.name[0] == ".":
            continue

        try:
            is_dir = de.is_dir()
        except OSError as e:
            _renpyvita_report_unreadable(de.path, e)
            continue

        if is_dir:
            yield from walkdir(de.path, elide)
        else:
            yield de.path[elide:].replace("\\\\", "/")


_renpyvita_unreadable = []


def _renpyvita_report_unreadable(path, error):
    if path in _renpyvita_unreadable:
        return
    _renpyvita_unreadable.append(path)
    if len(_renpyvita_unreadable) <= 20:
        try:
            import _renpyvita
            _renpyvita.log("files: cannot read %s (%s); skipped" % (path, error))
        except Exception:
            pass
'''


# Game files nested deeper than the Vita opens (D-061, TEST_REPORT 7cc): the
# launcher copied them into the game's cache (app/deep_prep.c) and lists them
# in deep.txt. These two functions, compiled into renpy.loader's namespace
# (so they pickle by reference like upstream's), list each copy as Ren'Py
# lists files inside an Android APK - with no directory, so scripts load
# through renpy.loader.load - and open it, ahead of every other source.
DEEP_LOADER = '''_renpyvita_deep = {}
_renpyvita_deep_names = []


def scandirfiles_from_renpyvita_deep(add, seen):
    """RenPy-Vita: game files nested deeper than the Vita opens (D-061)."""
    for name in _renpyvita_deep_names:
        add(None, name, game_files, seen)


def load_from_renpyvita_deep(name):
    """RenPy-Vita: opens the launcher's copy of such a file."""
    path = _renpyvita_deep.get(unicodedata.normalize("NFC", name.lower()))
    if path is None:
        return None
    return open_file(path, "rb")
'''


def deep_files_load(cache_dir):
    """[(path under game/, copy)] from <cache>/deep.txt, copies that exist."""

    import os

    rows = []
    try:
        with open(cache_dir + "/deep.txt", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) != 3 or ".." in parts[0].split("/") or "/" in parts[2]:
                    continue
                path = cache_dir + "/deep/" + parts[2]
                if os.path.exists(path):
                    rows.append((parts[0], path))
    except OSError:
        pass
    return rows


def install_deep_files(renpy_pkg, cache_dir):
    """Serves the copies listed in <cache_dir>/deep.txt; returns how many."""

    import unicodedata

    rows = deep_files_load(cache_dir) if cache_dir else []
    if not rows:
        return 0
    loader = renpy_pkg.loader
    if not hasattr(loader, "load_from_renpyvita_deep"):
        exec(compile(DEEP_LOADER, "<RenPy-Vita deep files in renpy.loader>", "exec"), loader.__dict__)  # noqa: S102
    loader._renpyvita_deep.clear()
    loader._renpyvita_deep.update({unicodedata.normalize("NFC", rel.lower()): path for rel, path in rows})
    loader._renpyvita_deep_names[:] = [rel for rel, _ in rows]
    if loader.scandirfiles_from_renpyvita_deep not in loader.scandirfiles_callbacks:
        loader.scandirfiles_callbacks.append(loader.scandirfiles_from_renpyvita_deep)
    if loader.load_from_renpyvita_deep not in loader.file_open_callbacks:
        loader.file_open_callbacks.insert(0, loader.load_from_renpyvita_deep)
    return len(rows)


# FontGroup with large character ranges (D-062, TEST_REPORT 7cd). Upstream's
# FontGroup.add stores one dict entry per code point: a group given all of
# Unicode (0x0000-0x10ffff, as I Wani Hug That Gator's gui.rpy does twice)
# holds 1.1 million entries - on the Vita's 32-bit Python about 24 MiB of
# table plus 18 MiB of int keys per group, ~85 MiB of the 170 MiB heap, and
# 6 s of init. These replacements keep ranges of _renpyvita_range_min or
# more code points (without a target) as (start, end, font) ranges, consulted
# after the dict, in the order they were added; everything else is
# upstream's code. "The first add() covering a character wins" still holds:
# a character goes into the dict only when no earlier range covers it, and
# a dict entry always predates any range covering it.
FONTGROUP_RANGES = '''_renpyvita_range_min = 4096


def _renpyvita_range_font(ranges, n):
    for start, end, font in ranges:
        if start <= n <= end:
            return font
    return None


def _renpyvita_own_ranges(group):
    ranges = group.__dict__.get("_renpyvita_ranges")
    if ranges is None:
        ranges = group.__dict__["_renpyvita_ranges"] = []
    return ranges


def _renpyvita_fontgroup_add(self, font, start, end, target=None, target_increment=False):
    """RenPy-Vita: FontGroup.add, keeping large ranges as ranges (D-062)."""

    if font in renpy.config.font_name_map:
        raise Exception("FontGroup do not accept font aliases.")

    ranges = self._renpyvita_ranges

    if start is None:
        if isinstance(font, FontGroup):
            for k, v in font.map.items():
                if k not in self.map and (k is None or _renpyvita_range_font(ranges, k) is None):
                    self.map[k] = v
            if font._renpyvita_ranges:
                _renpyvita_own_ranges(self).extend(font._renpyvita_ranges)
        else:
            if None not in self.map:
                self.map[None] = font

        return self

    if not isinstance(start, int):
        start = ord(start)

    if not isinstance(end, int):
        end = ord(end)

    if target and not isinstance(target, int):
        target = ord(target)

    if end < start:
        raise Exception("In FontGroup.add, the start of a character range must be before the end of the range.")

    if target is None and end - start + 1 >= _renpyvita_range_min:
        _renpyvita_own_ranges(self).append((start, end, font))
        return self

    for i in range(start, end + 1):
        if i not in self.map and _renpyvita_range_font(ranges, i) is None:
            self.map[i] = font

            if target is not None:
                self.char_map[i] = target

                if target_increment:
                    target += 1
    return self


def _renpyvita_fontgroup_remap(self, cha, target):
    """RenPy-Vita: FontGroup.remap, aware of ranges (D-062)."""

    if isinstance(cha, (int)) or isinstance(cha, (str, bytes)) and len(cha) == 1:
        cha = (cha,)

    if not isinstance(target, int):
        target = ord(target)

    for i in cha:
        if not isinstance(i, int):
            i = ord(i)
        if not ((None in self.map) or (i in self.map) or
                _renpyvita_range_font(self._renpyvita_ranges, i) is not None):
            raise Exception("Character U+{0:04x} has no font in this FontGroup".format(i))
        if not i in self.char_map:
            # means the character has not already been remapped
            self.char_map[i] = target

    return self


def _renpyvita_fontgroup_segment(self, s):
    """RenPy-Vita: FontGroup.segment, aware of ranges (D-062)."""

    mark = 0
    pos = 0

    font = None
    old_font = None

    if self.char_map:
        s = [ord(i) for i in s]
        s = "".join(chr(self.char_map.get(i, i)) for i in s)

    ranges = self._renpyvita_ranges

    for c in s:
        n = ord(c)

        if n == 32 and font:
            pos += 1
            continue

        font = self.map.get(n, None)

        if font is None and ranges:
            font = _renpyvita_range_font(ranges, n)

        if font is None:
            font = self.map.get(None, None)

            if font is None:
                raise Exception("Character U+{0:04x} not found in FontGroup".format(n))
        if font != old_font:
            if pos:
                yield old_font, s[mark:pos]

            old_font = font
            mark = pos

        pos += 1

    if font is not None:
        yield font, s[mark:]


FontGroup._renpyvita_ranges = ()
FontGroup.add = _renpyvita_fontgroup_add
FontGroup.remap = _renpyvita_fontgroup_remap
FontGroup.segment = _renpyvita_fontgroup_segment
'''


# Half-size images in games drawn at twice the screen's resolution or more
# (D-063, TEST_REPORT 7ce). A 1920x1080 game on the Vita's 960x544 screen
# kept every image at full size in GPU memory: four times what the screen
# shows. Compiled into renpy.display.im:
#   - Cache.get: upstream's, copied from the pinned Ren'Py 8.5.3 (a host test
#     fails if upstream's changes), with two marked changes: the image cache
#     asks the texture loader for a half-size texture ("renpyvita_half",
#     native patch 0004 makes it, averaging 2x2 blocks premultiplied), and it
#     times image loads for the log;
#   - Cache._make_render: draws such a texture at twice its size, so layout
#     is unchanged (upstream's oversample mechanism in reverse);
#   - CacheEntry.size: counts the half-size texture, so the cache holds four
#     times as many such images.
# Surfaces are untouched (renpy.load_surface, im.* operations and image
# sizes still see full-size pixels); shader inputs (UnoptimizedTexture) stay
# full size. Off per game in the launcher's Options (D-064), or for every game
# with ux0:data/RenPy-Vita/images-full-size.txt (image_half_choice).
# The helpers are plain Python both engines run; Cache.get is per engine:
# IMAGE_HALF (Ren'Py 8.5.3's) and IMAGE_HALF_7 (7.8.7's, TEST_REPORT 7cv).
IMAGE_HALF_HELPERS = '''_renpyvita_half_enabled = False
_renpyvita_half_off = "images-full-size.txt"
_renpyvita_half_stats = {"loads": 0, "load_s": 0.0, "load_max": 0.0, "half": 0, "logged": 0, "since": 0.0,
                         "announced": False, "upload": [0, 0.0, 0.0, 0], "full_named": set()}
CacheEntry._renpyvita_half = None


def _renpyvita_half_wanted(image, texsurf):
    """RenPy-Vita: True to ask for a half-size texture (D-063)."""

    draw = renpy.display.draw
    per_virt = getattr(draw, "draw_per_virt", 1.0) if draw is not None else 1.0

    stats = _renpyvita_half_stats
    if not stats["announced"]:
        stats["announced"] = True
        if not _renpyvita_half_enabled:
            state = "full size (%s)" % _renpyvita_half_off
        else:
            state = "loaded at half size" if per_virt <= 0.51 else "full size"
        renpy.display.log.write("images: %s (screen pixels per game pixel %.3f; D-063)" % (state, per_virt))

    if not _renpyvita_half_enabled or per_virt > 0.51:
        return False

    w, h = texsurf.get_size()
    if isinstance(image, UnoptimizedTexture):
        # Shader and mesh inputs stay full size (D-063). A large one costs a
        # lot of GPU memory per upload (run 29: 1975x2048 tiles, 16 MB, while
        # VitaGL was out of memory, TEST_REPORT 7cj), so name it (D-067).
        if max(w, h) >= 1024 and len(stats["full_named"]) < 20:
            name = getattr(getattr(image, "image", image), "filename", None) or repr(image)[:80]
            if name not in stats["full_named"]:
                stats["full_named"].add(name)
                renpy.display.log.write("images: %s %dx%d kept at full size: a shader or mesh input "
                                        "(UnoptimizedTexture)" % (name, w, h))
        return False

    return w >= 2 and h >= 2


def _renpyvita_upload_stats():
    """[count, premultiply s, upload s, half-size count, premultiply loop s];
    the loop time exists from native patch 0007 on (D-066), 0.0 before."""

    tex = getattr(getattr(renpy, "gl2", None), "gl2texture", None)
    stats = list(getattr(tex, "_vita_upload_stats", [0, 0.0, 0.0, 0]))
    return stats + [0.0] * (5 - len(stats))


def _renpyvita_note_load(image, size, load_s, ce):
    """RenPy-Vita: image load timings for the log (D-063)."""

    stats = _renpyvita_half_stats
    stats["loads"] += 1
    stats["load_s"] += load_s
    stats["load_max"] = max(stats["load_max"], load_s)

    half = ce._renpyvita_half
    if half is not None:
        stats["half"] += 1

    if stats["logged"] < 12:
        stats["logged"] += 1
        name = getattr(image, "filename", None) or type(image).__name__
        renpy.display.log.write("images: %s %dx%d loaded in %.0f ms%s" % (
            name, size[0], size[1], load_s * 1000.0,
            ", texture %dx%d" % half if half is not None else ""))

    now = time.time()
    if not stats["since"]:
        stats["since"] = now
        stats["upload"] = _renpyvita_upload_stats()
    if now - stats["since"] < 10.0:
        return

    up = _renpyvita_upload_stats()
    prev = stats["upload"]
    n_up = up[0] - prev[0]
    renpy.display.log.write(
        "images: last %.0f s: %d loaded (file read and decode avg %.0f ms, max %.0f ms), %d at half size; "
        "%d uploaded (premultiply avg %.1f ms of which loop %.1f ms, upload avg %.1f ms, %d at half size)" % (
            now - stats["since"], stats["loads"], stats["load_s"] * 1000.0 / max(stats["loads"], 1),
            stats["load_max"] * 1000.0, stats["half"], n_up, (up[1] - prev[1]) * 1000.0 / max(n_up, 1),
            (up[4] - prev[4]) * 1000.0 / max(n_up, 1), (up[2] - prev[2]) * 1000.0 / max(n_up, 1), up[3] - prev[3]))
    stats.update(loads=0, load_s=0.0, load_max=0.0, half=0, since=now, upload=up)


def _renpyvita_texture_made(cache, image, ce, texsurf):
    """RenPy-Vita: records a texture smaller than its surface (D-063)."""

    texture = ce.texture
    if texture is None or not hasattr(texture, "get_size"):
        return

    tw, th = texture.get_size()
    sw, sh = texsurf.get_size()
    if (tw, th) == (sw, sh) or tw > sw or th > sh:
        return

    with cache.lock:
        old = ce.size()
        ce._renpyvita_half = (tw, th)
        if cache.cache.get(image) is ce:
            cache.cache_size += ce.size() - old


def _renpyvita_entry_size(self):
    """RenPy-Vita: CacheEntry.size, counting a half-size texture (D-063)."""

    half = self._renpyvita_half
    if half is None:
        if renpy.config.cache_surfaces:
            multiplier = 2.34  # 1 for the texture, 1 for the surface, .34 for mipmaps.
        else:
            multiplier = 1.34  # 1 for the texture, .34 for mipmaps.

        return int(self.bounds[2] * self.bounds[3] * multiplier)

    rv = half[0] * half[1] * 1.34
    if renpy.config.cache_surfaces:
        rv += self.bounds[2] * self.bounds[3]
    return int(rv)


def _renpyvita_make_render(ce):
    """RenPy-Vita: Cache._make_render, drawing a half-size texture at its
    image's size (D-063); upstream's code otherwise."""

    if ce._renpyvita_half is None:
        bounds = ce.bounds[:2]

        oversample = ce.what.get_oversample() or 0.001

        if oversample != 1:
            inv_oversample = 1.0 / oversample

            rv = renpy.display.render.Render(ce.width * inv_oversample, ce.height * inv_oversample)
            rv.forward = renpy.display.matrix.Matrix2D(oversample, 0, 0, oversample)
            rv.reverse = renpy.display.matrix.Matrix2D(inv_oversample, 0, 0, inv_oversample)

            bounds = tuple(round(el / oversample) for el in bounds)
        else:
            rv = renpy.display.render.Render(ce.width, ce.height)

        rv.blit(ce.texture, bounds)

        if ce.what.pixel_perfect:
            rv.add_property("pixel_perfect", True)

        if ce.bounds == (0, 0, ce.width, ce.height):
            rv.cached_texture = ce.texture

        return rv

    bx, by, bw, bh = ce.bounds
    tw, th = ce._renpyvita_half
    oversample = ce.what.get_oversample() or 0.001
    inv_oversample = 1.0 / oversample

    rv = renpy.display.render.Render(ce.width * inv_oversample, ce.height * inv_oversample)

    # The texture covers the bounds, in layout units; the child render maps
    # its texture pixels onto them (forward: layout -> texture).
    lw = bw * inv_oversample
    lh = bh * inv_oversample
    sx = tw / lw
    sy = th / lh
    child = renpy.display.render.Render(lw, lh)
    child.forward = renpy.display.matrix.Matrix2D(sx, 0, 0, sy)
    child.reverse = renpy.display.matrix.Matrix2D(1.0 / sx, 0, 0, 1.0 / sy)
    child.blit(ce.texture, (0, 0))

    if oversample != 1:
        pos = (round(bx / oversample), round(by / oversample))
    else:
        pos = (bx, by)
    rv.blit(child, pos)

    if ce.what.pixel_perfect:
        rv.add_property("pixel_perfect", True)

    if ce.bounds == (0, 0, ce.width, ce.height):
        rv.cached_texture = ce.texture

    return rv
'''

IMAGE_HALF = IMAGE_HALF_HELPERS + '''

# Upstream's Cache.get (Ren'Py 8.5.3), with the RenPy-Vita changes between
# "RenPy-Vita {" and "RenPy-Vita }".
def _renpyvita_cache_get(self, image, predict=False, texture=False, render=False):
    if render:
        texture = True

    optimize_bounds = renpy.config.optimize_texture_bounds and image.optimize_bounds

    if not isinstance(image, ImageBase):
        raise Exception(f"Expected an image of some sort, but got {image!r}.")

    if not image.cache:
        surf = image.load()
        renpy.display.render.mutated_surface(surf)
        return surf

    # First try to grab the image out of the cache without locking it.
    if ce := self.cache.get(image):
        ce.time = self.time

        if texture and (ce.texture is not None):
            if predict:
                return None

            if render:
                return self._make_render(ce)
            else:
                return ce.texture

        if ce.surf is None:
            ce = None

    # Otherwise, we load the image ourselves.
    if ce is None:
        # RenPy-Vita {
        _renpyvita_t0 = time.perf_counter()
        # RenPy-Vita }
        if not predict:
            with renpy.game.ExceptionInfo(f"While loading {image!r}:"):
                surf = image.load()
        else:
            surf = image.load()
        # RenPy-Vita {
        _renpyvita_load_s = time.perf_counter() - _renpyvita_t0
        # RenPy-Vita }

        w, h = size = surf.get_size()

        if optimize_bounds:
            bounds = tuple(surf.get_bounding_rect())
            bounds = expand_bounds(bounds, size, renpy.config.expand_texture_bounds)

            if (os := image.get_oversample()) > 1:
                bounds = ensure_bounds_divide_evenly(bounds, os)

            w = bounds[2]
            h = bounds[3]
        else:
            bounds = (0, 0, w, h)

        ce = CacheEntry(image, surf, bounds)

        with self.lock:
            if old_ce := self.cache.get(image):
                self.cache_size -= old_ce.size()

            self.cache[image] = ce
            self.cache_size += ce.size()

        if renpy.config.debug_image_cache:
            if predict:
                cache_filled = self.get_total_size() / self.cache_limit
                renpy.display.ic_log.write(f"Added {ce.what!r} ({cache_filled:.2%})")
            else:
                renpy.display.ic_log.write(f"Total Miss {ce.what!r}")

        renpy.display.render.mutated_surface(ce.surf)
    # RenPy-Vita {
    else:
        _renpyvita_load_s = None
    # RenPy-Vita }

    # Move it into the current generation.
    ce.time = self.time

    # Load the texture.
    if texture:
        if ce.texture is None:
            texsurf = ce.surf

            if ce.bounds != (0, 0, ce.width, ce.height):
                texsurf = ce.surf.subsurface(ce.bounds)
                renpy.display.render.mutated_surface(texsurf)

            # RenPy-Vita {
            _renpyvita_properties = {}

            if image.mipmap is not None:
                _renpyvita_properties["mipmap"] = image.mipmap

            if _renpyvita_half_wanted(image, texsurf):
                _renpyvita_properties["renpyvita_half"] = True

            if _renpyvita_properties:
                ce.texture = renpy.display.draw.load_texture(
                    texsurf,
                    properties=_renpyvita_properties,  # type: ignore
                )
            else:
                ce.texture = renpy.display.draw.load_texture(texsurf)

            _renpyvita_texture_made(self, image, ce, texsurf)
            # RenPy-Vita }

            # This was loaded while predicting images for immediate use,
            # so get it onto the GPU.
            if not predict and renpy.display.draw is not None:
                while renpy.display.draw.ready_one_texture():
                    pass

        if not predict:
            rv = ce.texture
        else:
            rv = None
    else:
        rv = ce.surf

    # RenPy-Vita {
    if _renpyvita_load_s is not None:
        _renpyvita_note_load(image, (ce.width, ce.height), _renpyvita_load_s, ce)
    # RenPy-Vita }

    if not renpy.config.cache_surfaces:
        if ce.surf is not None:
            renpy.display.draw.mutated_surface(ce.surf)

        ce.surf = None

    if texture and render and not predict:
        return self._make_render(ce)

    if (ce.surf is None) and (ce.texture is None):
        self.kill(ce)

    return rv


Cache.get = _renpyvita_cache_get
Cache._make_render = staticmethod(_renpyvita_make_render)
CacheEntry.size = _renpyvita_entry_size
'''

# Ren'Py 7.8.7's Cache.get (renpy/display/im.py, Python 2), with the same
# RenPy-Vita changes between "RenPy-Vita {" and "RenPy-Vita }". 7.8.7 has no
# Cache._make_render (a closure inside get, identical to 8.5.3's method
# apart from reading `image` for ce.what) and no Image mipmap property.
IMAGE_HALF_7 = IMAGE_HALF_HELPERS + '''

def _renpyvita_cache_get(self, image, predict=False, texture=False, render=False):

    # RenPy-Vita {
    make_render = _renpyvita_make_render
    # RenPy-Vita }

    if render:
        texture = True

    optimize_bounds = renpy.config.optimize_texture_bounds and image.optimize_bounds

    if not isinstance(image, ImageBase):
        raise Exception("Expected an image of some sort, but got" + repr(image) + ".")

    if not image.cache:
        surf = image.load()
        renpy.display.render.mutated_surface(surf)
        return surf

    # First try to grab the image out of the cache without locking it.
    ce = self.cache.get(image, None)

    if ce is not None:

        ce.time = self.time

        if texture and (ce.texture is not None):

            if predict:
                return None

            if render:
                return make_render(ce)
            else:
                return ce.texture

        if ce.surf is None:
            ce = None

    # Otherwise, we load the image ourselves.
    if ce is None:

        # RenPy-Vita {
        _renpyvita_t0 = time.time()
        # RenPy-Vita }

        if not predict:
            with renpy.game.ExceptionInfo("While loading %r:", image):
                surf = image.load()
        else:
            surf = image.load()

        # RenPy-Vita {
        _renpyvita_load_s = time.time() - _renpyvita_t0
        # RenPy-Vita }

        w, h = size = surf.get_size()

        if optimize_bounds:
            bounds = tuple(surf.get_bounding_rect())
            bounds = expand_bounds(bounds, size, renpy.config.expand_texture_bounds)

            if image.oversample > 1:
                bounds = ensure_bounds_divide_evenly(bounds, image.oversample)

            w = bounds[2]
            h = bounds[3]
        else:
            bounds = (0, 0, w, h)

        ce = CacheEntry(image, surf, bounds)

        with self.lock:

            old_ce = self.cache.get(image, None)

            self.cache[image] = ce
            self.cache_size += ce.size()

            if old_ce is not None:
                self.cache_size -= old_ce.size()

        if renpy.config.debug_image_cache:
            if predict:
                renpy.display.ic_log.write("Added %r (%.02f%%)", ce.what, 100.0 * self.get_total_size() / self.cache_limit)
            else:
                renpy.display.ic_log.write("Total Miss %r", ce.what)

        renpy.display.render.mutated_surface(ce.surf)

    # RenPy-Vita {
    else:
        _renpyvita_load_s = None
    # RenPy-Vita }

    # Move it into the current generation.

    ce.time = self.time

    # Load the texture.

    if texture:

        if ce.texture is None:

            texsurf = ce.surf

            if ce.bounds != (0, 0, ce.width, ce.height):
                texsurf = ce.surf.subsurface(ce.bounds)
                renpy.display.render.mutated_surface(texsurf)

            # RenPy-Vita {
            if _renpyvita_half_wanted(image, texsurf):
                ce.texture = renpy.display.draw.load_texture(texsurf, properties={"renpyvita_half": True})
            else:
                ce.texture = renpy.display.draw.load_texture(texsurf)

            _renpyvita_texture_made(self, image, ce, texsurf)
            # RenPy-Vita }

            # This was loaded while predicting images for immediate use,
            # so get it onto the GPU.
            if not predict and renpy.display.draw is not None:
                while renpy.display.draw.ready_one_texture():
                    pass

        if not predict:
            rv = ce.texture
        else:
            rv = None
    else:
        rv = ce.surf

    # RenPy-Vita {
    if _renpyvita_load_s is not None:
        _renpyvita_note_load(image, (ce.width, ce.height), _renpyvita_load_s, ce)
    # RenPy-Vita }

    if not renpy.config.cache_surfaces:

        if ce.surf is not None:
            renpy.display.draw.mutated_surface(ce.surf)

        ce.surf = None

    if texture and render and not predict:
        return make_render(ce)

    if (ce.surf is None) and (ce.texture is None):
        self.kill(ce)

    return rv


Cache.get = _renpyvita_cache_get
CacheEntry.size = _renpyvita_entry_size
'''


IMAGES_FULL_SIZE_FILE = "images-full-size.txt"


def image_half_choice(data_dir, cache_dir):
    """(half, why) for this game (D-064): full size when the player chose it
    in the launcher's Options (the file in the game's cache folder, written
    by app/picker.c) or for every game (the file in data_dir)."""

    import os

    if cache_dir and os.path.exists(os.path.join(cache_dir, IMAGES_FULL_SIZE_FILE)):
        return False, "chosen in the launcher's Options"
    if data_dir and os.path.exists(os.path.join(data_dir, IMAGES_FULL_SIZE_FILE)):
        return False, "%s/%s, for every game" % (data_dir, IMAGES_FULL_SIZE_FILE)
    return True, ""


def install_image_half(renpy_pkg, enabled, off_reason=IMAGES_FULL_SIZE_FILE):
    """Installs IMAGE_HALF into renpy.display.im (once); enabled or not.

    The same choice turns on half-size canvases (native patch 0008, D-067):
    Render.canvas() surfaces, which games draw on themselves (a drawing
    game's paper), are uploaded at half size like images."""

    im = renpy_pkg.display.im
    if not hasattr(im, "_renpyvita_cache_get"):
        # Ren'Py 7 (no Cache._make_render): 7.8.7's Cache.get (TEST_REPORT 7cv).
        source = IMAGE_HALF if hasattr(im.Cache, "_make_render") else IMAGE_HALF_7
        exec(compile(source, "<RenPy-Vita renpy.display.im half-size images>", "exec"),  # noqa: S102
             im.__dict__)
    im._renpyvita_half_enabled = bool(enabled)
    im._renpyvita_half_off = str(off_reason)
    render = getattr(renpy_pkg.display, "render", None)
    if render is not None and hasattr(render, "_renpyvita_canvas_half"):
        render._renpyvita_canvas_half = bool(enabled)
    return im._renpyvita_half_enabled


# Converted movies are smaller than their originals (D-059: at most 960x544),
# and a Movie displayable without size= is laid out at its frames' size, so a
# converted 1920x1080 movie covered a quarter of the screen (device, TEST_REPORT
# 7cd). Ren'Py already scales oversampled movies ("name@2.webm") through
# Movie.playing_oversample, set by find_oversampled() when playback starts;
# this wraps it to multiply that by converted/original width.
MOVIE_SCALE = '''import unicodedata

_renpyvita_upstream_find_oversampled = find_oversampled
# renpy.backup pickles module globals, functions by reference (module +
# qualified name): the upstream function is now found under this name.
_renpyvita_upstream_find_oversampled.__qualname__ = "_renpyvita_upstream_find_oversampled"
_renpyvita_upstream_find_oversampled.__name__ = "_renpyvita_upstream_find_oversampled"
_renpyvita_movie_scale = {}


def find_oversampled(new, filename):
    """RenPy-Vita: a converted movie is drawn at its original's size (D-062)."""

    filename = _renpyvita_upstream_find_oversampled(new, filename)

    if _renpyvita_movie_scale and isinstance(filename, str):
        name = filename.partition(">")[2] if filename.startswith("<") else filename
        scale = _renpyvita_movie_scale.get(unicodedata.normalize("NFC", name.lstrip("/").lower()))
        if scale is not None:
            new.playing_oversample = new.playing_oversample * scale

    return filename
'''


# Ren'Py 7.8.7 has neither find_oversampled nor playing_oversample: a Movie
# without size= is laid out at its texture's size (Movie.render). This wraps
# Movie.render: when the texture shown is a converted copy (the channel plays
# a name movies.txt lists), the Render is enlarged by original/converted
# width, as resize_movie() would scale it. Full-screen movies and movies with
# size= are already fitted to a box and are left alone. The upstream method
# is the wrapper's default argument, not a module global: renpy.Backup
# pickles module globals, and Python 2 pickles a function by __name__.
MOVIE_SCALE_7 = '''import unicodedata as _renpyvita_unicodedata

_renpyvita_movie_scale = {}


def _renpyvita_movie_render(self, width, height, st, at, _upstream=Movie.__dict__["render"]):
    """RenPy-Vita: a converted movie is drawn at its original's size (Ren'Py 7)."""

    rv = _upstream(self, width, height, st, at)

    if not _renpyvita_movie_scale or self.size is not None:
        return rv
    tex = texture.get(self.channel, None)
    if tex is None or tuple(rv.get_size()) != tuple(tex.get_size()):
        return rv  # not the movie's frame (start image, fallback image, nothing yet)
    name = renpy.audio.music.get_playing(self.channel)
    if not isinstance(name, (type(u""), type(""))):
        return rv
    if isinstance(name, bytes):
        name = name.decode("utf-8", "replace")
    if name.startswith("<"):
        name = name.partition(">")[2]
    scale = _renpyvita_movie_scale.get(_renpyvita_unicodedata.normalize("NFC", name.lstrip("/").lower()))
    if not scale:
        return rv
    w, h = rv.get_size()
    big = renpy.display.render.Render(w / scale, h / scale)
    big.forward = renpy.display.matrix.Matrix2D(scale, 0.0, 0.0, scale)
    big.reverse = renpy.display.matrix.Matrix2D(1.0 / scale, 0.0, 0.0, 1.0 / scale)
    big.blit(rv, (0, 0))
    return big


Movie.render = _renpyvita_movie_render
'''


def movie_scales_load(cache_dir):
    """{normalised path under game/: converted width / original width} for
    the converted movies in movies.txt that are smaller than their original."""

    import unicodedata

    scales = {}
    try:
        with _open_text(cache_dir + "/movies.txt") as f:
            for line in f:
                parts = line.rstrip("\r\n").split("\t")
                if line.startswith("#") or len(parts) != 11 or parts[4] != "conv":
                    continue
                try:
                    orig_w = int(parts[6].split("x")[0])
                    out_w = int(parts[9].split("x")[0])
                except ValueError:
                    continue
                if 0 < out_w < orig_w:
                    scales[unicodedata.normalize("NFC", parts[0].lower())] = float(out_w) / orig_w
    except (IOError, OSError):
        pass
    return scales


def install_movie_scale(renpy_pkg, cache_dir):
    """Installs MOVIE_SCALE into renpy.display.video (once) with the scales
    of this game's converted movies; returns how many."""

    video = renpy_pkg.display.video
    if hasattr(video, "find_oversampled"):  # Ren'Py 8
        if not hasattr(video, "_renpyvita_upstream_find_oversampled"):
            exec(compile(MOVIE_SCALE, "<RenPy-Vita renpy.display.video converted movie size>", "exec"),  # noqa: S102
                 video.__dict__)
    elif not hasattr(video, "_renpyvita_movie_render"):  # Ren'Py 7
        exec(compile(MOVIE_SCALE_7, "<RenPy-Vita renpy.display.video converted movie size, Ren'Py 7>",  # noqa: S102
                     "exec"), video.__dict__)
    video._renpyvita_movie_scale.clear()
    video._renpyvita_movie_scale.update(movie_scales_load(cache_dir) if cache_dir else {})
    return len(video._renpyvita_movie_scale)


# Where movie frames go (D-065, TEST_REPORT 7cg). The device log showed ~17
# frames a second decoded and converted, but only ~2 movie textures a second
# uploaded (7cf): frames Ren'Py does not read in time are dropped
# unseen by ffmedia, and no counter showed it. get_movie_texture is wrapped
# to count the new frames Ren'Py takes and the longest wait between two;
# every 10 s of movie a "movies:" line gives them with the decoder's numbers
# (_renpyvita.video_stats(), on the Vita) and the texture uploads of the
# same window (all textures, from native patch 0004's counters).
MOVIE_STATS = '''import time as _renpyvita_time

_renpyvita_upstream_get_movie_texture = get_movie_texture
# Found by renpy.backup's pickling under this name (see MOVIE_SCALE).
_renpyvita_upstream_get_movie_texture.__qualname__ = "_renpyvita_upstream_get_movie_texture"
# Python 2 (Ren'Py 7) pickles a function by __name__, not __qualname__.
_renpyvita_upstream_get_movie_texture.__name__ = "_renpyvita_upstream_get_movie_texture"
_renpyvita_movie_window = {"since": 0.0, "read": 0, "last": 0.0, "gap": 0.0, "video": None, "upload": None}


def _renpyvita_movie_counters():
    """(decoder totals or None, upload counters or None)."""

    try:
        import _renpyvita
        video = tuple(_renpyvita.video_stats())
    except Exception:
        video = None
    try:
        import renpy.gl2.gl2texture as gl2texture
        upload = tuple(gl2texture._vita_upload_stats)
        upload = upload + (0.0,) * (5 - len(upload))  # loop time: patch 0007 (D-066)
    except Exception:
        upload = None
    return video, upload


def _renpyvita_movie_report(now):
    w = _renpyvita_movie_window
    video, upload = _renpyvita_movie_counters()
    parts = ["Ren'Py took %d new frames (longest wait %.0f ms)" % (w["read"], w["gap"] * 1000.0)]
    if video is not None and w["video"] is not None:
        decoded = video[0] - w["video"][0]
        converted = video[2] - w["video"][2]
        parts.insert(0, "%d decoded (%.1f ms each), %d converted (%.1f ms each)" % (
            decoded, (video[1] - w["video"][1]) / 1000.0 / max(decoded, 1),
            converted, (video[3] - w["video"][3]) / 1000.0 / max(converted, 1)))
        parts.append("%d dropped unseen" % max(converted - w["read"], 0))
    if upload is not None and w["upload"] is not None:
        n = upload[0] - w["upload"][0]
        parts.append("%d textures uploaded in all (premultiply %.1f ms of which loop %.1f ms, upload %.1f ms each)" % (
            n, (upload[1] - w["upload"][1]) * 1000.0 / max(n, 1), (upload[4] - w["upload"][4]) * 1000.0 / max(n, 1),
            (upload[2] - w["upload"][2]) * 1000.0 / max(n, 1)))
    renpy.display.log.write("movies: last %.1f s: %s" % (now - w["since"], "; ".join(parts)))


def get_movie_texture(channel, mask_channel=None, side_mask=False, mipmap=None):
    """RenPy-Vita: upstream's, counting the frames Ren'Py takes (D-065)."""

    tex, new = _renpyvita_upstream_get_movie_texture(channel, mask_channel, side_mask, mipmap)

    w = _renpyvita_movie_window
    now = _renpyvita_time.time()
    if not w["since"] or now - w["since"] > 30.0:
        # First call, or the first after a pause between movies.
        w.update(since=now, read=0, last=0.0, gap=0.0)
        w["video"], w["upload"] = _renpyvita_movie_counters()
    if new:
        w["read"] += 1
        if w["last"]:
            w["gap"] = max(w["gap"], now - w["last"])
        w["last"] = now
    if now - w["since"] >= 10.0:
        _renpyvita_movie_report(now)
        w.update(since=now, read=0, gap=0.0)
        w["video"], w["upload"] = _renpyvita_movie_counters()
    return tex, new
'''


def install_movie_stats(renpy_pkg):
    """Installs MOVIE_STATS into renpy.display.video (once)."""

    video = renpy_pkg.display.video
    if not hasattr(video, "_renpyvita_upstream_get_movie_texture"):
        exec(compile(MOVIE_STATS, "<RenPy-Vita renpy.display.video movie frame counts>", "exec"),  # noqa: S102
             video.__dict__)
    return True


# The presplash's loading bar (renpy.display.presplash.pump_window) redraws
# at up to 24 Hz while scripts load. On the Vita each redraw (two 600x600
# software blits and a window update) takes ~30 ms, which was ~70% of a
# 158 s script load (device boot stacks, TEST_REPORT 7cd). Redrawn twice a
# second here; the calls in between only count progress, as upstream's own
# throttled calls do.
PRESPLASH_THROTTLE = '''_renpyvita_upstream_pump_window = pump_window
# Found by renpy.backup's pickling under this name (see MOVIE_SCALE).
_renpyvita_upstream_pump_window.__qualname__ = "_renpyvita_upstream_pump_window"
_renpyvita_pump_interval = 0.5
_renpyvita_pump_next = 0.0


def pump_window():
    """RenPy-Vita: the presplash redrawn at most twice a second (D-062)."""

    global pump_count, _renpyvita_pump_next

    now = time.time()
    if now < _renpyvita_pump_next:
        pump_count += 1
        return

    _renpyvita_pump_next = now + _renpyvita_pump_interval
    _renpyvita_upstream_pump_window()
'''


def install_presplash_throttle(renpy_pkg):
    """Installs PRESPLASH_THROTTLE into renpy.display.presplash, once."""

    presplash = renpy_pkg.display.presplash
    if hasattr(presplash, "_renpyvita_upstream_pump_window"):
        return False
    exec(compile(PRESPLASH_THROTTLE, "<RenPy-Vita renpy.display.presplash throttle>", "exec"),  # noqa: S102
         presplash.__dict__)
    return True


def install_fontgroup_ranges(renpy_pkg):
    """Installs FONTGROUP_RANGES into renpy.text.font, once."""

    font = renpy_pkg.text.font
    if hasattr(font, "_renpyvita_fontgroup_add"):
        return False
    code = compile(FONTGROUP_RANGES, "<RenPy-Vita renpy.text.font FontGroup ranges>", "exec")
    exec(code, font.__dict__)  # noqa: S102 - our own constant source
    return True


def install_tolerant_walkdir(renpy_pkg):
    """Replaces renpy.loader.walkdir with TOLERANT_WALKDIR, once."""

    loader = renpy_pkg.loader
    if getattr(loader, "_renpyvita_unreadable", None) is not None:
        return False
    code = compile(TOLERANT_WALKDIR, "<RenPy-Vita tolerant renpy.loader.walkdir>", "exec")
    exec(code, loader.__dict__)  # noqa: S102 - our own constant source
    return True


# Ren'Py 7.8.7's walk of the game folder (renpy/loader.py walkdir), with one
# change: each entry's type comes from the directory listing
# (_renpyvita.listdir_types, pyhost2.c: sceIoDread reports it with the name)
# instead of os.path.isdir, a stat per entry. On the Vita's memory card that
# stat costs ~15 ms: Echo's 1515 files took 28 s of its start (TEST_REPORT
# 7cq). Everything else is upstream's; tests/host/test_renpy7_native.py
# checks it against the pinned 7.8.7 source.
WALKDIR_7 = '''def walkdir(dir): # @ReservedAssignment
    """Upstream 7.8.7 walkdir; RenPy-Vita takes the entry types from the
    directory listing instead of a stat per entry."""
    import _renpyvita
    rv = [ ]

    if not os.path.exists(dir) and not renpy.config.developer:
        return rv

    for i, is_dir in _renpyvita.listdir_types(dir):
        if i[0] == ".":
            continue

        try:
            i = renpy.exports.fsdecode(i)
        except Exception:
            continue

        if is_dir:
            for fn in walkdir(dir + "/" + i):
                rv.append(i + "/" + fn)
        else:
            rv.append(i)

    return rv
'''


def install_walkdir_7(renpy_pkg):
    """WALKDIR_7 into renpy.loader of a Ren'Py 7 engine, where the host has
    listdir_types (renpy7.bin). Returns True when installed."""
    try:
        import _renpyvita
    except ImportError:
        return False
    if not hasattr(_renpyvita, "listdir_types"):
        return False
    loader = renpy_pkg.loader
    code = compile(WALKDIR_7, "<RenPy-Vita renpy.loader.walkdir (Ren'Py 7)>", "exec")
    exec(code, loader.__dict__)  # noqa: S102 - our own constant source
    return True


def install_compile_log_7(renpy_pkg):
    """Ren'Py 7: a log line for each script Ren'Py compiles from source on
    this start, and one when the game has no bytecode cache for this engine
    yet. A game made with an earlier 7.x ships .rpyc that may be out of date
    and a cache 7.8.7 does not read (cache/bytecode.rpyb; 7.8.7 reads
    bytecode-27.rpyb), so its first start compiles on the Vita for minutes
    (TEST_REPORT 7cq); these lines tell that from a hang."""
    script = renpy_pkg.script.Script
    if getattr(script, "_renpyvita_compile_log", False):
        return
    orig_load_file = script.load_file
    orig_init_bytecode = script.init_bytecode
    counts = {"compiled": 0}

    def load_file(self, dir, fn):  # noqa: A002 - upstream's names
        if dir is not None and (fn.endswith(".rpy") or fn.endswith(".rpym")):
            counts["compiled"] += 1
            live("boot: compiling %s (%d this start): its .rpyc is missing or out of date; Ren'Py writes a new one"
                 % (fn, counts["compiled"]))
        return orig_load_file(self, dir, fn)

    def init_bytecode(self):
        orig_init_bytecode(self)
        if not self.bytecode_oldcache:
            live("boot: no bytecode cache for this engine yet (game/cache/bytecode-27.rpyb): Ren'Py compiles the "
                 "game's Python on this start and saves the cache for the next")

    script.load_file = load_file
    script.init_bytecode = init_bytecode
    script._renpyvita_compile_log = True


# Ren'Py loads every script of a game at start and keeps it in memory, and
# Ren'Py 7's statements are large (each a Python object with its own
# __dict__): Summertime Saga's 26.7 MB of .rpyc became ~541 MB of Python
# objects, Echo's 8.8 MB ~91 MB (TEST_REPORT 7cq, 32-bit estimates). A game
# whose scripts cannot fit fails after minutes of loading; this check stops
# it at once with a reason the picker shows (R7-5). The factor is the low
# end measured (10x the .rpyc bytes), so only games that cannot fit even
# then are refused; above a third of the limit it is only logged.
SCRIPT_MEMORY_FACTOR = 10


class ScriptsTooLarge(Exception):
    pass


_script_check = {"reason": None}


def game_script_bytes(renpy_pkg, script):
    """Bytes of the game's compiled scripts (.rpyc, or .rpy when there is no
    .rpyc), from the archive indexes and the game folder, renpy/common
    excluded. Uses script.script_files (Script.scan_script_files)."""
    import os

    common = os.path.normpath(renpy_pkg.config.commondir or "") if renpy_pkg.config.commondir else None
    sizes = {}
    for prefix, index in renpy_pkg.loader.archives:
        for name, entries in index.items():
            if name.endswith((".rpyc", ".rpy")):
                sizes[name] = sum(e[1] for e in entries)
    total = 0
    for fn, dir in script.script_files:  # noqa: A001 - upstream's names
        if dir is None:
            total += sizes.get(fn + ".rpyc", sizes.get(fn + ".rpy", 0))
            continue
        if common and os.path.normpath(dir) == common:
            continue
        for ext in (".rpyc", ".rpy"):
            path = os.path.join(dir, fn + ext)
            if os.path.exists(path):
                total += os.path.getsize(path)
                break
    return total


PAGING_WARNING = ("This game requires more RAM than the Vita has. RenPy-Vita will try to go around this "
                  "limitation, but the game might be slower as a result.")


def install_script_size_check(renpy_pkg, limit_mb):
    """Ren'Py 7: after Script.scan_script_files, estimate the memory the
    game's scripts will take; when even the low estimate exceeds limit_mb
    (the Python heap), turn on script paging (SCRIPT PAGING below) and show
    the owner's warning on the starting screen (TEST_REPORT 7cw). It used to
    refuse such games (R7-5)."""
    script = renpy_pkg.script.Script
    if getattr(script, "_renpyvita_size_check", False):
        return
    orig_scan = script.scan_script_files

    def scan_script_files(self):
        import os
        orig_scan(self)
        size = game_script_bytes(renpy_pkg, self)
        estimate = size * SCRIPT_MEMORY_FACTOR / 1048576.0
        live("boot: the game's scripts: %.1f MB compiled, at least %.0f MB in memory (limit %d MB)"
             % (size / 1048576.0, estimate, limit_mb))
        big = os.environ.get("RENPY_VITA_BIG_HEAP") == "1"
        if estimate > limit_mb or big or os.environ.get("RENPY_VITA_PAGING") == "1":
            if not big and estimate > limit_mb * BIG_HEAP_RESTART_RATIO and request_big_heap(renpy_pkg, restart=True):
                return  # not reached: renpy7.bin starts again
            # Big-heap games are the ones whose init itself is large: few
            # files kept while it runs (TEST_REPORT 7cy: Summertime Saga 223
            # MB with a quarter of the heap, 199 with 8 MB; 7cz: 4 MB).
            budget = int(os.environ.get("RENPY_VITA_PAGING_MB", "0") or 0) or (4 if big else max(8, limit_mb // 4))
            enable_script_paging(renpy_pkg, self, budget)
            live("boot: script paging on: game scripts stay loaded up to about %d MB, the rest is loaded "
                 "when the game reaches it (TEST_REPORT 7cw)%s" % (budget, "; big-heap mode" if big else ""))
            show_starting_note(PAGING_WARNING)
        elif estimate > limit_mb / 3.0:
            live("boot: a large script for the Vita: memory may run short in long sessions")

    script.scan_script_files = scan_script_files
    script._renpyvita_size_check = True


# Big-heap mode (TEST_REPORT 7cy): renpy7.bin gives Python ~60 MiB more of
# the Vita's RAM (platform/vita/heap.c) for a game whose cache holds this
# marker. Written when the scripts are far over the heap (then renpy7.bin
# starts again at once, before init can run out of memory) or when init
# left the heap more than BIG_HEAP_AFTER_INIT full (for the next start).
BIG_HEAP_MARKER = "renpyvita-bigheap.txt"
BIG_HEAP_RESTART_RATIO = 1.25
BIG_HEAP_AFTER_INIT = 0.70


def request_big_heap(renpy_pkg, restart):
    """Writes the marker; with restart, asks renpy7.bin to start again (only
    the first time: a marker already there means the bigger heap could not
    be had, and the game carries on). Returns False when it carries on."""
    import io
    import os
    path = os.path.join(renpy_pkg.config.gamedir, "cache", BIG_HEAP_MARKER)
    existed = os.path.exists(path)
    try:
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(u"RenPy-Vita: this game needs the big Python heap (TEST_REPORT 7cy)\n")
    except Exception as exc:  # noqa: BLE001 - the normal heap then
        live("boot: big-heap marker not written: %r" % (exc,))
        return False
    if not restart or existed:
        live("boot: big-heap marker %s; the next start of this game gets the bigger heap"
             % ("kept" if existed else "written"))
        return False
    try:
        import _renpyvita
        relaunch = getattr(_renpyvita, "relaunch", None)
    except Exception:  # noqa: BLE001 - the host twin
        relaunch = None
    if relaunch is None:
        return False
    live("boot: this game's scripts are far over the Python heap: starting again with the bigger heap")
    relaunch()
    return False


def show_starting_note(text):
    """Redraws renpy7.bin's starting screen with `text` (the screen stays
    until Ren'Py's first frame). Nothing where the host has no such call."""
    try:
        import _renpyvita
        note = getattr(_renpyvita, "starting_note", None)
        if note is not None:
            note(text)
    except Exception as exc:  # noqa: BLE001 - the warning is only shown
        live("boot: starting screen note not shown: %r" % (exc,))


# ---- SCRIPT PAGING (Ren'Py 7, TEST_REPORT 7cw) ------------------------------
#
# Ren'Py keeps every statement of every script file in memory for the whole
# session (Script.namemap, the translator's maps, Script.all_stmts). Games
# whose statements cannot fit (Summertime Saga; Butterfly Soup's 21 languages
# of dialogue) page them instead:
#
# - Every game file is loaded once at start, as upstream does, so its init
#   code, screens, styles and early code run as usual. Files are kept while
#   their estimated size fits the budget; the statements of the others are
#   dropped right after loading ("paged out"). What init needs survives:
#   Script.initcode holds Init blocks (their chains end in None), and the
#   statements kept elsewhere for later (creator-defined statements' init,
#   translate python/style blocks) are kept as copies whose `next` is None,
#   so they do not hold the rest of their file.
# - The maps keep small markers instead of statements: labels in namemap,
#   dialogue identifiers in the translator. Statement names that are not
#   labels are (the .rpy file's name, time, serial) tuples; they are dropped
#   from namemap and found again through their first element.
# - Looking up a marker (a jump or call, a return, rollback, loading a save,
#   a line of dialogue in another language) reads the file's .rpyc again
#   (game folder or archive) and rebuilds its statements, bytecode and maps
#   ("paged in"). Least recently used files are paged out over the budget,
#   never the one the game is running in. Statements still in use (the
#   running chain) stay alive until the game leaves them.
# - Translations to other languages are chained to the dialogue they follow
#   when they are looked up, not at load (both may be paged).
# - Expressions compile when first used (from the bytecode cache), not at
#   load; Script.all_stmts (lint and the script editor) is off.
#
# The budget is in estimated memory (compiled size x SCRIPT_MEMORY_FACTOR).

# PAGING INDEX (TEST_REPORT 7cy): game/cache/renpyvita-paging.json. Every
# file is read at the first start; a file whose loading runs nothing (no init
# code, early code, translation blocks or `rpy python` flags: most story
# files, every other language's dialogue) is recorded with its labels,
# statement-name prefixes, dialogue identifiers, size estimate and digest,
# and the archive place or file sizes and times it was read from. On later
# starts such a file, unchanged, is registered from the index and not read
# (Butterfly Soup read all 195 files at each start: 110 s). The digest goes
# into Script.digest as if read (the screen analysis cache checks it).
PAGING_INDEX_FILE = "renpyvita-paging.json"
# INIT CACHE (TEST_REPORT 7dc). Most of a big game's files cannot be skipped
# by the index because they define something (Summertime Saga: 1,534 of
# 1,625 files; every `define`, `image`, `screen`, `layeredimage` is init
# code), so each start read, decompressed and unpickled every one of them,
# 135 s on the Vita, to keep only their init statements. A file whose
# loading ran init code and nothing else (no early code, translation blocks
# or `rpy python` flags) now has those statements pickled once into
# game/cache/renpyvita-init.bin (Ren'Py's own pickle, zlib level 1): an Init
# block's statements (`(priority, block[0])`, chained to the end of their
# block) and the copies of user statements (`(priority, execute_init)`), and
# the load-time work of its statements (early_execute: the stores Python,
# Transform and Default create, the Define statements; a file with
# `python early` is read as before). On later starts such a file, unchanged
# (the same check as the index), gets its markers from the index, its early
# work replayed and its init entries from that pickle, at its place in the
# load order; its Python blocks get their bytecode as when read
# (update_bytecode). The entry keeps the pickle's offset, length and
# md5; a pickle that does not match is ignored and the file read.
INIT_CACHE_FILE = "renpyvita-init.bin"
PAGING_INDEX_FORMAT = 3  # 3: "runs", the statement names (TEST_REPORT 7db)


def binascii_hexlify(b):
    import binascii
    rv = binascii.hexlify(b)
    return rv.decode("ascii") if not isinstance(rv, str) else rv


def binascii_unhexlify(s):
    import binascii
    return binascii.unhexlify(s.encode("ascii") if not isinstance(s, bytes) else s)


def _name_runs(names):
    """A file's statement names (filename, stamp, serial), and the ones
    Ren'Py adds at load (filename, stamp, serial, "translate" or
    "end_translate"), as runs of serials: a list of [filename, stamp,
    first, last, suffix] ("" for none), or None when a name has another
    shape. Tells whether a name is in a paged-out file without reading it
    (TEST_REPORT 7db: a save made by an older version of the game names
    statements that are gone, and Ren'Py's rollback asks has_label until
    one exists)."""
    by = {}
    for name in names:
        if not isinstance(name, tuple):
            continue
        if len(name) == 3:
            suffix = ""
        elif len(name) == 4 and isinstance(name[3], str):
            suffix = name[3]
        else:
            return None
        if not isinstance(name[2], int):
            return None
        by.setdefault((name[0], name[1], suffix), []).append(name[2])
    rv = []
    for (name0, stamp, suffix), serials in sorted(by.items()):
        serials.sort()
        first = last = serials[0]
        for v in serials[1:]:
            if v > last + 1:
                rv.append([name0, stamp, first, last, suffix])
                first = v
            last = v
        rv.append([name0, stamp, first, last, suffix])
    return rv


def _in_runs(runs, name):
    """name (3 or 4 items) in _name_runs' runs."""
    serial = name[2]
    suffix = name[3] if len(name) == 4 else ""
    for name0, stamp, first, last, sfx in runs:
        if first <= serial <= last and name0 == name[0] and stamp == name[1] and sfx == suffix:
            return True
    return False


def _translator_blocks(tr):
    return sum(len(l) for table in (tr.block, tr.early_block, tr.python) for l in table.values())


def _paging_index_path(renpy_pkg):
    import os
    return os.path.join(renpy_pkg.config.gamedir, "cache", PAGING_INDEX_FILE)


def _paging_index_header(renpy_pkg):
    return {"format": PAGING_INDEX_FORMAT, "renpy": getattr(renpy_pkg, "version_only", "")}


def engine_release(version):
    """The Ren'Py release a version string names, without the build tag:
    the Vita's engine says "7.8.7.25031702+unofficial" (packed from the
    pinned tree), the same release from renpy.org says "7.8.7.25031702".
    Caches written by either are the same (PREPARED FILES)."""
    return (version or "").split("+", 1)[0]


def _paging_index_matches(header, renpy_pkg):
    """An index written by this engine release in this format, on the Vita
    or by the PC preparation (PREPARED FILES)."""
    mine = _paging_index_header(renpy_pkg)
    return (isinstance(header, dict) and header.get("format") == mine["format"] and
            engine_release(header.get("renpy")) == engine_release(mine["renpy"]))


def load_paging_index(renpy_pkg):
    import io
    import json
    try:
        with io.open(_paging_index_path(renpy_pkg), "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001 - no index yet: every file is read
        return {}
    if not _paging_index_matches(data.get("header"), renpy_pkg):
        live("paging: start index from another engine or format; every file is read this start")
        return {}
    return data.get("files", {})


def save_paging_index(renpy_pkg, files):
    import io
    import json
    import os
    path = _paging_index_path(renpy_pkg)
    try:
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        text = json.dumps({"header": _paging_index_header(renpy_pkg), "files": files}, ensure_ascii=True)
        if not isinstance(text, type(u"")):
            text = text.decode("ascii")
        with io.open(path + ".new", "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.exists(path):
            os.remove(path)
        os.rename(path + ".new", path)
        live("paging: start index saved (%d files can be skipped next start)"
             % sum(1 for e in files.values() if e.get("skip")))
    except Exception as exc:  # noqa: BLE001 - every file is read next start
        live("paging: start index not saved: %r" % (exc,))


class _DigestTap(object):
    """Script.digest, remembering the last update (a file's digest)."""

    def __init__(self, md5):
        self._md5 = md5
        self.last = None

    def update(self, data):
        self.last = data
        self._md5.update(data)

    def digest(self):
        return self._md5.digest()

    def hexdigest(self):
        return self._md5.hexdigest()

    def copy(self):
        return self._md5.copy()


class _PagedFile(object):
    """A script file whose statements can be dropped and read again."""

    __slots__ = ("dir", "rpyc", "filename", "cost", "stmts", "names", "translates", "ltranslates",
                 "loads", "label", "runs")

    def __init__(self, dir, rpyc, filename, cost):  # noqa: A002 - upstream's names
        self.dir = dir
        self.rpyc = rpyc
        self.filename = filename
        self.cost = cost
        self.stmts = None
        self.names = None
        self.translates = None
        self.ltranslates = None
        self.loads = 0
        self.label = rpyc
        self.runs = None  # _name_runs; None: unknown, the file is read to check

    def __repr__(self):
        return "<paged %s%s>" % (self.rpyc, " resident" if self.stmts is not None else "")


class _ScriptPager(object):

    def __init__(self, renpy_pkg, script, budget_mb):
        self.renpy = renpy_pkg
        self.script = script
        self.budget = budget_mb * 1048576.0
        self.resident = []          # _PagedFile, least recently used first
        self.by_name0 = {}          # name[0] -> [_PagedFile]
        self.loading = None         # (dir, fn) in load_appropriate_file
        self.stats = {"files": 0, "paged_out": 0, "page_ins": 0, "page_in_s": 0.0, "evictions": 0,
                      "skipped": 0, "cached": 0, "cache_written": 0}
        # The start index (see PAGING INDEX): entries read at enable time,
        # entries for this start, and the one the current load produced.
        self.index_old = {}
        self.index_new = {}
        self.last_entry = None
        self.init_read = None       # open INIT_CACHE_FILE, for reading
        self.init_write = None      # open INIT_CACHE_FILE, for appending

    # -- residency ------------------------------------------------------

    def resident_cost(self):
        return sum(f.cost for f in self.resident)

    def touch(self, f):
        if self.resident and self.resident[-1] is f:
            return
        try:
            self.resident.remove(f)
        except ValueError:
            pass
        self.resident.append(f)

    def running_files(self):
        """The files of the statement the game is at (never paged out)."""
        rv = set()
        try:
            current = self.renpy.game.context().current
        except Exception:  # noqa: BLE001 - no context yet
            return rv
        if isinstance(current, tuple) and current:
            for f in self.by_name0.get(current[0], ()):
                rv.add(id(f))
        return rv

    def after_init(self):
        """Init is done: the budget from what is free in the heap (a quarter
        of it, at most the start budget), and the big-heap marker for the
        next start when init used most of the heap (TEST_REPORT 7cy)."""
        try:
            import _renpyvita
            size, used, big = _renpyvita.heap_info()
        except Exception:  # noqa: BLE001 - the host twin: the budget stays
            return
        free = max(0, size - used)
        new = min(self.budget, max(4 * 1048576.0, free / 4.0))
        live("paging: init done, heap %.0f of %.0f MiB in use%s; files stay loaded up to %.0f MB (was %.0f)"
             % (used / 1048576.0, size / 1048576.0, " (big-heap mode)" if big else "", new / 1048576.0,
                self.budget / 1048576.0))
        self.budget = new
        self.make_room(None)
        if not big and size and used > size * BIG_HEAP_AFTER_INIT:
            request_big_heap(self.renpy, restart=False)

    def make_room(self, keep):
        running = None
        while self.resident_cost() > self.budget:
            if running is None:
                running = self.running_files()
            victim = None
            for f in self.resident:
                if f is not keep and id(f) not in running:
                    victim = f
                    break
            if victim is None:
                return
            self.page_out(victim)
            self.stats["evictions"] += 1

    def page_out(self, f):
        if f.runs is None and f.names:
            f.runs = _name_runs(f.names)
        f.stmts = f.names = f.translates = f.ltranslates = None
        try:
            self.resident.remove(f)
        except ValueError:
            pass

    def page_in(self, f):
        """Reads f's statements again; returns f. Not while Ren'Py predicts
        (its loader refuses to open files then, and prediction should not
        stall the game): _NotResident, which lookups report as missing."""
        if f.stmts is not None:
            self.touch(f)
            return f
        renpy = self.renpy
        if renpy.display.predict.predicting:
            raise _NotResident(f.rpyc)
        import time
        script = self.script
        t0 = time.time()
        saved = (script.all_pycode, script.all_pyexpr, script.record_pycode)
        script.all_pycode = []
        script.all_pyexpr = []
        script.record_pycode = True
        try:
            for attempt in (0, 1):
                data, stmts = script.load_file(f.dir, f.rpyc)
                if data is None or stmts is None:
                    raise Exception("RenPy-Vita script paging: could not read %s again" % f.rpyc)
                nodes = self.fix_and_collect(stmts, f.filename)
                # Ren'Py reads slot 2 (dialogue already wrapped in Translate
                # statements) and silently falls back to slot 1 when that
                # fails, out of memory for instance; it then wraps the
                # dialogue again and, since this file's identifiers are
                # already registered, names them "<id>_1": lookups fail
                # later (TEST_REPORT 7de, KeyError
                # school_bissette_challenge_531e0de7_1). Read again after a
                # collection; stop clearly if it happens twice.
                tr = script.translator
                odd = [n.identifier for n in nodes
                       if (type(n) is renpy.ast.Translate or type(n) is renpy.ast.TranslateSay) and
                       n.language is None and not dict.__contains__(tr.default_translates, n.identifier)]
                if not odd:
                    break
                if attempt:
                    raise Exception("RenPy-Vita script paging: %s read again with other dialogue identifiers "
                                    "(%s): out of memory?" % (f.rpyc, odd[0]))
                import gc
                live("paging: %s read again with %d unknown dialogue identifiers (%s); reading it once more"
                     % (f.rpyc, len(odd), odd[0]))
                del data, stmts, nodes
                script.all_pycode = []
                script.all_pyexpr = []
                gc.collect()
            renpy.ast.chain_block(stmts, None)
            script.all_pyexpr = []
            script.update_bytecode()
        finally:
            script.all_pycode, script.all_pyexpr, script.record_pycode = saved
        self.index(f, stmts, nodes)
        base = getattr(renpy.ast.Node.analyze, "__func__", renpy.ast.Node.analyze)
        for n in nodes:
            if getattr(type(n).analyze, "__func__", type(n).analyze) is not base:
                try:
                    n.analyze()
                except Exception:  # noqa: BLE001 - analysis only marks constants
                    pass
        f.loads += 1
        dt = time.time() - t0
        self.stats["page_ins"] += 1
        self.stats["page_in_s"] += dt
        self.touch(f)
        self.make_room(f)
        if self.stats["page_ins"] <= 20 or self.stats["page_ins"] % 50 == 0:
            live("paging: read %s again in %.0f ms (%d statements; %d files loaded, %.1f of %.1f MB; "
                 "%d reads so far, %d paged out)" % (f.rpyc, dt * 1000.0, len(nodes), len(self.resident),
                                                     self.resident_cost() / 1048576.0, self.budget / 1048576.0,
                                                     self.stats["page_ins"], self.stats["evictions"]))
        return f

    # -- loading ---------------------------------------------------------

    def fix_and_collect(self, stmts, filename):
        """Script.finish_load's filename fix for renamed .rpyc files, and
        the flat list of statements (get_children)."""
        nodes = []
        for i in stmts:
            i.get_children(nodes.append)
        if filename is not None and nodes:
            fn = self.renpy.lexer.elide_filename(filename)
            if not nodes[0].filename.lower().endswith(fn.lower()):
                if fn[-1] != "c":
                    fn += "c"
                for i in nodes:
                    i.filename = fn
        return nodes

    def index(self, f, stmts, nodes):
        ast = self.renpy.ast
        names = {}
        translates = {}
        ltranslates = {}
        for n in nodes:
            names[n.name] = n
            if type(n) is ast.Translate or type(n) is ast.TranslateSay:
                if n.language is None:
                    translates[n.identifier] = n
                else:
                    ltranslates[n.identifier, n.language] = n
        f.stmts = stmts
        f.names = names
        f.translates = translates
        f.ltranslates = ltranslates

    def rpyc_cost(self, dir, fn):  # noqa: A002 - upstream's names
        """(the .rpyc's logical name, its estimated memory), or None when
        there is no .rpyc to read again (e.g. it could not be written)."""
        import os
        rpyc = fn + ".rpyc" if not fn.endswith("c") else fn
        size = None
        if dir is None:
            for prefix, index in self.renpy.loader.archives:
                entries = index.get(rpyc)
                if entries:
                    size = sum(e[1] for e in entries)
                    break
        else:
            path = os.path.join(dir, rpyc)
            if os.path.exists(path):
                size = os.path.getsize(path)
        if size is None:
            return None
        return rpyc, size * SCRIPT_MEMORY_FACTOR

    def after_finish_load(self, stmts, initcode, init_before, analysis_before, filename, tr_before=0):
        """Called by Script.finish_load once upstream has registered the
        file. Decides to keep it or page it out."""
        import os
        renpy = self.renpy
        script = self.script
        if not stmts or self.loading is None:
            return
        dir, fn = self.loading  # noqa: A001 - upstream's names
        common = renpy.config.commondir
        if dir is not None and common and os.path.normpath(dir) == os.path.normpath(common):
            return
        found = self.rpyc_cost(dir, fn)
        if found is None:
            live("paging: %s has no .rpyc to read again; kept loaded" % fn)
            return
        rpyc, cost = found
        f = _PagedFile(dir, rpyc, filename, cost)
        self.stats["files"] += 1

        nodes = []
        for i in stmts:
            i.get_children(nodes.append)
        ids = set(id(n) for n in nodes)
        for n in nodes:
            name = n.name
            if isinstance(name, tuple) and name:
                lst = self.by_name0.setdefault(name[0], [])
                if not lst or lst[-1] is not f:
                    lst.append(f)

        # Statements kept for later must not hold the rest of the file.
        import copy
        for k in range(init_before, len(initcode)):
            prio, what = initcode[k]
            owner = getattr(what, "__self__", None)
            if owner is not None and id(owner) in ids:
                twin = copy.copy(owner)
                twin.next = None
                initcode[k] = (prio, getattr(twin, what.__name__))
        tr = script.translator
        for table in (tr.block, tr.early_block, tr.python):
            for lang, lst in table.items():
                for k, n in enumerate(lst):
                    if id(n) in ids:
                        twin = copy.copy(n)
                        twin.next = None
                        lst[k] = twin
        tr.file_translates.clear()
        tr.chain_worklist = []

        # The start index: a file whose loading ran nothing (no init code,
        # early code, translation blocks or `rpy python` flags) can be
        # registered from the index on later starts without being read.
        ast = renpy.ast
        skip = (len(initcode) == init_before and _translator_blocks(tr) == tr_before and
                not any(getattr(n, "early_execute", None) for n in nodes) and
                not any(type(n).__name__ == "RPY" for n in nodes))
        labels = [n.name for n in nodes if not isinstance(n.name, tuple)]
        names0 = sorted(set(n.name[0] for n in nodes if isinstance(n.name, tuple) and n.name))
        # Name runs for the start index's files; the others get theirs when
        # paged out or first asked about (has_name): ~10% of loading here.
        runs = None
        ids = []
        lids = []
        for n in nodes:
            if type(n) is ast.Translate or type(n) is ast.TranslateSay:
                if n.language is None:
                    ids.append(n.identifier)
                else:
                    lids.append([n.identifier, n.language])
        if skip:
            f.runs = runs = _name_runs([n.name for n in nodes])
        self.last_entry = {"skip": skip, "rpyc": rpyc, "cost": cost, "filename": filename,
                           "labels": labels, "names0": names0, "ids": ids, "lids": lids, "runs": runs}
        # The init cache: files whose loading ran init code, and early work
        # it can replay (init_rows), and nothing else.
        if (not skip and len(initcode) > init_before and _translator_blocks(tr) == tr_before and
                not any(type(n).__name__ == "RPY" for n in nodes) and
                os.environ.get("RENPY_VITA_INIT_CACHE", "1") == "1"):
            loc = self.write_init(initcode[init_before:], nodes)
            if loc is not None:
                self.last_entry["init"] = loc

        # Other languages' dialogue (tl/<language>/) is needed only once a
        # player picks that language: paged out from the start.
        tl = rpyc.replace("\\", "/").startswith("tl/") and not rpyc.replace("\\", "/").startswith("tl/None/")
        if not tl and self.resident_cost() + cost <= self.budget:
            # Kept: its statements stay registered as upstream left them,
            # and the maps learn the file for a later page-out.
            self.index(f, stmts, nodes)
            self.resident.append(f)
            self.register(f, nodes, keep=True)
        else:
            del script.need_analysis[analysis_before:]
            self.register(f, nodes, keep=False)
            self.stats["paged_out"] += 1

    def check_key(self, dir, rpyc):  # noqa: A002 - upstream's names
        """What a file's index entry must match: its place in an archive,
        or the sizes and times of the .rpyc and its sources."""
        import os
        if dir is None:
            for prefix, index in self.renpy.loader.archives:
                entries = index.get(rpyc)
                if entries:
                    return ["archive", prefix, [list(e[:2]) for e in entries]]
            return None
        rv = ["folder"]
        base = rpyc[:-1] if rpyc.endswith("c") else rpyc
        for path in (os.path.join(dir, rpyc), os.path.join(dir, base), os.path.join(dir, base[:-4] + "_ren.py")):
            try:
                st = os.stat(path)
                rv.append([os.path.basename(path), st.st_size, int(st.st_mtime)])
            except OSError:
                rv.append(None)
        return rv

    # -- the init cache (INIT CACHE) ----------------------------------------

    def pickle_functions(self):
        """(dumps, loads): Ren'Py's own (renpy.compat.pickle, protocol 2)."""
        mod = getattr(getattr(self.renpy, "compat", None), "pickle", None)
        if mod is not None:
            return mod.dumps, mod.loads
        import pickle
        return (lambda o: pickle.dumps(o, 2)), pickle.loads

    def init_cache_path(self):
        import os
        return os.path.join(self.renpy.config.gamedir, "cache", INIT_CACHE_FILE)

    def init_rows(self, entries, nodes):
        """What write_init saves for one file, or None when the file's
        loading did something the cache cannot replay. Upstream's
        finish_load also calls early_execute on every statement that has
        one, in file order: Python, Transform and Default create their store
        (replayed as ("store", name)); Define creates its store and may set
        an early config variable (replayed by calling it on the saved
        statement, which an Init block always holds); EarlyPython runs code
        (not cached)."""
        rows = []
        for prio, what in entries:
            owner = getattr(what, "__self__", None)
            if owner is not None:
                rows.append((prio, "m", owner, what.__name__))
            else:
                rows.append((prio, "n", what))
        saved = set()
        for prio, what in entries:
            n = getattr(what, "__self__", None)
            if n is not None:
                n.get_children(lambda x: saved.add(id(x)))
                continue
            if not hasattr(what, "get_children"):
                return None  # not a statement: nothing to save it by
            n = what
            while n is not None and id(n) not in saved:
                n.get_children(lambda x: saved.add(id(x)))
                n = n.next
        early = []
        for n in nodes:
            if not getattr(n, "early_execute", None):
                continue
            kind = type(n).__name__
            if kind == "Define" and id(n) in saved:
                early.append(("call", n))
            elif kind in ("Python", "Transform", "Default") and isinstance(getattr(n, "store", None), str):
                early.append(("store", n.store))
            else:
                return None
        return {"v": 2, "init": rows, "early": early}

    def write_init(self, entries, nodes):
        """Appends one file's init entries (and early work, init_rows);
        returns [offset, length, md5, count], or None when they cannot be
        saved."""
        import hashlib
        import os
        import zlib
        rows = self.init_rows(entries, nodes)
        if rows is None:
            self.stats["not_cacheable"] = self.stats.get("not_cacheable", 0) + 1
            return None
        try:
            dumps = self.pickle_functions()[0]
            blob = zlib.compress(dumps(rows), 1)
            if self.init_write is None:
                path = self.init_cache_path()
                if not os.path.isdir(os.path.dirname(path)):
                    os.makedirs(os.path.dirname(path))
                self.init_write = open(path, "ab")
            self.init_write.seek(0, 2)
            offset = self.init_write.tell()
            self.init_write.write(blob)
        except Exception as exc:  # noqa: BLE001 - the file is read at every start then
            if self.stats.get("cache_failed", 0) < 5:
                live("paging: init cache: entries not saved: %r" % (exc,))
            self.stats["cache_failed"] = self.stats.get("cache_failed", 0) + 1
            return None
        self.stats["cache_written"] += 1
        return [offset, len(blob), hashlib.md5(blob).hexdigest(), len(rows["init"])]

    def read_init(self, loc):
        """The init entries saved by write_init, or None."""
        import hashlib
        import zlib
        try:
            loads = self.pickle_functions()[1]
            offset, length, md5, count = loc
            if self.init_write is not None:
                self.init_write.flush()
            if self.init_read is None:
                self.init_read = open(self.init_cache_path(), "rb")
            self.init_read.seek(offset)
            blob = self.init_read.read(length)
            if len(blob) != length or hashlib.md5(blob).hexdigest() != md5:
                return None
            script = self.script
            saved = loads(zlib.decompress(blob))
            if not isinstance(saved, dict) or saved.get("v") != 2 or len(saved["init"]) != count:
                return None
            rows = saved["init"]
            for kind, what in saved["early"]:  # as finish_load, in file order
                if kind == "call":
                    what.early_execute()
                else:
                    self.renpy.python.create_store(what)
            rv = []
            for row in rows:
                if row[1] == "m":
                    rv.append((row[0], getattr(row[2], row[3])))
                else:
                    rv.append((row[0], row[2]))
            # As finish_load: the Python blocks just unpickled get their
            # bytecode; expressions compile when first used (as paging does).
            script.all_pyexpr = []
            script.update_bytecode()
            return rv
        except Exception as exc:  # noqa: BLE001 - the file is read instead
            if self.stats.get("cache_bad", 0) < 5:
                live("paging: init cache: entry not used: %r" % (exc,))
            self.stats["cache_bad"] = self.stats.get("cache_bad", 0) + 1
            return None

    def close_init_cache(self, index):
        """End of load_script: closes the cache file; rewritten without the
        entries no longer referenced once they are most of it."""
        import os
        for name in ("init_read", "init_write"):
            f = getattr(self, name)
            if f is not None:
                try:
                    f.close()
                except Exception:  # noqa: BLE001 - nothing to do
                    pass
                setattr(self, name, None)
        path = self.init_cache_path()
        try:
            size = os.path.getsize(path)
        except OSError:
            return
        used = [e for e in index.values() if e.get("init")]
        kept = sum(e["init"][1] for e in used)
        if size <= 2 * kept + (1 << 20):
            return
        try:
            with open(path, "rb") as src, open(path + ".new", "wb") as dst:
                for e in sorted(used, key=lambda e: e["init"][0]):
                    src.seek(e["init"][0])
                    blob = src.read(e["init"][1])
                    e["init"] = [dst.tell()] + list(e["init"][1:])
                    dst.write(blob)
            os.remove(path)
            os.rename(path + ".new", path)
            live("paging: init cache rewritten: %.1f -> %.1f MB" % (size / 1048576.0, kept / 1048576.0))
        except Exception as exc:  # noqa: BLE001 - entries then fail their md5 and files are read
            live("paging: init cache not rewritten: %r" % (exc,))

    def register_from_index(self, dir, entry):  # noqa: A002 - upstream's names
        """A file not read this start: its markers from the index."""
        f = _PagedFile(dir, entry["rpyc"], entry.get("filename"), entry["cost"])
        runs = entry.get("runs")
        if runs is not None:
            f.runs = [tuple(r) for r in runs]
        script = self.script
        nm = script.namemap
        tr = script.translator
        for label in entry["labels"]:
            dict.__setitem__(nm, label, f)
        for name0 in entry["names0"]:
            lst = self.by_name0.setdefault(name0, [])
            lst.append(f)
        for ident in entry["ids"]:
            dict.__setitem__(tr.default_translates, ident, f)
        for ident, lang in entry["lids"]:
            dict.__setitem__(tr.language_translates, (ident, lang), f)
            tr.languages.add(lang)
        self.stats["files"] += 1
        self.stats["paged_out"] += 1
        self.stats["skipped"] += 1
        return f

    def register(self, f, nodes, keep):
        """Points the maps at f: markers for labels and dialogue, and the
        file's other names dropped (found through name[0])."""
        ast = self.renpy.ast
        script = self.script
        nm = script.namemap
        tr = script.translator
        for n in nodes:
            name = n.name
            if isinstance(name, tuple):
                if dict.get(nm, name) is n:
                    dict.__delitem__(nm, name)
            elif dict.get(nm, name) is n:
                dict.__setitem__(nm, name, f)
            if type(n) is ast.Translate or type(n) is ast.TranslateSay:
                if n.language is None:
                    if dict.get(tr.default_translates, n.identifier) is n:
                        dict.__setitem__(tr.default_translates, n.identifier, f)
                elif dict.get(tr.language_translates, (n.identifier, n.language)) is n:
                    dict.__setitem__(tr.language_translates, (n.identifier, n.language), f)

    # -- lookups -----------------------------------------------------------

    def resolve(self, f, table, key):
        self.page_in(f)
        return getattr(f, table).get(key)

    def known(self, f):
        """Whether a marker counts as present for `in` (never reads)."""
        return f.stmts is not None or not self.renpy.display.predict.predicting

    def has_name(self, name):
        """`name in namemap` for a tuple name that is not stored: exact,
        from the file's statements or its name runs (a file without runs
        is read; false while predicting unless its file is loaded)."""
        if not (isinstance(name, tuple) and name):
            return False
        predicting = self.renpy.display.predict.predicting
        for f in self.by_name0.get(name[0], ()):
            if f.stmts is None:
                if predicting:
                    continue
                if f.runs is not None and len(name) in (3, 4):
                    if _in_runs(f.runs, name):
                        return True
                    continue
                self.page_in(f)
            if name in f.names:
                return True
        return False

    def lookup_name(self, name):
        """A tuple name that is not in namemap: through its file."""
        if not (isinstance(name, tuple) and name):
            return None
        for f in self.by_name0.get(name[0], ()):
            if f.stmts is not None:
                node = f.names.get(name)
                if node is not None:
                    self.touch(f)
                    return node
        for f in self.by_name0.get(name[0], ()):
            if f.stmts is None:
                node = self.resolve(f, "names", name)
                if node is not None:
                    return node
        return None


class _NotResident(KeyError):
    """A paged file was needed while Ren'Py predicts (see page_in)."""


class _PagedNameMap(dict):
    """Script.namemap with paged entries (see SCRIPT PAGING)."""

    pager = None

    def __getitem__(self, key):
        try:
            v = dict.__getitem__(self, key)
        except KeyError:
            v = self.pager.lookup_name(key) if self.pager is not None else None
            if v is None:
                raise
            return v
        if type(v) is _PagedFile:
            v = self.pager.resolve(v, "names", key)
            if v is None:
                raise KeyError(key)
        return v

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key):
        if dict.__contains__(self, key):
            v = dict.__getitem__(self, key)
            return type(v) is not _PagedFile or self.pager.known(v)
        return self.pager is not None and self.pager.has_name(key)

    has_key = __contains__

    def values(self):
        return [self[k] for k in list(self.keys())]

    def items(self):
        return [(k, self[k]) for k in list(self.keys())]

    def itervalues(self):
        return iter(self.values())

    def iteritems(self):
        return iter(self.items())


class _PagedTranslates(dict):
    """The translator's default_translates / language_translates with paged
    entries."""

    pager = None
    table = "translates"

    def __getitem__(self, key):
        v = dict.__getitem__(self, key)
        if type(v) is _PagedFile:
            v = self.pager.resolve(v, self.table, key)
            if v is None:
                raise KeyError(key)
        return v

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def values(self):
        return [self[k] for k in list(self.keys())]

    def items(self):
        return [(k, self[k]) for k in list(self.keys())]

    def itervalues(self):
        return iter(self.values())

    def iteritems(self):
        return iter(self.items())


def _paged_lookup_translate(self, identifier, alternate=None):
    """ScriptTranslator.lookup_translate (7.8.7) with paging: a translation is
    chained to the dialogue it replaces when it is looked up (both may have
    been read again since the start)."""
    import renpy
    identifier = identifier.replace('.', '_')
    language = renpy.game.preferences.language
    tl = None
    if language is not None:
        tl = self.language_translates.get((identifier, language), None)
        if (tl is None) and alternate:
            tl = self.language_translates.get((identifier, alternate), None)
    if tl is not None:
        default = self.default_translates.get(identifier, None)
        if default is not None:
            if isinstance(tl, renpy.ast.TranslateSay):
                tl.chain(default.after)
            else:
                renpy.ast.chain_block(tl.block, default.after)
    if tl is None:
        tl = self.default_translates[identifier]
    if isinstance(tl, renpy.ast.TranslateSay):
        return tl
    else:
        return tl.block[0]


# Lazy layered images (TEST_REPORT 7cx). Ren'Py 7's layered images build
# every attribute's displayable when the image is defined (Layer.apply_format:
# format_function -> renpy.displayable, plus a Transform when the attribute
# has properties). Summertime Saga defines 62,204 attributes: 46,766
# Transforms and ~61,000 ImageReferences at start, ~120 MB of a 32-bit heap,
# most of them never shown. With paging on, apply_format only records the
# layered image, and the displayable is built the first time `image` is read
# (get_displayable, when the image is shown or predicted). An error in an
# attribute's image (a missing file) then appears when it is shown, not at
# start.

_LAZY_LAYER_WHAT = {
    "Attribute": lambda self: ("Attribute ({!r}, {!r})".format(self.group, self.attribute),
                               dict(group=self.group, variant=self.variant, attribute=self.raw_attribute)),
    "Condition": lambda self: ("Condition ({})".format(self.condition), dict(group=None, attribute=None)),
    "Always": lambda self: ("Always", dict(group=None, attribute=None)),
}


class _LazyImageName(object):
    """An image name for renpy.displayable when the layer is first shown
    (RawAttributeGroup's `auto` attributes, see LAYERED_AUTO_7)."""

    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name


def _lazy_layer_get(self):
    d = self.__dict__
    pending = d.get("_renpyvita_lazy")
    if pending is not None:
        ai, raw = pending
        what, kw = _LAZY_LAYER_WHAT[self._renpyvita_kind](self)
        if type(raw) is _LazyImageName:
            import renpy
            raw = renpy.easy.displayable(raw.name)
        del d["_renpyvita_lazy"]
        d["_renpyvita_image"] = self.wrap(ai.format(what, image=raw, **kw))
    return d.get("_renpyvita_image")


def _lazy_layer_set(self, value):
    self.__dict__.pop("_renpyvita_lazy", None)
    self.__dict__["_renpyvita_image"] = value


def _lazy_raw_get(self):
    d = self.__dict__
    return d["_renpyvita_raw"] if "_renpyvita_raw" in d else d.get("attribute")


def _lazy_raw_set(self, value):
    self.__dict__["_renpyvita_raw"] = value


# Attribute values that most of the 62,204 attributes share, moved to the
# class (TEST_REPORT 7cx): each instance then keeps a small __dict__ of what
# differs (group, names, the lazy image) instead of its own empty lists and
# dicts. The layer code only reads these (at, if_all/if_any/if_not, the
# argument dicts), never changes them in place.
_LAZY_DEFAULT_NAMES = frozenset(("at", "if_all", "if_any", "if_not", "group_args", "transform_args",
                                 "default", "variant"))
_LAZY_LAYER_DEFAULTS = (("at", ()), ("if_all", ()), ("if_any", ()), ("if_not", ()),
                        ("group_args", {}), ("transform_args", {}), ("default", False), ("variant", None))


def _make_lazy_apply_format(kind):
    def apply_format(self, ai):
        # One entry for the pending work, raw_attribute only when it differs
        # (a prefix): Python 2 dicts of up to five entries stay small.
        d = self.__dict__
        raw = d.pop("_renpyvita_image", None)
        d["_renpyvita_lazy"] = (ai, raw)
        if "_renpyvita_raw" in d and d["_renpyvita_raw"] == d.get("attribute"):
            del d["_renpyvita_raw"]
        x = d.pop("_renpyvita_x", None)
        if x is not None:
            x = tuple(_LAZY_LAYER_DEFAULTS[i][1] if _lazy_is_default(v) else v for i, v in enumerate(x))
            if any(v is not _LAZY_LAYER_DEFAULTS[i][1] for i, v in enumerate(x)):
                d["_renpyvita_x"] = x
        small = {}
        for k, v in d.items():
            small[k] = v
        self.__dict__ = small
    return apply_format


def _lazy_is_default(v):
    # Store code makes RevertableList/RevertableDict, subclasses.
    return v is None or v is False or (isinstance(v, (list, tuple, dict)) and not v)


def _make_lazy_field(i):
    """at, if_all, ... (see _LAZY_LAYER_DEFAULTS): one tuple per instance
    (`_renpyvita_x`) holding the fields that differ, defaults otherwise."""
    default = _LAZY_LAYER_DEFAULTS[i][1]

    def get(self):
        x = self.__dict__.get("_renpyvita_x")
        return default if x is None else x[i]

    def set(self, value):
        d = self.__dict__
        x = d.get("_renpyvita_x")
        if type(x) is not list:
            x = list(x) if x is not None else [v for _, v in _LAZY_LAYER_DEFAULTS]
            d["_renpyvita_x"] = x
        x[i] = value

    return property(get, set)


# RawAttributeGroup.execute of Ren'Py 7.8.7 (renpy/common/00layeredimage.rpy),
# compiled into store.layeredimage, with two changes: an `auto` attribute
# gets its image name, not renpy.displayable(name) (Summertime Saga: 60,458
# ImageReferences at start); and the names that start with the group's
# pattern come from _images_with_prefix instead of a walk of every image
# name (TEST_REPORT 7dc). test_vita_launcher checks the copy.
LAYERED_AUTO_7 = """
def execute(self):

    properties = { k : eval(v) for k, v in self.properties.items() }

    auto = properties.pop("auto", False)
    variant = properties.get("variant", None)
    multiple = properties.pop("multiple", False)

    rv = [ ]

    if multiple:
        group = None
    else:
        group = self.group

    for i in self.children:
        rv.extend(i.execute(group=group, group_properties=properties))

    if auto:
        seen = set(i.raw_attribute for i in rv)
        pattern = self.image_name.replace(" ", "_")  + "_" + self.group + "_"

        if variant:
            pattern += variant + "_"

        for i in _renpyvita_images_with_prefix(pattern):

            if i.startswith(pattern):
                rest = i[len(pattern):]
                attrs = rest.split()

                if len(attrs) == 1:
                    if attrs[0] not in seen:
                        rv.append(Attribute(group, attrs[0], _RenpyVitaLazyName(i), **properties))

    return rv
"""


# Image files as displayables (renpy.display.im.Image), compacted with paging
# on (TEST_REPORT 7cy): Summertime Saga makes 27,326 of them at start (its
# image definitions and Ren'Py's automatic ones), every one with the same
# values for ten of its thirteen attributes. Those values move to the class
# and each instance keeps filename, identity and style (a Python 2 dict of
# three entries instead of a 32-slot table). Equality, hashing and saves read
# attributes (Object.__getstate__ copies vars(); a value missing on load is
# the class's).
_IMAGE_SHARED = (("_tooltip", None), ("cache", True), ("default", False), ("dpi", 96), ("focus_name", None),
                 ("is_svg", False), ("optimize_bounds", True), ("oversample", 1), ("pixel_perfect", False),
                 ("rle", None))


def install_compact_images(renpy_pkg):
    im = getattr(getattr(renpy_pkg, "display", None), "im", None)
    cls = getattr(im, "Image", None)
    if cls is None or getattr(cls, "_renpyvita_compact", False):
        return False
    orig = cls.__init__
    for name, value in _IMAGE_SHARED:
        setattr(cls, name, value)

    def __init__(self, *args, **kwargs):
        orig(self, *args, **kwargs)
        d = self.__dict__
        if type(self) is not cls:
            return
        small = {}
        for k, v in d.items():
            for name, value in _IMAGE_SHARED:
                if k == name and type(v) is type(value) and v == value:
                    break
            else:
                small[k] = v
        if len(small) < len(d):
            self.__dict__ = small

    cls.__init__ = __init__
    cls._renpyvita_compact = True
    return True


def _skip_analysis_cache():
    """renpy.pyanalysis.load_cache with paging on (see enable_script_paging)."""


class _NoStoreDict(dict):
    """A cache that keeps nothing (the analysis caches after init, 7cx)."""

    def __setitem__(self, key, value):
        pass


# Image names by prefix (TEST_REPORT 7dc). Each `auto` attribute group
# walked every image name defined so far (renpy.list_images()): Summertime
# Saga's layered images are defined after ~27,000 image names, and these
# walks were 78% of its 220 s of init code on the Vita (player alone 34 s).
# During init Ren'Py only appends to that list (display.image.image_names;
# main.run sorts it once init is over), so a sorted index of (name, position)
# grows with it, and the names with a prefix come back in the list's order,
# repeats included: what the walk found. Outside init, or for names that do
# not compare (mixed str/unicode in Python 2), the walk.
_IMAGE_PREFIX = {"list": None, "n": 0, "sorted": [], "last": None}


def _images_with_prefix(pattern):
    import bisect
    import renpy

    names = renpy.display.image.list_images()
    st = _IMAGE_PREFIX
    try:
        if not renpy.game.context().init_phase:
            raise TypeError("not in init")
        for attempt in (0, 1):
            if (attempt or st["list"] is not names or len(names) < st["n"] or
                    (st["n"] and names[st["n"] - 1] is not st["last"])):
                st.update(list=names, n=0, sorted=[], last=None)
            k = st["n"]
            srt = st["sorted"]
            if len(names) > k:
                if len(names) - k > len(srt) // 8:
                    srt.extend((names[j], j) for j in range(k, len(names)))
                    srt.sort()
                else:
                    for j in range(k, len(names)):
                        bisect.insort(srt, (names[j], j))
                st["n"] = len(names)
                st["last"] = names[-1]
            lo = bisect.bisect_left(srt, (pattern,))
            hits = []
            moved = False
            while lo < len(srt) and srt[lo][0].startswith(pattern):
                name, j = srt[lo]
                moved = moved or names[j] != name  # the list was reordered
                hits.append(j)
                lo += 1
            if not moved:
                break
        else:
            raise TypeError("image names keep changing")
    except (TypeError, UnicodeError):
        st.update(list=None, n=0, sorted=[], last=None)
        return [i for i in names if i.startswith(pattern)]
    hits.sort()
    return [names[j] for j in hits]


def install_lazy_layeredimage(renpy_pkg):
    """Makes store.layeredimage's Attribute, Condition and Always lazy (see
    above). Returns True when installed."""
    li = getattr(renpy_pkg.store, "layeredimage", None)
    if li is None:
        return False
    done = False
    for kind in ("Attribute", "Condition", "Always"):
        cls = getattr(li, kind, None)
        if cls is None or getattr(cls, "_renpyvita_lazy", False):
            continue
        # Existing instances (none before init) keep a plain image.
        cls.image = property(_lazy_layer_get, _lazy_layer_set)
        cls.apply_format = _make_lazy_apply_format(kind)
        cls._renpyvita_kind = kind
        if kind == "Attribute":
            cls.raw_attribute = property(_lazy_raw_get, _lazy_raw_set)
        for i, (name, value) in enumerate(_LAZY_LAYER_DEFAULTS):
            setattr(cls, name, _make_lazy_field(i))
        cls._renpyvita_lazy = True
        done = True
    raw = getattr(li, "RawAttributeGroup", None)
    if done and raw is not None and not getattr(raw, "_renpyvita_lazy", False):
        ns = li.__dict__ if hasattr(li, "__dict__") else vars(li)
        ns["_RenpyVitaLazyName"] = _LazyImageName
        ns["_renpyvita_images_with_prefix"] = _images_with_prefix
        before = ns.get("execute", None)
        exec(compile(LAYERED_AUTO_7, "<RenPy-Vita lazy layered images>", "exec"), ns)  # noqa: S102
        raw.execute = ns.pop("execute")
        if before is not None:
            ns["execute"] = before
        raw._renpyvita_lazy = True
    return done


# Showing a layered image (Ren'Py 7, TEST_REPORT 7da). Upstream's
# LayeredImage._duplicate, run for every show, hide and expression change,
# walks every attribute of the image twice and every layer once: a rollback-
# logged set.discard and a check of `default` per attribute, a
# get_displayable call per layer. Summertime Saga's characters have up to
# thousands of attributes (62,204 in all); on the Vita one show took seconds,
# 83% of the in-game freezes (5 minutes in 14). The index below is built once
# per image: attribute names, the defaults, the variants, and the layers by
# attribute name. An Attribute layer (with upstream's get_displayable) shows
# nothing unless its attribute is in the set, so only the layers of the
# chosen attributes and the other layers are asked, in their order. Results
# are the same; the index is rebuilt if layers are added (LayeredImage.add).
class _LayerIndex(object):
    __slots__ = ("key", "names", "defaults", "variants", "layers_all", "by_name", "others")

    def layers(self, attributes):
        by_name = self.by_name
        pos = list(self.others)
        for name in attributes:
            p = by_name.get(name)
            if p is not None:
                pos.extend(p)
        pos.sort()
        layers = self.layers_all
        return [layers[i] for i in pos]


def _make_layer_index_getter(attribute_cls):
    import weakref

    stock = attribute_cls.get_displayable
    stock = getattr(stock, "__func__", stock)
    cache = weakref.WeakKeyDictionary()

    def build(li, key):
        ix = _LayerIndex()
        ix.key = key
        attrs = li.attributes
        ix.names = frozenset(a.attribute for a in attrs)
        ix.defaults = tuple(a.attribute for a in attrs if a.default)
        ix.variants = frozenset(a.variant for a in attrs if a.variant)
        ix.layers_all = tuple(li.layers)
        by_name = {}
        others = []
        for i, layer in enumerate(ix.layers_all):
            f = getattr(type(layer), "get_displayable", None)
            if isinstance(layer, attribute_cls) and getattr(f, "__func__", f) is stock:
                by_name.setdefault(layer.attribute, []).append(i)
            else:
                others.append(i)
        ix.by_name = dict((k, tuple(v)) for k, v in by_name.items())
        ix.others = tuple(others)
        return ix

    def get(li):
        key = (id(li.attributes), len(li.attributes), id(li.layers), len(li.layers))
        try:
            ix = cache.get(li)
        except TypeError:  # not weak-referenceable: no cache
            return build(li, key)
        if ix is None or ix.key != key:
            ix = build(li, key)
            cache[li] = ix
        return ix

    return get


# LayeredImage._duplicate and _choose_attributes of Ren'Py 7.8.7
# (renpy/common/00layeredimage.rpy), compiled into store.layeredimage, with
# the attribute and layer walks replaced by the index above (TestLayerIndex
# checks the copy against upstream).
LAYERED_FAST_7 = """
def _duplicate(self, args):

    name = " ".join(args.name + tuple(args.args))

    attributes = set(args.args)
    unknown = set(args.args)
    banned = self.get_banned(attributes)

    index = _renpyvita_layer_index(self)
    unknown.difference_update(index.names)
    attributes.update([i for i in index.defaults if i not in banned])

    if self.attribute_function:
        attributes = set(self.attribute_function(attributes))

        unknown = set([i[1:] if i.startswith('-') else i for i in attributes])

        unknown.difference_update(index.names)
        unknown.difference_update(index.variants)

    rv = Fixed(**self.fixed_args)

    offer_screen = self.offer_screen
    if offer_screen is None:
        offer_screen = config.layeredimage_offer_screen
    if offer_screen:
        rv._offer_size = (config.screen_width, config.screen_height)

    for i in index.layers(attributes):
        d = i.get_displayable(attributes)

        if d is not None:

            if d._duplicatable:
                d = d._duplicate(None)

            rv.add(d)

    if unknown and args.lint:
        args = args.copy()
        args.args = tuple(unknown)
        args.extraneous()

    if unknown and config.developer:

        message = [" ".join(args.name), "unknown attributes:", " ".join(sorted(unknown))]

        text = Text(
            "\\n".join(message),
            size=16,
            xalign=0.5,
            yalign=0.5,
            textalign=0.5,
            color="#fff",
            outlines=[ (1, "#0008", 0, 0) ],
        )

        rv = Fixed(rv, text, fit_first=True)

    rv = At(rv, *self.at)

    if self.transform_args:
        rv = Transform(child=rv, **self.transform_args)

    return rv

def _choose_attributes(self, tag, required, optional):

    rv = list(required)

    required = set(required)
    banned = self.get_banned(required)
    both = required & banned

    if both:
        raise Exception("The attributes for {} conflict: {}".format(tag, " ".join(both)))

    # The set of all available attributes.
    available_attributes = _renpyvita_layer_index(self).names

    if optional is not None:
        optional = set(optional) & available_attributes
        rv.extend(optional - required - banned)

    # If there is an unknown attribute.
    if set(rv) - available_attributes:
        return None

    return tuple(rv)
"""


def install_fast_layeredimage(renpy_pkg):
    """Ren'Py 7: LayeredImage._duplicate and _choose_attributes through the
    layer index (see above). Upstream's stay on the class as
    _renpyvita_upstream_*. Returns True when installed."""
    li = getattr(renpy_pkg.store, "layeredimage", None)
    cls = getattr(li, "LayeredImage", None)
    attribute_cls = getattr(li, "Attribute", None)
    if cls is None or attribute_cls is None:
        return False
    if getattr(cls, "_renpyvita_fast", False):
        return True
    ns = li.__dict__ if hasattr(li, "__dict__") else vars(li)
    ns["_renpyvita_layer_index"] = _make_layer_index_getter(attribute_cls)
    before = dict((k, ns[k]) for k in ("_duplicate", "_choose_attributes") if k in ns)
    exec(compile(LAYERED_FAST_7, "<RenPy-Vita layered image index>", "exec"), ns)  # noqa: S102
    cls._renpyvita_upstream_duplicate = cls.__dict__["_duplicate"]
    cls._renpyvita_upstream_choose_attributes = cls.__dict__["_choose_attributes"]
    cls._duplicate = ns.pop("_duplicate")
    cls._choose_attributes = ns.pop("_choose_attributes")
    ns.update(before)
    cls._renpyvita_fast = True
    return True


def fast_layers_start():
    """config.display_start_callbacks entry (Ren'Py 7): the layer index."""
    import renpy

    if getattr(getattr(getattr(renpy.store, "layeredimage", None), "LayeredImage", None), "_renpyvita_fast", False):
        return
    try:
        if install_fast_layeredimage(renpy):
            live("boot: layered images: shows go through an attribute index (TEST_REPORT 7da)")
    except Exception as exc:  # noqa: BLE001 - upstream's walk then
        live("boot: layered image index not installed: %r" % (exc,))


def fast_layers_register_module():
    """fast_layers_start as an importable module's function: renpy.backup
    pickles renpy.config, a function by reference (see
    overlay_register_module)."""
    import sys
    import types

    name = "_renpyvita_layers"
    mod = sys.modules.get(name)
    if mod is None:
        # Once per process: a second copy of this file (renpy_check runs it
        # more than once) keeps the first one's function, which config may
        # already hold.
        mod = types.ModuleType(name)
        fast_layers_start.__module__ = name
        mod.fast_layers_start = fast_layers_start
        sys.modules[name] = mod
    for f in (deferred_prepare_screens, deferred_style_rebuild, vita_free_memory, fast_round, loose_transfn,
              deferred_change_language, screen_clip_render_screen, focus_touch_hover, focus_touch_unhover,
              focus_pad_nearest, focus_pad_before_interact, focus_pad_take_focuses, predict_slice_idle_frame,
              prepare_post_init):
        if not hasattr(mod, f.__name__):
            f.__module__ = name
            setattr(mod, f.__name__, f)
    return mod


# DEFERRED SCREEN PREPARATION (TEST_REPORT 7db). Ren'Py 7 prepares every
# screen (parses, analyses and compiles each screen expression) in main.run
# and again in each style rebuild outside init: Summertime Saga's start did
# it four times (main.run, change_language's two rebuilds, the style
# preferences' first update), 39 s each on the Vita: 168 s of a 583 s start.
# Here the rebuilds only mark the screens unprepared, as upstream's rebuild
# does during init, and main.run leaves them unprepared: Interface.interact
# prepares them (core.interact_core: prepare_screens() before the scene is
# built) with the final styles and language, once. A rebuild requested from
# an interact callback (the style preferences) restarts the interaction
# before anything is drawn, as upstream; the restart prepares the screens.
# SCREEN EXPRESSION CACHE (TEST_REPORT 7dc, 7dd). A screen preparation pass
# parses every screen expression (py2analysis ccache.ast_eval_literal: C
# parse plus three Python walks of the tree) and compiles it
# (slast.compile_expr): Summertime Saga, 13,139 parses and 11,410 compiles,
# ~70% of a pass that took 45 s on the Vita. Upstream keeps the parses in
# its analysis cache (cache/py2analysis.rpyb), loaded whole at every start;
# paging turned that off (43 MiB at once, TEST_REPORT 7cz). Here a pass uses
# game/cache/renpyvita-screens.bin: per expression, under upstream's key
# (expression, file, line) plus the file's compile flags, the parse result
# pickled, and the code compiled from it (marshal). Code is reused only for
# the exact tree the parse cache just returned (same object, among the last
# few), compiled under the same file and flags.
#
# Memory (7dd: the first version kept every tree of the pass and every
# record until the pass ended, ~20 MiB, and the heap ran out at the main
# menu): the file is read in one piece (6 MB, a block of its own outside
# the Python heap, heap.c LARGE_MIN); the heap holds an index of key
# hashes to places in it; each record keeps its full key, compared when
# read. A new file is written, record by record, only by a pass that had to
# parse something; the records it reused are copied from the old file.
SCREEN_CACHE_FILE = "renpyvita-screens.bin"
SCREEN_CACHE_RECENT = 32


def _screen_cache_header():
    """Format 4: the same on every build of Python 2.7 and of this Ren'Py
    release, so a file the PC preparation writes is read on the Vita
    (PREPARED FILES). Format 3 named the interpreter's full sys.version
    (build date and compiler); _screen_cache_old_header() still reads those."""
    import sys
    import renpy
    return repr(("renpyvita-screens", 4, "%d.%d.%d" % tuple(sys.version_info[:3]),
                 engine_release(getattr(renpy, "version_only", "")), getattr(renpy.script, "MAGIC", b"")))


def _screen_cache_old_header():
    import sys
    import renpy
    return repr(("renpyvita-screens", 3, sys.version, getattr(renpy, "version_only", ""),
                 getattr(renpy.script, "MAGIC", b"")))


def _screen_cache_digest(key):
    # Python's own hash of the key tuple (no randomisation in Python 2), as
    # the Vita's 32-bit interpreter computes it: Python 2's string, int and
    # tuple hashes wrap in a C long, and the low 32 bits of a 64-bit build's
    # value are the 32-bit build's, so a 64-bit PC's hash is cut to them
    # (signed, and -1 stands for -2 as in CPython). The same on the Vita.
    # Two keys with the same digest only make one of them a miss (records
    # keep their full key).
    h = hash(key) & 0xFFFFFFFF
    if h >= 0x80000000:
        h -= 0x100000000
    return -2 if h == -1 else h


class _ScreenCacheFile(object):
    """renpyvita-screens.bin: header line, records (marshal of (key,
    payload)), index (marshal of {digest: (offset, length)}), 8-byte index
    offset."""

    def __init__(self, path, header, old_headers=()):
        import marshal
        import struct
        self.path = path
        self.header = header.encode("utf-8") + b"\n"
        self.data = b""
        self.index = {}
        try:
            with open(path, "rb") as f:
                data = f.read()
            heads = [self.header] + [h.encode("utf-8") + b"\n" for h in old_headers]
            first = data[:data.find(b"\n") + 1] if b"\n" in data else b""
            if first in heads and len(data) >= len(first) + 8:
                at = struct.unpack("<q", data[-8:])[0]
                index = marshal.loads(data[at:-8])
                if isinstance(index, dict):
                    self.data, self.index = data, index
        except Exception:  # noqa: BLE001 - an empty cache
            self.data, self.index = b"", {}
        self.out = None
        self.out_index = {}
        self.reused = []     # digests read before the first write

    def get(self, key):
        import marshal
        d = _screen_cache_digest(key)
        place = self.index.get(d)
        if place is None:
            return None
        raw = self.data[place[0]:place[0] + place[1]]
        rec_key, payload = marshal.loads(raw)
        if rec_key != key:
            return None
        if self.out is not None:
            self._write(d, raw)
        else:
            self.reused.append(d)
        return payload

    def put(self, key, payload):
        import marshal
        import os
        d = _screen_cache_digest(key)
        if self.out is None:
            if not os.path.isdir(os.path.dirname(self.path)):
                os.makedirs(os.path.dirname(self.path))
            self.out = open(self.path + ".new", "wb", 1 << 20)
            self.out.write(self.header)
            for r in self.reused:
                place = self.index[r]
                self._write(r, self.data[place[0]:place[0] + place[1]])
            self.reused = []
        self._write(d, marshal.dumps((key, payload)))

    def _write(self, d, raw):
        if d in self.out_index:
            return
        self.out_index[d] = (self.out.tell(), len(raw))
        self.out.write(raw)

    def close(self):
        """Ends the pass: the new file replaces the old one (written only
        when something was parsed). Returns True when it was written."""
        import marshal
        import os
        import struct
        self.data, self.index = b"", {}
        if self.out is None:
            return False
        at = self.out.tell()
        self.out.write(marshal.dumps(self.out_index))
        self.out.write(struct.pack("<q", at))
        self.out.close()
        self.out = None
        self.out_index = {}
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rename(self.path + ".new", self.path)
        return True


def _screen_cache_run(prepare):
    """Runs prepare() (upstream's prepare_screens) with the cache."""
    import marshal
    import os
    import renpy

    pa = getattr(renpy, "py2analysis", None) or getattr(renpy, "pyanalysis", None)
    cc = getattr(pa, "ccache", None)
    slast = renpy.sl2.slast
    pickle = renpy.compat.pickle
    path = os.path.join(renpy.config.gamedir, "cache", SCREEN_CACHE_FILE)
    try:
        cache = _ScreenCacheFile(path, _screen_cache_header(), (_screen_cache_old_header(),))
    except Exception as exc:  # noqa: BLE001 - upstream's pass then
        live("screens: expression cache not used: %r" % (exc,))
        return prepare()
    verify = os.environ.get("RENPY_VITA_SCREEN_CACHE_VERIFY") == "1"
    st = {"hits": 0, "misses": 0, "bad": 0, "failed": False}
    recent = []  # (tree, key) of the last trees handed out
    orig_ael = cc.ast_eval_literal
    orig_ce = slast.compile_expr

    def flags_for(filename):
        return renpy.python.new_compile_flags | renpy.python.file_compiler_flags.get(filename, 0)

    def store(key, payload):
        if st["failed"]:
            return
        try:
            cache.put(key, payload)
        except Exception as exc:  # noqa: BLE001 - parsed again next time
            st["failed"] = True
            live("screens: expression cache not saved: %r" % (exc,))

    def ael(expr):
        if isinstance(expr, renpy.ast.PyExpr):
            key = (u"%s" % expr, expr.filename, expr.linenumber, getattr(expr, "py", None), flags_for(expr.filename))
        else:
            key = (u"%s" % expr, None, None, None, flags_for(None))
        rv = None
        try:
            blob = cache.get(("ast",) + key)
            if blob is not None:
                rv = pickle.loads(blob)
                st["hits"] += 1
        except Exception:  # noqa: BLE001 - parsed below
            rv = None
            st["bad"] += 1
        if rv is not None and verify:
            fresh = orig_ael(expr)
            import ast
            if (ast.dump(fresh[0], include_attributes=True) != ast.dump(rv[0], include_attributes=True) or
                    fresh[1] != rv[1]):
                live("screens: cache VERIFY parse differs: %r" % (key,))
        if rv is None:
            rv = orig_ael(expr)
            st["misses"] += 1
            try:
                blob = pickle.dumps(rv)
            except Exception:  # noqa: BLE001 - not cached
                blob = None
            if blob is not None:
                store(("ast",) + key, blob)
        recent.append((rv[0], key))
        if len(recent) > SCREEN_CACHE_RECENT:
            del recent[0]
        return rv

    def ce(loc, node):
        key = None
        for tree, k in reversed(recent):
            if tree is node:
                key = k
                break
        if key is None:
            return orig_ce(loc, node)
        ckey = ("code",) + key + (loc[0], flags_for(loc[0]))
        try:
            blob = cache.get(ckey)
            if blob is not None:
                code = marshal.loads(blob)
                if verify and marshal.dumps(orig_ce(loc, node)) != blob:
                    live("screens: cache VERIFY code differs: %r" % (ckey,))
                return code
        except Exception:  # noqa: BLE001 - compiled below
            st["bad"] += 1
        code = orig_ce(loc, node)
        try:
            blob = marshal.dumps(code)
        except Exception:  # noqa: BLE001 - not cached
            blob = None
        if blob is not None:
            store(ckey, blob)
        return code

    cc.ast_eval_literal = ael
    slast.compile_expr = ce
    try:
        return prepare()
    finally:
        cc.ast_eval_literal = orig_ael
        slast.compile_expr = orig_ce
        del recent[:]
        try:
            written = cache.close()
        except Exception as exc:  # noqa: BLE001 - parsed again next time
            written = False
            live("screens: expression cache not saved: %r" % (exc,))
        live("screens: expression cache: %d parses from the cache, %d parsed%s%s (TEST_REPORT 7dc)"
             % (st["hits"], st["misses"], ", %d unreadable" % st["bad"] if st["bad"] else "",
                "; saved" if written else ""))


def deferred_prepare_screens():
    """renpy.display.screen.prepare_screens (see DEFERRED SCREEN
    PREPARATION): not from main.run; timed."""
    import sys
    import time
    import renpy

    state = fast_layers_register_module().deferred_screens
    if renpy.display.screen.prepared:
        return state["prepare"]()
    caller = sys._getframe(1).f_code
    if caller.co_name == "run" and caller.co_filename.replace("\\", "/").rsplit("/", 1)[-1].startswith("main.py"):
        state["deferred"] += 1
        return None
    t0 = time.time()
    try:
        if state.get("expression_cache"):
            return _screen_cache_run(state["prepare"])
        return state["prepare"]()
    finally:
        dt = time.time() - t0
        state["passes"] += 1
        try:
            state["constants"] = _screen_constants()
        except Exception:  # noqa: BLE001 - no skipping after loads then
            state["constants"] = None
        if state["passes"] <= 5 or dt > 2.0:
            live("screens: prepared in %.1f s (pass %d; start-up and style rebuilds leave it to the next "
                 "interaction, TEST_REPORT 7db; %d deferred)" % (dt, state["passes"], state["deferred"]))


def deferred_style_rebuild(*args, **kwargs):
    """renpy.style.rebuild (see DEFERRED SCREEN PREPARATION): as during
    init, the screens are only marked unprepared."""
    import renpy

    state = fast_layers_register_module().deferred_screens
    ctx = renpy.game.context()
    if getattr(ctx, "init_phase", True):
        return state["rebuild"](*args, **kwargs)
    state["deferred"] += 1
    ctx.init_phase = True
    try:
        return state["rebuild"](*args, **kwargs)
    finally:
        ctx.init_phase = False


# Loading a save (TEST_REPORT 7dc): Ren'Py's _after_load calls
# _init_language(), change_language(language, force=True) with the language
# already in use: styles restored from their backup and rebuilt, the
# language's translate blocks run again, and every screen prepared again (40
# to 50 s on the Vita for Summertime Saga, at every load). Preparing
# evaluates a screen's constant expressions; with the same language they
# give the same values, as long as the constants have not changed, which
# Ren'Py requires ("Variables must remain constant out of define, init, and
# translate python blocks", renpy.const). So a forced change to the language
# already in use keeps the screens prepared when they were prepared before
# and no name Ren'Py treats as constant points at another object than at the
# last preparation (_screen_constants). Any other change of language, a
# style rebuild outside it, or a constant rebound, prepares them again.
def _screen_constants():
    import renpy
    pa = renpy.pyanalysis
    store = renpy.store.__dict__
    return frozenset((n, id(store[n])) for n in (pa.constants - pa.not_constants) if n in store)


def deferred_change_language(language, force=False):
    """renpy.change_language (see the note above)."""
    import renpy

    state = fast_layers_register_module().deferred_screens
    screen = renpy.display.screen
    same = False
    if force and screen.prepared and renpy.translation.old_language == language:
        try:
            same = state.get("constants") is not None and _screen_constants() == state["constants"]
        except Exception:  # noqa: BLE001 - prepared again then
            same = False
    rv = state["change_language"](language, force)
    if same and not screen.prepared:
        screen.prepared = True
        state["kept"] += 1
        if state["kept"] <= 3:
            live("screens: kept prepared through a change to the language already in use (a load; "
                 "TEST_REPORT 7dc)")
    return rv


def install_deferred_screen_prepare(renpy_pkg):
    """Returns True when installed (Ren'Py 7: renpy.style.rebuild and
    renpy.display.screen.prepare_screens are module functions). The
    replacements live on an importable module: renpy.backup pickles the
    engine's module variables, functions by reference."""
    screen = renpy_pkg.display.screen
    style = renpy_pkg.style
    mod = fast_layers_register_module()
    if getattr(screen.prepare_screens, "__module__", None) == mod.__name__:
        return False
    import os
    mod.deferred_screens = {"prepare": screen.prepare_screens, "rebuild": style.rebuild, "passes": 0,
                            "deferred": 0, "kept": 0, "constants": None,
                            "change_language": renpy_pkg.translation.change_language,
                            "expression_cache": os.environ.get("RENPY_VITA_SCREEN_CACHE", "1") == "1" and
                            hasattr(getattr(renpy_pkg, "py2analysis", None), "ccache")}
    screen.prepare_screens = mod.deferred_prepare_screens
    style.rebuild = mod.deferred_style_rebuild
    if os.environ.get("RENPY_VITA_LOAD_KEEPS_SCREENS", "1") == "1":
        orig = renpy_pkg.translation.change_language
        import sys
        for name, m in list(sys.modules.items()):
            if m is not None and (name == "renpy.translation" or name == "renpy.exports" or
                                  name.startswith("renpy.exports.")):
                if getattr(m, "change_language", None) is orig:
                    m.change_language = mod.deferred_change_language
    return True


# FREE MEMORY (TEST_REPORT 7db). renpy.free_memory() empties every cache
# (textures, images, fonts, text layouts) and runs a full garbage
# collection. Summertime Saga calls it in its main loop, so at every room
# change and at the end of every conversation: on the Vita the collection
# alone took about 6 s (the PC twin: 0.29 of a 0.45 s room change; ~1
# million objects), then every image of the room, the interface and the
# fonts were read and decoded again (~150 ms an image). Here the image cache
# is trimmed (least recently used first) instead of emptied: to the Vita's
# budget (RENPY_VITA_IMAGE_CACHE_MB) and to what leaves the VRAM pool
# FREE_MEMORY_VRAM_RESERVE free (_renpyvita.gpu_free; nothing is kept when
# that cannot be read on the device). Fonts and text layouts stay (both small;
# Ren'Py rotates the layout cache every interaction), released textures are
# freed as upstream, and the full collection runs only when the Python heap
# grew by FREE_MEMORY_GC_GROWTH since the last one (or is nearly full);
# otherwise a young-generation collection. Ren'Py's own idle collections
# (core.consider_gc) still run full ones on their schedule.
FREE_MEMORY_GC_GROWTH = 8 * 1048576
FREE_MEMORY_GC_FREE = 16 * 1048576
# Images are kept only while the VitaGL VRAM pool would still have this much
# free once the others are dropped (the next scene's textures; in game the
# pool had ~38 MiB free with upstream's empty-everything, TEST_REPORT 7da).
FREE_MEMORY_VRAM_RESERVE = 40 * 1048576


def _heap_info():
    try:
        import _renpyvita
        return _renpyvita.heap_info()
    except Exception:  # noqa: BLE001 - not the Vita's Ren'Py 7 host
        return None


def _gpu_free():
    try:
        import _renpyvita
        return _renpyvita.gpu_free()
    except Exception:  # noqa: BLE001 - not the Vita's Ren'Py 7 host
        return None


def vita_free_memory():
    """renpy.free_memory (renpy.exports) on the Vita (FREE MEMORY)."""
    import gc
    import renpy

    state = fast_layers_register_module().free_memory_state
    t0 = time_monotonic()
    renpy.exports.force_full_redraw()
    if renpy.display.draw is not None:
        renpy.display.draw.kill_textures()  # deletes the textures already released
    renpy.display.render.free_memory()
    try:
        renpy.display.video.texture.clear()
    except Exception:  # noqa: BLE001 - no video textures
        pass
    renpy.display.module.bo_cache = None
    cache = renpy.display.im.cache
    before = cache.get_total_size()
    limit = cache.cache_limit
    budget = state["budget_px"]
    gpu = _gpu_free()
    if gpu is not None:
        # Dropping the others gives their textures back to the pool.
        room = (gpu[0] + before * 4 - FREE_MEMORY_VRAM_RESERVE) // 4
        budget = max(0, min(budget, room)) if budget else max(0, room)
    elif _heap_info() is not None:
        budget = 0  # the device without gpu_free: upstream's empty cache
    if budget < limit:
        cache.cache_limit = budget
    try:
        if budget <= 0:
            cache.clear()
        else:
            cache.cleanout()
    finally:
        cache.cache_limit = limit
    after = cache.get_total_size()
    heap = _heap_info()
    full = heap is None
    if heap is not None:
        size, used = heap[0], heap[1]
        last = state.get("used_after_full")
        if last is None:
            # The first call comes after Ren'Py's own full collection at the
            # end of init (main.run's "Initial gc"): the baseline, not another
            # 4.7 s collection (TEST_REPORT 7dc).
            state["used_after_full"] = last = used
        full = used - last >= FREE_MEMORY_GC_GROWTH or size - used < FREE_MEMORY_GC_FREE
    t1 = time_monotonic()
    gc.collect(2 if full else 1)
    if gc.garbage:
        del gc.garbage[:]
    if full and heap is not None:
        state["used_after_full"] = _heap_info()[1]
    state["calls"] += 1
    dt = time_monotonic() - t0
    if state["calls"] <= 3 or full or dt > 1.0:
        live("memory: renpy.free_memory: images %.1f -> %.1f MB (kept up to %.0f MB%s), %s collection %.2f s, "
             "%.2f s in all (call %d, TEST_REPORT 7db)"
             % (before * 4 / 1048576.0, after * 4 / 1048576.0, min(budget, limit) * 4 / 1048576.0,
                "; VRAM free %.0f MiB" % (gpu[0] / 1048576.0) if gpu is not None else "",
                "full" if full else "young", time_monotonic() - t1, dt, state["calls"]))


# IMAGE CACHE CAP (TEST_REPORT 7de). Ren'Py sizes its image cache from the
# game's config.image_cache_size (screens' worth of pixels) or
# config.image_cache_size_mb, and its preload thread decodes predicted images
# until that cache is full. Summertime Saga asks for 64 screens: 400 MB of
# images for a 96 MiB VitaGL VRAM pool. While the game emptied every cache at
# each room change (upstream renpy.free_memory) that never filled; in the
# recap (a long run of full-screen images, no room change) VRAM ran out,
# VitaGL forced its own collections, decoded images queued up in the heap
# and the heap ran out (247 -> 253 MiB). The cache limit is capped at the
# Vita's image budget (RENPY_VITA_IMAGE_CACHE_MB, from the free VRAM at game
# start); a game asking for less keeps its own. The size of the cache only
# decides what is dropped and when, not what is shown. Both engines since
# TEST_REPORT 7dj: Summertime Saga 21.0 (Ren'Py 8.5.3) asks for 512 MB and
# ran VRAM, then the heap, out a few minutes into a new game.
def install_image_cache_cap(renpy_pkg, budget_mb):
    """Wraps renpy.display.im.Cache.init (main.run and the error screen call
    it after the game's config is final). Returns True when installed."""
    cls = renpy_pkg.display.im.Cache
    orig = cls.init
    if getattr(orig, "_renpyvita_cap", False) or not budget_mb:
        return False
    cap = int(budget_mb * 1048576 // 4)

    def init(self):
        rv = orig(self)
        asked = self.cache_limit
        if asked > cap:
            self.cache_limit = cap
            live("images: cache limited to %d MB for the Vita (the game asks for %.0f MB; TEST_REPORT 7de)"
                 % (budget_mb, asked * 4 / 1048576.0))
        return rv

    init._renpyvita_cap = True
    cls.init = init
    return True


# NO AUTO MIPMAPS (TEST_REPORT 7dk). config.mipmap = False is only the
# app's default (D-041): Summertime Saga 21.0 sets config.mipmap = "auto",
# and Ren'Py 8 resolves "auto" to GL2Draw.auto_mipmap, true whenever the game
# is drawn below 75% of its size (1920x1080 on 960x544: 50%). Every image
# then got a mip chain, which VitaGL builds at power-of-two sizes (a 960x540
# half-size image: 5.6 MB instead of 2.1 MB) and samples from the wrong
# place for NPOT textures (garbled bands, D-041 addendum): VRAM and then the
# heap ran out within minutes, after broken text. On the Vita "auto" means
# no mipmaps; a game or image asking for mipmap=True still gets them.
def install_no_auto_mipmap(renpy_pkg):
    """Wraps renpy.display.im.Cache.init (main.run calls it once the game's
    config is final): config.mipmap "auto" becomes False, and an interact
    callback keeps GL2Draw.auto_mipmap False (it is recomputed when the
    display is reset). Returns True when installed."""
    cls = renpy_pkg.display.im.Cache
    orig = cls.init
    if getattr(orig, "_renpyvita_no_auto_mipmap", False):
        return False

    def keep_auto_mipmap_off():
        draw = renpy_pkg.display.draw
        if draw is not None and getattr(draw, "auto_mipmap", False):
            draw.auto_mipmap = False

    def init(self):
        rv = orig(self)
        config = renpy_pkg.config
        if getattr(config, "mipmap", None) == "auto":
            config.mipmap = False
            live("images: config.mipmap 'auto' -> False: no mipmaps on the Vita unless an image asks for them "
                 "(TEST_REPORT 7dk)")
        callbacks = getattr(config, "interact_callbacks", None)
        if callbacks is not None and keep_auto_mipmap_off not in callbacks:
            callbacks.append(keep_auto_mipmap_off)
        keep_auto_mipmap_off()
        return rv

    init._renpyvita_no_auto_mipmap = True
    cls.init = init
    return True


# HEAP WATCH (TEST_REPORT 7dl), Ren'Py 8 games in eboot.bin. Summertime
# Saga 21.0 kept 157 MiB in use in the 170 MiB heap; images then failed to
# decode (drawn as empty squares) and a save's screenshot found no memory,
# while 67-75 MiB of user RAM outside the heap stayed unused. When the heap
# is more than HEAP_WATCH_FULL in use, the big-heap marker is written: the
# picker restarts eboot.bin for that game's next start, with 40 MiB more heap
# (platform/vita/heap.c, eboot's big-heap mode). WaniGame peaked at 80%.
HEAP_WATCH_FULL = 0.85
HEAP_WATCH_EVERY = 5.0


def install_heap_watch(renpy_pkg, heap_info):
    """Wraps renpy.display.im.Cache.init (after the game's config is final)
    to add a periodic callback that checks heap_info() every few seconds and
    writes the big-heap marker once. Returns True when installed."""
    cls = renpy_pkg.display.im.Cache
    orig = cls.init
    if getattr(orig, "_renpyvita_heap_watch", False):
        return False
    state = {"next": 0.0, "done": False}

    def heap_watch():
        if state["done"]:
            return
        now = time_monotonic()
        if now < state["next"]:
            return
        state["next"] = now + HEAP_WATCH_EVERY
        try:
            size, used, big = heap_info()
        except Exception:  # noqa: BLE001 - nothing to watch then
            state["done"] = True
            return
        if size and used > size * HEAP_WATCH_FULL:
            state["done"] = True
            live("memory: Python heap %.0f of %.0f MiB in use%s (TEST_REPORT 7dl)"
                 % (used / 1048576.0, size / 1048576.0, " in big-heap mode" if big else ""))
            if not big:
                request_big_heap(renpy_pkg, restart=False)

    def init(self):
        rv = orig(self)
        callbacks = getattr(renpy_pkg.config, "periodic_callbacks", None)
        if callbacks is not None and heap_watch not in callbacks:
            callbacks.append(heap_watch)
        return rv

    init._renpyvita_heap_watch = True
    cls.init = init
    return True


# ROLLBACK CAP (TEST_REPORT 7dm). Summertime Saga 21.0 sets
# config.rollback_length = 512 (Ren'Py's default is 128). Every entry of the
# rollback log keeps that moment's scene lists and changed store values in
# the heap, and every save pickles the whole log. Device run P (phase55, the
# normal 170 MiB heap): the heap went 146 -> 168 MiB in eight minutes, then a
# save ran out of memory while pickling the log (at entry 86 or later). On
# the Vita a game asking for more keeps Ren'Py's default: the oldest steps
# are dropped by upstream's own pruning (RollbackLog.begin), so rollback
# reaches back at most 128 steps there instead of 512.
ROLLBACK_LENGTH_VITA = 128


def install_rollback_cap(renpy_pkg, limit):
    """Wraps renpy.display.im.Cache.init (main.run calls it once the game's
    config is final). Returns True when installed."""
    cls = renpy_pkg.display.im.Cache
    orig = cls.init
    if getattr(orig, "_renpyvita_rollback_cap", False) or not limit:
        return False

    def init(self):
        rv = orig(self)
        config = renpy_pkg.config
        asked = getattr(config, "rollback_length", None)
        if isinstance(asked, int) and asked > limit:
            config.rollback_length = limit
            live("rollback: limited to %d steps for the Vita (the game asks for %d; TEST_REPORT 7dm)"
                 % (limit, asked))
        return rv

    init._renpyvita_rollback_cap = True
    cls.init = init
    return True


# LOW-MEMORY SAVES (TEST_REPORT 7dm). When pickling a save runs the heap out,
# upstream raises MemoryError into the game; Ren'Py's error screen then has
# no memory to draw its text either (renpy.pygame.error: Out of memory, one
# exception inside another) and the app died (device run P). Here a save the
# player asked for that fails with MemoryError drops all but the newest
# SAVE_RETRY_ROLLBACK rollback steps (the way RollbackLog.begin prunes),
# collects garbage and tries once more; if that fails too, the game goes on
# unsaved and says so (renpy.notify). The slot is untouched: upstream writes
# a new file and renames it only after a whole save. Autosaves (mutate_flag)
# keep upstream's handling: their thread ignores any error.
SAVE_RETRY_ROLLBACK = 32
SAVE_NO_MEMORY_NOTE = u"Not saved: the Vita ran out of memory."


def trim_rollback(log, keep):
    """Drops the oldest entries of a RollbackLog until `keep` remain, with
    RollbackLog.begin's bookkeeping for hard checkpoints. Returns how many
    were dropped."""
    entries = log.log
    dropped = 0
    while len(entries) > max(1, keep):
        if entries.pop(0).hard_checkpoint:
            if log.rollback_block:
                log.rollback_block -= 1
            else:
                log.rollback_limit -= 1
        dropped += 1
    return dropped


def install_low_memory_save(renpy_pkg):
    """Wraps renpy.loadsave.save, and renpy.save (renpy.exports), which
    imported the same function. Returns True when installed."""
    loadsave = renpy_pkg.loadsave
    orig = loadsave.save
    if getattr(orig, "_renpyvita_low_memory", False):
        return False

    def entries():
        try:
            return len(renpy_pkg.game.log.log)
        except Exception:  # noqa: BLE001 - no log yet
            return -1

    def save(slotname, *args, **kwargs):
        mutate = kwargs.get("mutate_flag", args[1] if len(args) > 1 else False)
        start = time_monotonic()
        try:
            rv = orig(slotname, *args, **kwargs)
        except MemoryError:
            if mutate:
                raise
        else:
            if not mutate:
                live("save: %r saved in %.1f s (rollback log %d entries)"
                     % (slotname, time_monotonic() - start, entries()))
            return rv
        import gc
        before = entries()
        try:
            dropped = trim_rollback(renpy_pkg.game.log, SAVE_RETRY_ROLLBACK)
        except Exception as exc:  # noqa: BLE001 - only garbage collected then
            live("save: rollback log not trimmed: %r" % (exc,))
            dropped = 0
        gc.collect()
        live("save: out of memory saving %r (rollback log %d entries); dropped the %d oldest rollback steps, "
             "trying again (TEST_REPORT 7dm)" % (slotname, before, dropped))
        try:
            rv = orig(slotname, *args, **kwargs)
        except MemoryError:
            gc.collect()
            live("save: %r not saved: still out of memory; the game goes on" % (slotname,))
        else:
            live("save: %r saved on the second try" % (slotname,))
            return rv
        try:
            renpy_pkg.exports.notify(SAVE_NO_MEMORY_NOTE)
        except Exception as exc:  # noqa: BLE001 - the log line stays
            live("save: note not shown: %r" % (exc,))
        return None

    save._renpyvita_low_memory = True
    save.__doc__ = orig.__doc__
    # Ren'Py's reload backup pickles module values: a function pickles by
    # reference (module + name), which must lead back to this one.
    save.__module__ = loadsave.__name__
    save.__name__ = "save"
    try:
        save.__qualname__ = "save"
    except AttributeError:  # Python 2
        pass
    loadsave.save = save
    exports = getattr(renpy_pkg, "exports", None)
    if exports is not None and getattr(exports, "save", None) is orig:
        exports.save = save
    return True


# OLD TIMERS (TEST_REPORT 7df). Up to Ren'Py 7.4.11 a screen's timer
# started counting at its first event; since 7.5.0 it starts at its first
# render (Timer.render), and a screen update keeps its state (replaces).
# 00compat.rpy does not restore the old start for older games. Summertime
# Saga (7.3.5) shows its pizza minigame with `timer game.eta`, and the
# minigame raises game.eta on its first sprite update and restarts the
# interaction: under 7.3.5 the timer then starts with the full time (19.3 s
# at level 2), under 7.8.7 it had already started with the first value (7.5
# s) and the minigame ended after one delivery. For games whose
# config.script_version is 7.4.11 or older, Timer.render only renders, as in
# the engine they were made for; the timer starts at its first event.
def install_old_timers(renpy_pkg):
    """Wraps renpy.display.behavior.Timer.render (Ren'Py 7). Returns True
    when installed."""
    timer = renpy_pkg.display.behavior.Timer
    orig = timer.__dict__.get("render")
    if orig is None or getattr(orig, "_renpyvita_old_timers", False):
        return False
    base = timer.__mro__[1].render

    def render(self, width, height, st, at):
        import renpy
        version = renpy.config.script_version
        if version is not None and tuple(version) <= (7, 4, 11):
            return base(self, width, height, st, at)
        return orig(self, width, height, st, at)

    render._renpyvita_old_timers = True
    timer.render = render
    return True


def install_pyc_imports(renpy_pkg):
    """Python modules shipped as bytecode only (name.pyc in an archive or the
    game folder), for Ren'Py 8's renpy.importer.RenpyImporter, which imports
    name.py only. Summertime Saga 21 ships its package "saga" that way, with
    an engine build whose importer reads .pyc (TEST_REPORT 7dg). A .py of
    the same module still wins. Returns True when installed."""
    importer = getattr(renpy_pkg, "importer", None)
    cls = getattr(importer, "RenpyImporter", None)
    if cls is None or getattr(cls._cache_entries, "_renpyvita_pyc", False):
        return False
    orig_cache = cls._cache_entries
    orig_get_code = cls.get_code
    orig_get_source = cls.get_source
    orig_find_spec = cls.find_spec

    def _cache_entries(self):
        if self._finder_cache is not None:
            return self._finder_cache
        rv = orig_cache(self)
        # As if name.py: the same package/namespace rules, then the file
        # name put back.
        names = [fn[:-1] for _, fn in renpy_pkg.loader.game_files
                 if fn.endswith(".pyc") and not fn.endswith("_ren.pyc")
                 and "__pycache__/" not in fn and not fn.startswith("__pycache__")]
        if names:
            for name, info in self._visit_dir(files=names):
                old = rv.get(name)
                if old is not None and (info.is_namespace or not old.is_namespace):
                    continue
                if not info.is_namespace:
                    info = info._replace(filename=info.filename + "c")
                rv[name] = info
        self._finder_cache = rv
        return rv

    def _pyc_info(self, fullname):
        info = self._get_module_info(fullname)
        if info is not None and not info.is_namespace and info.filename.endswith(".pyc"):
            return info
        return None

    def find_spec(self, fullname, path, target=None):
        spec = orig_find_spec(self, fullname, path, target)
        if spec is not None and spec.origin and spec.origin.endswith(".pyc") \
                and _pyc_info(self, fullname) is not None:
            # __file__ names the source, __cached__ the bytecode, as for a
            # module imported from a .pyc next to its .py.
            spec.cached = spec.origin
            spec.origin = spec.origin[:-1]
        return spec

    def get_code(self, fullname):
        info = _pyc_info(self, fullname)
        if info is None:
            return orig_get_code(self, fullname)
        import importlib.util
        import marshal
        with renpy_pkg.loader.load(info.filename, tl=False) as f:
            data = f.read()
        if data[:4] != importlib.util.MAGIC_NUMBER:
            raise ImportError("%s was compiled for another Python version" % info.filename, name=fullname)
        return marshal.loads(memoryview(data)[16:])

    def get_source(self, fullname):
        if _pyc_info(self, fullname) is not None:
            return None
        return orig_get_source(self, fullname)

    _cache_entries._renpyvita_pyc = True
    cls._cache_entries = _cache_entries
    cls.find_spec = find_spec
    cls.get_code = get_code
    cls.get_source = get_source
    return True


def _screen_is_boxed(renpy_pkg):
    """True when the game's screen does not fill the display (bars around
    it), from the GL2 draw object; True too when that cannot be told."""
    draw = getattr(renpy_pkg.display, "draw", None)
    try:
        box = draw.physical_box
        size = draw.physical_size
    except AttributeError:
        return True
    if not box or not size:
        return True
    return tuple(int(round(v)) for v in box) != (0, 0, int(size[0]), int(size[1]))


def install_screen_clip(renpy_pkg):
    """Keeps what a frame draws off the bars around the game's screen
    (TEST_REPORT 7dh, 7dt).

    Upstream draws a 4:3 (or any non-960x544) game into a glViewport of its
    own size and relies on OpenGL clipping everything outside it. VitaGL's
    glViewport only sets the transform (sceGxmSetViewport; SceGxm clips to
    the render target, not the viewport), so sprites and pans past the edge
    were drawn over the black bars. While there are bars, the bars are
    painted black over the frame. (7dh used Ren'Py's own clipping on the
    screen render instead; with a 3D-stage camera, `perspective`, it cropped
    the whole layer away: Twofold, TEST_REPORT 7dt.) Returns True when
    installed."""
    render_mod = renpy_pkg.display.render
    orig = render_mod.render_screen
    if getattr(orig, "_renpyvita_clip", False):
        return False
    # By reference, from an importable module: renpy.backup pickles module
    # globals such as this one (fast_layers_register_module).
    clip = fast_layers_register_module().screen_clip_render_screen
    clip.__globals__["_SCREEN_CLIP"].update(renpy=renpy_pkg, orig=orig)
    render_mod.render_screen = clip
    return True


_SCREEN_CLIP = {}


def screen_clip_render_screen(root, width, height):
    """renpy.display.render.render_screen with the bars painted black over
    the frame while the screen has bars (install_screen_clip)."""
    renpy_pkg = _SCREEN_CLIP["renpy"]
    rv = _SCREEN_CLIP["orig"](root, width, height)
    if rv.width == width and rv.height == height and _screen_is_boxed(renpy_pkg):
        rv = screen_clip_paint_bars(renpy_pkg, rv, width, height)
    return rv


def screen_clip_paint_bars(renpy_pkg, rv, width, height):
    """A new screen render: `rv`, then black over everything outside the
    game's width x height. A bar reaches one screen size past each edge,
    more than any bar of a game on 960x544. `rv` itself is left as it is
    (render() may return a cached render)."""
    render_mod = renpy_pkg.display.render
    solid = _SCREEN_CLIP.get("solid")
    if solid is None:
        solid = _SCREEN_CLIP["solid"] = renpy_pkg.display.imagelike.Solid("#000")
    e = max(width, height)
    framed = render_mod.Render(width, height)
    framed.blit(rv, (0, 0))
    for x, y, w, h in ((-e, -e, e, height + 2 * e), (width, -e, e, height + 2 * e),
                       (0, -e, width, e), (0, height, width, e)):
        framed.blit(solid.render(w, h, 0, 0), (x, y), focus=False, main=False)
    # mark_sweep keeps the renders reachable from screen_render alive.
    render_mod.screen_render = framed
    return framed


# TOUCH AND D-PAD FOCUS (TEST_REPORT 7du). Two upstream behaviours that only
# hurt without a mouse, both met in Twofold's choice menu, whose buttons
# dissolve on hover (hovered/unhovered With(Dissolve(.15))) and are
# insensitive while another one is hovered (SensitiveIf(current_hover == t
# or current_hover == -1)):
# - Touch: a finger down is a mouse move then a press, so the button is
#   hovered and its dissolve starts; a transition passes no events on until
#   it has run (transition.py, Dissolve.events), so a tap's release is
#   dropped, and the touch release then unfocuses (core.py). Every tap
#   un-highlighted the option. Hover and unhover actions run for a touch do
#   not start a transition (the rest of them runs).
# - D-pad: focus_nearest only knows the sensitive buttons; there were none
#   below or above the hovered one. When it finds nothing and the focused
#   button has an unhovered action, the button is unfocused (its unhovered
#   runs) and the move is tried again, from the same place, once the next
#   interaction has laid the screen out; with still nothing that way, the
#   button nearest the old one is focused again.
_FOCUS_FIX = {}


def install_focus_fixes(renpy_pkg):
    """Installs the touch and d-pad focus fixes above. Returns True when
    installed."""
    focus_mod = renpy_pkg.display.focus
    button = renpy_pkg.display.behavior.Button
    if getattr(focus_mod.focus_nearest, "_renpyvita_focus", False):
        return False
    mod = fast_layers_register_module()
    state = mod.focus_pad_nearest.__globals__["_FOCUS_FIX"]
    state.update(renpy=renpy_pkg, focus=button.__dict__["focus"], unfocus=button.__dict__["unfocus"],
                 nearest=focus_mod.focus_nearest, take=focus_mod.take_focuses,
                 before=focus_mod.before_interact, pending=None)
    button.focus = mod.focus_touch_hover
    button.unfocus = mod.focus_touch_unhover
    focus_mod.focus_nearest = mod.focus_pad_nearest
    focus_mod.take_focuses = mod.focus_pad_take_focuses
    focus_mod.before_interact = mod.focus_pad_before_interact
    return True


def _focus_by_touch(renpy_pkg):
    ev = getattr(renpy_pkg.game.interface, "last_event", None)
    return bool(getattr(ev, "touch", False))


def _focus_without_transition(renpy_pkg, fn, args):
    """fn(*args), dropping any transition it asks for."""
    transitions = renpy_pkg.game.interface.transition
    before = dict(transitions)
    try:
        return fn(*args)
    finally:
        for layer in list(transitions):
            if layer not in before:
                del transitions[layer]
            elif transitions[layer] is not before[layer]:
                transitions[layer] = before[layer]


def focus_touch_hover(self, default=False):
    """Button.focus: no transition from the hovered action of a touch."""
    st = _FOCUS_FIX
    if default or not _focus_by_touch(st["renpy"]):
        return st["focus"](self, default)
    return _focus_without_transition(st["renpy"], st["focus"], (self, default))


def focus_touch_unhover(self, default=False):
    """Button.unfocus: no transition from the unhovered action of a touch."""
    st = _FOCUS_FIX
    if default or not _focus_by_touch(st["renpy"]):
        return st["unfocus"](self, default)
    return _focus_without_transition(st["renpy"], st["unfocus"], (self, default))


def _focus_rect_of(focus_mod, widget):
    for f in focus_mod.focus_list:
        if f.widget is widget and f.arg == focus_mod.argument and f.x is not None and f.x is not False:
            return tuple(f.inset_rect())
    return None


def focus_pad_nearest(*args):
    """renpy.display.focus.focus_nearest, tried again after unfocusing when
    it finds nothing and the focused button has an unhovered action."""
    st = _FOCUS_FIX
    focus_mod = st["renpy"].display.focus
    current = focus_mod.get_focused()
    rect = None
    if current is not None and getattr(current, "unhovered", None) is not None and not focus_mod.grab:
        rect = _focus_rect_of(focus_mod, current)
    rv = st["nearest"](*args)
    if rect is not None and focus_mod.get_focused() is current and rv is None:
        st["pending"] = {"args": args, "rect": rect, "armed": False}
        focus_mod.change_focus(None)
        st["renpy"].exports.restart_interaction()
    return rv


def focus_pad_before_interact(roots):
    st = _FOCUS_FIX
    if st.get("pending") is not None:
        st["pending"]["armed"] = True
    return st["before"](roots)


def focus_pad_take_focuses():
    st = _FOCUS_FIX
    rv = st["take"]()
    pending = st.get("pending")
    if pending is not None and pending["armed"]:
        st["pending"] = None
        focus_pad_resume(st["renpy"], pending)
    return rv


def focus_pad_resume(renpy_pkg, pending):
    """The move focus_pad_nearest put off, on the new layout."""
    focus_mod = renpy_pkg.display.focus
    if focus_mod.get_focused() is not None or focus_mod.grab:
        return  # something else took the focus meanwhile
    from_x0, from_y0, from_x1, from_y1, to_x0, to_y0, to_x1, to_y1, line_dist, condition = pending["args"][:10]
    x, y, w, h = from_rect = pending["rect"]
    fx0, fy0, fx1, fy1 = x + w * from_x0, y + h * from_y0, x + w * from_x1, y + h * from_y1
    best = None
    best_dist = (65536.0 * renpy_pkg.config.focus_crossrange_penalty) ** 2
    back = None
    back_dist = None
    for f in focus_mod.focus_list:
        if f.x is None or f.x is False or not f.widget.style.keyboard_focus:
            continue
        to_rect = tuple(f.inset_rect())
        tx, ty, tw, th = to_rect
        d = (tx + tw / 2.0 - x - w / 2.0) ** 2 + (ty + th / 2.0 - y - h / 2.0) ** 2
        if back is None or d < back_dist:
            back, back_dist = f, d
        if not condition(from_rect, to_rect):
            continue
        dist = line_dist(fx0, fy0, fx1, fy1, tx + tw * to_x0, ty + th * to_y0, tx + tw * to_x1, ty + th * to_y1)
        if dist < best_dist:
            best, best_dist = f, dist
    target = best or back
    if target is not None:
        focus_mod.pending_focus_type = "keyboard"
        focus_mod.change_focus(target)


focus_pad_nearest._renpyvita_focus = True


# PREDICTION WHILE FRAMES ARE LATE (TEST_REPORT 7dv). Ren'Py looks ahead for
# the images of the next statements (predict.prediction_coroutine) only in
# Interface.idle_frame, and stops as soon as an event is waiting. In a scene
# that animates, a REDRAW is posted for the next frame; on the Vita a frame
# takes longer than that interval, so the REDRAW is always waiting and the
# look-ahead never ran (Twofold: one statement-prediction pass in ~50 s of
# animated scenes). Nothing was preloaded, and every new image was decoded
# on the main thread when shown (about 1 s per 2560x1440 WebP layer). After
# upstream's idle_frame, the inexpensive part of the look-ahead (statements:
# it only queues images for the preload thread) gets a short slice, at least
# one step, even with an event waiting. The expensive part (screens) still
# waits for an idle frame, as upstream.
_PREDICT_SLICE = {}


def install_predict_slice(renpy_pkg, budget_s):
    """Wraps Interface.idle_frame (both engines). Returns True when
    installed."""
    interface_cls = renpy_pkg.display.core.Interface
    if getattr(interface_cls.__dict__.get("idle_frame"), "_renpyvita_slice", False):
        return False
    mod = fast_layers_register_module()
    state = mod.predict_slice_idle_frame.__globals__["_PREDICT_SLICE"]
    state.update(orig=interface_cls.__dict__["idle_frame"], budget=budget_s, steps=0, frames=0)
    interface_cls.idle_frame = mod.predict_slice_idle_frame
    return True


def predict_slice_idle_frame(self, *args, **kwargs):
    """Interface.idle_frame(expensive) (Ren'Py 8) or (can_block, expensive)
    (Ren'Py 7), then a slice of the inexpensive look-ahead."""
    st = _PREDICT_SLICE
    rv = st["orig"](self, *args, **kwargs)
    expensive = kwargs["expensive"] if "expensive" in kwargs else (args[-1] if args else False)
    if expensive or getattr(self, "prediction_coroutine", None) is None:
        return rv
    import time
    end = time.time() + st["budget"]
    steps = 0
    while True:
        coroutine = self.prediction_coroutine
        if coroutine is None:
            break
        try:
            result = coroutine.send(False)
        except (ValueError, StopIteration):
            result = None
        steps += 1
        if result is None:
            self.prediction_coroutine = None
            break
        if result is False or time.time() >= end:
            break  # False: only the expensive part is left
    st["steps"] += steps
    st["frames"] += 1
    return rv


predict_slice_idle_frame._renpyvita_slice = True


screen_clip_render_screen._renpyvita_clip = True


def install_vita_free_memory(renpy_pkg, budget_mb):
    """Replaces renpy.free_memory (the exports function the store's renpy
    and renpy.exports.displayexports name). Returns True when installed."""
    import sys

    mod = fast_layers_register_module()
    exports = renpy_pkg.exports
    if getattr(exports.free_memory, "__module__", None) == mod.__name__:
        return False
    mod.free_memory_state = {"budget_px": int(budget_mb * 1048576 // 4) if budget_mb else 0, "calls": 0}
    for m in (exports, sys.modules.get("renpy.exports.displayexports")):
        if m is not None and hasattr(m, "free_memory"):
            m.free_memory = mod.vita_free_memory
    return True


# LOOSE FILE INDEX (TEST_REPORT 7db). renpy.loader.transfn looks for a
# name in every search folder with os.path.isfile before the archives are
# tried; on the Vita's memory card each of those stats is slow, and most
# names are not loose files at all: every script file and image of a game
# in archives is looked for on the card first (twice per script file at
# start), and Summertime Saga's backgrounds init asks renpy.loadable about
# 54 possible names per location, ~11,000 names, nearly all missing (51 s of
# its start). Ren'Py already lists every loose file of the search folders at
# start (loader.listdirfiles: game_files and common_files, rebuilt by
# cleardirfiles/scandirfiles) and builds its case map from that listing;
# loadable() also remembers a missing name for the rest of the session.
# Here transfn answers from the listing: a name not in it is not looked for
# on the card; a name in it is still checked with isfile as upstream.
# Names upstream would treat specially (backslashes, hidden components),
# absolute names (device paths such as app0:/fonts/...), compiled scripts
# (.rpyc: written when a .rpy is compiled at start, after the scan), names
# under cache/ and saves/ (the scan leaves them out) and folders added to
# config.searchpath after the scan go to upstream's transfn.
def loose_transfn(name):
    """renpy.loader.transfn with the LOOSE FILE INDEX."""
    import os
    import unicodedata
    import renpy

    loader = renpy.loader
    state = fast_layers_register_module().loose_files
    files, common = loader.game_files, loader.common_files
    if not (files or common) or not isinstance(name, (type(u""), str)):
        return state["transfn"](name)
    # The listing changes when Ren'Py scans again; the folders scanned are
    # the search path of that time (one added later is not in the listing).
    key = (id(files), len(files), id(common), len(common))
    if state["key"] != key:
        by_dir = {}
        for d, fn in files + common:
            if d is not None:
                by_dir.setdefault(os.path.normpath(d), set()).add(fn)
        basedir = renpy.config.basedir
        state["dirs"] = dict((d, by_dir.get(os.path.normpath(os.path.join(basedir, d)), frozenset()))
                             for d in renpy.config.searchpath)
        state["key"] = key
    n = name.lstrip("/")
    n = loader.lower_map.get(unicodedata.normalize("NFC", n.lower()), n)
    if isinstance(n, bytes):
        n = n.decode("utf-8")
    # The scan leaves out cache/ and saves/ (loader.scandirfiles' add):
    # Ren'Py's bytecode and analysis caches are looked for as upstream.
    # Compiled scripts: Ren'Py writes a .rpyc when it compiles a .rpy at
    # start, after the scan, and paging reads it again later (TEST_REPORT
    # 7df).
    # Absolute names (the overlay's "app0:/fonts/..." on the Vita, where
    # os.path.isabs knows device paths) are not in any search folder: os.path.join
    # restarts at them (TEST_REPORT 7dc: the keyboard hint's font was "not found").
    if ("\\" in n or n.startswith(".") or "/." in n or n.endswith("/") or not n or
            n.startswith("cache/") or n.startswith("saves/") or ":" in n or os.path.isabs(n) or
            n.endswith(".rpyc") or n.endswith(".rpymc")):
        return state["transfn"](name)
    dirs = state["dirs"]
    autoreload = getattr(renpy, "autoreload", False)
    for d in renpy.config.searchpath:
        listed = dirs.get(d)
        if listed is None:
            return state["transfn"](name)
        if n in listed or autoreload:
            fn = os.path.join(renpy.config.basedir, d, n)
            loader.add_auto(fn)
            if n in listed and os.path.isfile(fn):
                return fn
    state["skipped"] += 1
    raise Exception("Couldn't find file '%s'." % n)


def install_loose_file_index(renpy_pkg):
    """Replaces renpy.loader.transfn (Ren'Py 7.8.7: load_from_filesystem
    and loadable_core call it by its module name). Returns True when
    installed."""
    loader = renpy_pkg.loader
    mod = fast_layers_register_module()
    if getattr(loader.transfn, "__module__", None) == mod.__name__:
        return False
    mod.loose_files = {"transfn": loader.transfn, "key": None, "loose": set(), "scanned": set(), "skipped": 0}
    loader.transfn = mod.loose_transfn
    return True


# FAST ROUND (TEST_REPORT 7db). Ren'Py 7 rounds with python-future's
# newround (Python 3's round: halves to even, on the exact binary value),
# which goes through decimal.Decimal in pure Python: text layout calls it
# for every line of text (text.py scale_int), milliseconds each on the
# Vita. For a float or an integer with no ndigits the same result comes from
# the float itself: x - floor(x) is exact for every double below 2**52.
# Anything else (ndigits, Decimal, NaN, infinities, 2**52 and above) goes to
# newround.
def fast_round(number, ndigits=None):
    # Below 2**52 in magnitude (finite); newround's decimal context raises
    # on 29 digits and more, which stays its answer.
    if ndigits is None and -4503599627370496 < number < 4503599627370496:
        t = type(number)
        if t is float:
            import math
            f = math.floor(number)
            d = number - f
            if d > 0.5 or (d == 0.5 and f % 2.0 == 1.0):
                f += 1.0
            return int(f)
        if t is int or t is bool or t.__name__ == "long":
            return int(number)
    return fast_round.newround(number, ndigits)


def install_fast_round(renpy_pkg):
    """Points every renpy module's `round` (renpy.compat's, python-future's
    newround) at fast_round. Returns the number of modules changed."""
    import sys

    compat = getattr(renpy_pkg, "compat", None)
    newround = getattr(compat, "round", None)
    if newround is None or getattr(newround, "__name__", "") != "newround":
        return 0
    mod = fast_layers_register_module()
    mod.fast_round.newround = newround
    n = 0
    for name, m in list(sys.modules.items()):
        if m is None or not (name == "renpy" or name.startswith("renpy.") or name == "future.builtins"):
            continue
        if getattr(m, "round", None) is newround:
            m.round = mod.fast_round
            n += 1
    return n


def enable_script_paging(renpy_pkg, script, budget_mb):
    """Turns script paging on for this Script, before its files load (from
    Script.scan_script_files). Returns the pager."""
    pager = _ScriptPager(renpy_pkg, script, budget_mb)
    nm = _PagedNameMap(script.namemap)
    nm.pager = pager
    script.namemap = nm
    tr = script.translator
    dt = _PagedTranslates(tr.default_translates)
    dt.pager = pager
    dt.table = "translates"
    lt = _PagedTranslates(tr.language_translates)
    lt.pager = pager
    lt.table = "ltranslates"
    tr.default_translates = dt
    tr.language_translates = lt
    import types
    tr.lookup_translate = types.MethodType(_paged_lookup_translate, tr)
    script.all_stmts = None
    script._renpyvita_pager = pager
    pager.index_old = load_paging_index(renpy_pkg)
    # The analysis compile cache (parsed Python of every analysed
    # expression) is neither loaded nor kept: on the Vita, loading it took
    # Summertime Saga's heap from 185 to 228 MiB at the end of init, and the
    # 237 MiB heap ran out preparing screens (TEST_REPORT 7cz). Analysis
    # parses each expression when it needs it.
    for modname in ("pyanalysis", "py2analysis", "py3analysis"):
        mod = getattr(renpy_pkg, modname, None)
        if mod is None:
            continue
        if hasattr(mod, "load_cache"):
            mod.load_cache = _skip_analysis_cache
        for attr in ("ccache", "new_ccache"):
            cache = getattr(mod, attr, None)
            for table in ("ast_eval_cache", "ast_exec_cache"):
                if hasattr(cache, table):
                    setattr(cache, table, _NoStoreDict())
    try:
        if install_compact_images(renpy_pkg):
            live("paging: image file displayables keep only what differs (TEST_REPORT 7cy)")
    except Exception as exc:  # noqa: BLE001 - full image dicts then
        live("paging: compact images not installed: %r" % (exc,))
    # Other languages' scripts are read when the game switches to that
    # language (Ren'Py's own config.defer_tl_scripts: script_filter skips
    # tl/<language>/, change_language -> load_language reads them and runs
    # their init code). Their `translate <language> strings` are init code,
    # so the index alone could not skip them (TEST_REPORT 7cy).
    try:
        renpy_pkg.config.defer_tl_scripts = True
    except Exception:  # noqa: BLE001 - every language is read at start then
        pass

    cls = type(script)
    if not getattr(cls, "_renpyvita_paging_hooks", False):
        orig_finish = cls.finish_load
        orig_appropriate = cls.load_appropriate_file

        def finish_load(self, stmts, initcode, check_names=True, filename=None):
            pager = getattr(self, "_renpyvita_pager", None)
            if pager is None or pager.loading is None:
                return orig_finish(self, stmts, initcode, check_names, filename)
            init_before = len(initcode)
            analysis_before = len(self.need_analysis)
            tr_before = _translator_blocks(self.translator)
            # Expressions compile when first used (bytecode cache), not now.
            self.all_pyexpr = []
            rv = orig_finish(self, stmts, initcode, check_names, filename)
            pager.after_finish_load(stmts, initcode, init_before, analysis_before, filename, tr_before)
            return rv

        def load_appropriate_file(self, compiled, source_extensions, dir, fn, initcode):  # noqa: A002
            pager = getattr(self, "_renpyvita_pager", None)
            if pager is None:
                return orig_appropriate(self, compiled, source_extensions, dir, fn, initcode)
            if not isinstance(self.digest, _DigestTap):
                # Script.__init__ makes the digest after scan_script_files.
                self.digest = _DigestTap(self.digest)
            old = pager.loading
            name = fn + compiled if compiled else fn
            key = "%s|%s" % (dir or "", name)
            entry = pager.index_old.get(key)
            check = pager.check_key(dir, name) if compiled else None
            if entry is not None and entry.get("skip") and check is not None and entry.get("check") == check:
                # Unchanged and runs nothing at start: not read (PAGING INDEX).
                pager.register_from_index(dir, entry)
                self.digest.update(binascii_unhexlify(entry["digest"]))
                pager.index_new[key] = entry
                return None
            if entry is not None and entry.get("init") and check is not None and entry.get("check") == check:
                # Unchanged: its init statements from the cache (INIT CACHE).
                init = pager.read_init(entry["init"])
                if init is not None:
                    pager.register_from_index(dir, entry)
                    pager.stats["skipped"] -= 1
                    pager.stats["cached"] += 1
                    initcode.extend(init)
                    self.digest.update(binascii_unhexlify(entry["digest"]))
                    pager.index_new[key] = entry
                    return None
            pager.loading = (dir, name)
            pager.last_entry = None
            self.digest.last = None
            try:
                rv = orig_appropriate(self, compiled, source_extensions, dir, fn, initcode)
            finally:
                pager.loading = old
            new = pager.last_entry
            pager.last_entry = None
            if (new is not None and (new["skip"] or new.get("init")) and check is not None and
                    self.digest.last is not None):
                new["check"] = pager.check_key(dir, name)  # after a compile, the new .rpyc
                new["digest"] = binascii_hexlify(self.digest.last)
                pager.index_new[key] = new
            return rv

        orig_load_script = cls.load_script

        def load_script(self):
            rv = orig_load_script(self)
            pager = getattr(self, "_renpyvita_pager", None)
            if pager is not None:
                pager.close_init_cache(pager.index_new)
                live("paging: %d script files, %d not read this start (PAGING INDEX), %d from the init cache, "
                     "%d paged out%s" % (pager.stats["files"], pager.stats["skipped"], pager.stats["cached"],
                                         pager.stats["paged_out"],
                                         "; init cache: %d files saved" % pager.stats["cache_written"]
                                         if pager.stats["cache_written"] else ""))
                if pager.index_new != pager.index_old:
                    save_paging_index(renpy_pkg, pager.index_new)
            if getattr(self, "_renpyvita_pager", None) is not None:
                # store.layeredimage exists now (python early); init runs next.
                try:
                    if install_lazy_layeredimage(renpy_pkg):
                        live("paging: layered images build their layers when first shown (TEST_REPORT 7cx)")
                except Exception as exc:  # noqa: BLE001 - eager layered images then
                    live("paging: lazy layered images not installed: %r" % (exc,))
            return rv

        orig_save_bytecode = cls.save_bytecode

        def save_bytecode(self):
            rv = orig_save_bytecode(self)
            if getattr(self, "_renpyvita_pager", None) is not None:
                # main.run saves the analysis cache just before this; its
                # parsed Python (every analysed expression) is kept only to
                # skip parsing again (TEST_REPORT 7cx: ~25 MB in Summertime
                # Saga). A later analysis parses what it needs.
                freed = 0
                for modname in ("pyanalysis", "py2analysis", "py3analysis"):
                    mod = getattr(renpy_pkg, modname, None)
                    for attr in ("ccache", "new_ccache"):
                        cache = getattr(mod, attr, None)
                        for table in ("ast_eval_cache", "ast_exec_cache"):
                            d = getattr(cache, table, None)
                            if d is not None:
                                freed += len(d)
                                # Later analyses parse again and keep nothing.
                                setattr(cache, table, _NoStoreDict())
                if freed:
                    live("paging: analysis caches emptied after saving (%d entries)" % freed)
                self._renpyvita_pager.after_init()
            return rv

        cls.finish_load = finish_load
        cls.load_appropriate_file = load_appropriate_file
        cls.load_script = load_script
        cls.save_bytecode = save_bytecode
        cls._renpyvita_paging_hooks = True
    return pager


def install_engine_compat(renpy_pkg):
    """Adds the ENGINE_COMPAT functions the engine lacks; returns their names.
    A function the engine has is never replaced."""

    added = []
    for module, name, source in ENGINE_COMPAT:
        mod = getattr(renpy_pkg, module, None)
        if mod is None or hasattr(mod, name):
            continue
        code = compile(source, "<RenPy-Vita compat renpy.%s.%s>" % (module, name), "exec")
        exec(code, mod.__dict__)  # noqa: S102 - our own constant source
        added.append("renpy.%s.%s" % (module, name))
    return added


def install_null_stdio():
    """Upstream renpy.bootstrap.null_files(), applied earlier (TEST_REPORT 7bu).

    The Vita has no console: Python starts with sys.stdout and sys.stderr set
    to None. Upstream replaces a missing one with a file that discards writes
    when renpy.bootstrap is imported, but the launcher imports renpy.log
    first (log flushing, below), and renpy.log keeps sys.stdout/sys.stderr
    as the "real" files behind its redirectors; with None there, every
    print() from game code raised AttributeError ('NoneType' object has no
    attribute 'write'; WaniGame's utility.rpy). Printed text still reaches
    Ren'Py's log.txt, which the launcher mirrors into the RenPy-Vita log.
    Returns the names replaced."""

    import io
    import sys

    class NullFile(io.IOBase):
        def write(self, s):
            return None

        def read(self, length=None):
            raise IOError("Not implemented.")

        def flush(self):
            return None

    replaced = []
    for name in ("stderr", "stdout"):
        f = getattr(sys, name, None)
        try:
            missing = f is None or f.fileno() < 0
        except Exception:  # noqa: BLE001 - no usable descriptor
            missing = True
        if missing:
            setattr(sys, name, NullFile())
            replaced.append(name)
    return replaced


def install_socket_fallbacks():
    """Name lookups the way an offline PC answers them (TEST_REPORT 7bu).

    The Vita's socket module is the real one (CPython's _socket over newlib and
    SceNet), but there gethostname() asks the network library for the console's
    address and fails without Wi-Fi, where a desktop always has a host name.
    Games call these for flavour (WaniGame: a phone Wi-Fi icon from
    gethostbyname(gethostname()) != "127.0.0.1"). Only those failures get the
    offline answer; every other lookup still fails as it should."""

    import socket

    if getattr(socket.gethostname, "_renpyvita", False):
        return
    real_gethostname = socket.gethostname
    real_gethostbyname = socket.gethostbyname

    # Python 2's socket.error is not an OSError.
    errors = (OSError, socket.error)

    def gethostname():
        try:
            return real_gethostname()
        except errors:
            return "localhost"

    def gethostbyname(name):
        try:
            return real_gethostbyname(name)
        except errors:
            if name in ("localhost", "", gethostname()):
                return "127.0.0.1"
            raise

    gethostname._renpyvita = True
    socket.gethostname = gethostname
    socket.gethostbyname = gethostbyname


# ---- PREPARED FILES (D-073, TEST_REPORT 7dw) -----------------------------
# A big Ren'Py 7 game's first start on the Vita writes files a PC can write
# in a fraction of the time with the same engine release (renpy.org's Ren'Py
# 7.8.7 SDK, with our python_patches_7 applied by the PC tool, has the same
# Python sources as renpy7.zip): the .rpyc of scripts
# whose .rpyc is out of date (Echo: about 5 minutes), Ren'Py's own caches
# (bytecode-27.rpyb, pyanalysis.rpyb, screens.rpyb) and ours (SCRIPT PAGING's
# start index and init cache, the screen expression cache). The PC tool
# (prepare-games.bat / .sh, tools/renpy7_prepare.py) writes them, with a
# manifest, to RenPy-Vita-cache/<game folder>/prepared/ (files/<sha256>,
# flat), next to the converted movies; the owner copies that folder to
# ux0:data/RenPy-Vita/cache/. At the game's start they are copied into the
# game's folder, where the engine would have written them itself, and
# nowhere else:
# - a cache file only under game/cache/ and only one of PREPARED_CACHE_FILES;
# - a script's .rpyc only when its source (.rpy, .rpym, _ren.py) is there,
#   and only over the .rpyc the PC started from (its size and sha256 in the
#   manifest) or where there was none: a game updated since, or one the Vita
#   already compiled itself, keeps its own;
# - every file is checked against the manifest's size and sha256 first (a
#   copy cut short is skipped), and paths are plain relative names.
# Each manifest is installed once (its sha256 in game/cache/
# renpyvita-prepared.txt). Every cache checks its own entries as when the
# Vita writes it, so a prepared file that does not match is ignored, not
# used.
PREPARED_DIR = "prepared"
PREPARED_FORMAT = 1
PREPARED_MARKER = "renpyvita-prepared.txt"
PREPARED_CACHE_FILES = ("renpyvita-paging.json", "renpyvita-init.bin", "renpyvita-screens.bin",
                        "bytecode-27.rpyb", "pyanalysis.rpyb", "screens.rpyb")
PREPARED_SCRIPT_SOURCES = {".rpyc": (".rpy", "_ren.py"), ".rpymc": (".rpym",)}


def prepared_rel_ok(rel):
    """A manifest path: relative, '/'-separated, no '.', '..' or empty
    parts, no drive or device names, no backslashes."""
    try:
        text = (str, unicode)  # noqa: F821 - Python 2
    except NameError:
        text = (str,)
    if not isinstance(rel, text) or not rel or len(rel) > 240:
        return False
    if rel.startswith("/") or "\\" in rel or ":" in rel or "\0" in rel:
        return False
    return all(part not in ("", ".", "..") for part in rel.split("/"))


def prepared_kind(rel):
    """'cache', 'script' or None (refused)."""
    if not prepared_rel_ok(rel):
        return None
    parts = rel.split("/")
    if len(parts) == 2 and parts[0] == "cache" and parts[1] in PREPARED_CACHE_FILES:
        return "cache"
    if parts[0] in ("cache", "saves"):
        return None
    for ext in PREPARED_SCRIPT_SOURCES:
        if rel.endswith(ext) and len(parts[-1]) > len(ext):
            return "script"
    return None


def _sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(1 << 20)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def install_prepared_files(game_base, cache_dir, engine_version, python_major):
    """Copies the PC's prepared files (PREPARED FILES) from
    <cache_dir>/prepared/ into the game's folder. Returns log lines."""
    import hashlib
    import json
    import os
    import shutil

    src_dir = os.path.join(cache_dir, PREPARED_DIR)
    manifest_path = os.path.join(src_dir, "manifest.json")
    if not os.path.isfile(manifest_path):
        return []
    with open(manifest_path, "rb") as f:
        raw = f.read()
    manifest_id = hashlib.sha256(raw).hexdigest()
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except ValueError:
        return ["prepared: %s is not readable; not used" % manifest_path]
    if not isinstance(manifest, dict) or manifest.get("format") != PREPARED_FORMAT:
        return ["prepared: files from another version of the PC tool; not used (prepare the game again)"]
    if (manifest.get("python") != python_major or
            engine_release(manifest.get("engine")) != engine_release(engine_version)):
        return ["prepared: made for Ren'Py %s (Python %s), this engine is %s; not used"
                % (manifest.get("engine"), manifest.get("python"), engine_version)]
    gamedir_name = manifest.get("gamedir", "game")
    if not prepared_rel_ok(gamedir_name) or "/" in gamedir_name:
        return ["prepared: bad game folder name in the manifest; not used"]
    gamedir = os.path.join(game_base, gamedir_name)
    if not os.path.isdir(gamedir):
        return ["prepared: %s has no %s folder; not used" % (game_base, gamedir_name)]
    marker = os.path.join(gamedir, "cache", PREPARED_MARKER)
    try:
        with open(marker, "r") as f:
            if f.read().strip() == manifest_id:
                return []
    except (IOError, OSError):
        pass

    done = {"cache": 0, "script": 0}
    skipped = []
    for entry in manifest.get("files", []):
        rel = entry.get("path") if isinstance(entry, dict) else None
        kind = prepared_kind(rel)
        if kind is None:
            skipped.append("%r: not a file the PC tool prepares" % (rel,))
            continue
        digest = entry.get("sha256")
        if not isinstance(digest, (type(u""), str)) or len(digest) != 64 or digest.strip("0123456789abcdef"):
            skipped.append("%s: no sha256 in the manifest" % rel)
            continue
        # Flat, by content: the Vita opens nothing more than 10 folders
        # below ux0: (D-060), and a game's own folders would add to it.
        src = os.path.join(src_dir, "files", digest)
        dst = os.path.join(gamedir, *rel.split("/"))
        try:
            if os.path.getsize(src) != entry.get("size") or _sha256_file(src) != digest:
                skipped.append("%s: the copy on the memory card is not the PC's (copy it again)" % rel)
                continue
            if kind == "script":
                ext = ".rpymc" if rel.endswith(".rpymc") else ".rpyc"
                stem = dst[:-len(ext)]
                if not any(os.path.isfile(stem + s) for s in PREPARED_SCRIPT_SOURCES[ext]):
                    skipped.append("%s: no source script next to it" % rel)
                    continue
                if os.path.isfile(dst):
                    have = _sha256_file(dst)
                    if have == digest:
                        continue
                    old = entry.get("replaces") or {}
                    if have != old.get("sha256"):
                        skipped.append("%s: the game's own .rpyc is not the one the PC started from; kept" % rel)
                        continue
                elif entry.get("replaces"):
                    skipped.append("%s: the game has no .rpyc where the PC had one; not added" % rel)
                    continue
            parent = os.path.dirname(dst)
            if not os.path.isdir(parent):
                os.makedirs(parent)
            tmp = dst + ".renpyvita-new"
            shutil.copyfile(src, tmp)
            if os.path.exists(dst):
                os.remove(dst)
            os.rename(tmp, dst)
            done[kind] += 1
        except (IOError, OSError) as exc:
            skipped.append("%s: %s" % (rel, exc))
    lines = ["prepared: %d cache files and %d compiled scripts from the PC copied into the game (D-073)"
             % (done["cache"], done["script"])]
    lines.extend("prepared: skipped " + s for s in skipped[:20])
    if len(skipped) > 20:
        lines.append("prepared: ... %d more skipped" % (len(skipped) - 20))
    try:
        if not os.path.isdir(os.path.dirname(marker)):
            os.makedirs(os.path.dirname(marker))
        with open(marker, "w") as f:
            f.write(manifest_id + "\n")
    except (IOError, OSError) as exc:
        lines.append("prepared: could not record the install (%s); it is checked again next start" % exc)
    return lines


def install_prepare_pass(renpy_pkg):
    """RENPY_VITA_PREPARE=1, the PC tool only (tools/renpy7_prepare.py, run
    with Ren'Py's `quit` command): before the command ends the game,
    prepare the screens once (with the screen expression cache: they are
    deferred to the first interaction on the Vita, which `quit` never
    reaches) and save Ren'Py's analysis and bytecode caches again with what
    that pass compiled."""
    args = renpy_pkg.arguments
    mod = fast_layers_register_module()
    if getattr(args.post_init, "__module__", None) == mod.__name__:
        return False
    mod.prepare_pass = {"post_init": args.post_init}
    args.post_init = mod.prepare_post_init
    return True


def prepare_post_init():
    """renpy.arguments.post_init under RENPY_VITA_PREPARE (see
    install_prepare_pass)."""
    import time
    import renpy

    state = fast_layers_register_module().prepare_pass
    t0 = time.time()
    renpy.display.screen.prepare_screens()
    t1 = time.time()
    renpy.pyanalysis.save_cache()
    renpy.game.script.save_bytecode()
    live("prepare: screens prepared in %.1f s, analysis and bytecode saved in %.1f s"
         % (t1 - t0, time.time() - t1))
    return state["post_init"]()


def boot_game(renpy_base, game_base, data_dir, renderer="gles2", fixture=False, command=None):
    """Run the game in ``game_base`` with the engine whose ``renpy/common``
    lives under ``renpy_base``. Returns when the game quits.

    Returns ``{"ok", "exit_status", "lines"}``; ``lines`` include the tail
    of Ren'Py's own log.txt and any traceback.txt / errors.txt it wrote.
    """

    import os
    import sys
    import time
    import traceback
    import types

    lines = []
    result = {"ok": False, "exit_status": None, "lines": lines}

    if is_vita_paths():
        install_vita_paths()
        os.environ.setdefault("HOME", data_dir)
        lines.append("boot: device paths enabled (cwd %r)" % os.getcwd())

    if is_vita_paths():
        try:
            install_socket_fallbacks()
        except Exception as exc:  # noqa: BLE001 - games without sockets still run
            lines.append("boot: socket fallbacks not installed: %r" % (exc,))

    saves = data_dir + "/saves"
    tmp = data_dir + "/tmp"
    for d in (saves, tmp):
        if not os.path.isdir(d):
            os.makedirs(d)

    os.environ["RENPY_RENDERER"] = renderer
    os.environ["RENPY_PATH_TO_SAVES"] = saves
    os.environ["TMPDIR"] = tmp
    # Ren'Py sizes its offscreen FBO and its texture tiles from
    # config.max_texture_size (4096x4096 by default). 2048 (D-045): one
    # texture for 1080p backgrounds and sprites (1024 split them into tiles,
    # which exposed an upstream bug, TEST_REPORT 7bj, and multiplied draws);
    # the FBO costs 16 MiB of colour now that it has no MSAA and no depth
    # (D-044, bridge). Was 1024 (TEST_REPORT 7ah).
    os.environ.setdefault("RENPY_MAX_TEXTURE_SIZE", "2048")
    # Images are premultiplied on the CPU and uploaded once (native patch
    # 0003, TEST_REPORT 7br): upstream's FBO pass ends in glCopyTexImage2D,
    # which VitaGL can only serve by reading the framebuffer back (~250 ms
    # per 1080p image, and a wait for the GPU).
    os.environ.setdefault("RENPY_VITA_CPU_PREMULTIPLY", "1")
    # Render-to-texture into the texture itself rather than glCopyTexImage2D,
    # the same readback (Ren'Py 7 native patch 0104, TEST_REPORT 7ct): off
    # until it is proven on the device. Twice the Vita powered off with it on
    # while VitaGL was out of memory (7cu, 7cv): VitaGL's emergency collection
    # frees the render targets and depth buffers the patch's framebuffers
    # churn while a scene may still use them. RENPY_VITA_RTT_DIRECT=1 to try.
    os.environ.setdefault("RENPY_VITA_RTT_DIRECT", "0")

    for stale in ("traceback.txt", "errors.txt"):
        path = game_base + "/" + stale
        if os.path.exists(path):
            os.unlink(path)

    launcher_path = renpy_base + "/renpy.py"
    # Bytes: compile() honours the file's coding line, on both Pythons
    # (Python 2 refuses a coding line in a unicode string).
    with open(launcher_path, "rb") as f:
        source = f.read()

    # Upstream renpy.py, loaded as a module and registered so that
    # renpy.__main__ = sys.modules[__name__] (renpy.py main()) resolves.
    module = types.ModuleType("renpy_vita_main")
    module.__file__ = launcher_path
    sys.modules[module.__name__] = module
    exec(compile(source, launcher_path, "exec"), module.__dict__)

    # Python 2 embedded has no sys.argv unless the host sets one (pyhost2.c
    # does since TEST_REPORT 7cp).
    saved_argv = getattr(sys, "argv", None)
    sys.argv = [launcher_path, game_base] + ([command] if command else [])
    lines.append("boot: renpy.py main() for %s (renderer %s%s)" % (game_base, renderer,
                                                                    ", command " + command if command else ""))

    # Hang diagnostics (TEST_REPORT 7ai: a black screen with no crash).
    # Ren'Py opens its log.txt unflushed; make every line reach the card so
    # the file is complete up to a hang. And snapshot every thread's Python
    # stack to <data>/boot_stacks.txt every 5 s until the game returns.
    stop_watchdog = None
    try:
        replaced = install_null_stdio()
        if replaced:
            lines.append("boot: no console: sys.%s discard writes (as upstream null_files)"
                         % " and sys.".join(replaced))
    except Exception as exc:  # noqa: BLE001 - reported
        lines.append("boot: stdio check failed: %r" % (exc,))
    try:
        import renpy.log

        orig_log_write = renpy.log.LogFile.write

        # LogFile objects are module globals created at import time, possibly
        # before this runs, so switch each one to flushing on its first write
        # (upstream turns flush off by itself if flushing ever fails).
        def log_write(self, s, *args):
            if not getattr(self, "_vita_flush", False):
                self._vita_flush = True
                self.flush = True
            rv = orig_log_write(self, s, *args)
            # Mirror Ren'Py's main log.txt into the RenPy-Vita log, live.
            if getattr(self, "name", None) == "log" and not getattr(self, "raw_write", False):
                try:
                    text = s.decode("latin-1") if isinstance(s, bytes) else s
                    text = text % args if args else text
                    for part in text.splitlines():
                        live("renpy: " + part)
                except Exception:  # noqa: BLE001 - diagnostics only
                    pass
            return rv

        if not getattr(renpy.log.LogFile, "_vita_flush_patched", False):
            renpy.log.LogFile.write = log_write
            renpy.log.LogFile._vita_flush_patched = True
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        lines.append("boot: log flushing not enabled: %r" % (exc,))

    # Image cache sized for the Vita (TEST_REPORT 7ay, D-041; since D-062 the
    # app sets RENPY_VITA_IMAGE_CACHE_MB from the GPU memory free at game
    # start, app/memory_budget.c; 80 remains the fallback). Upstream's
    # default config.image_cache_size_mb = 400 is sized for desktops; the
    # Vita has a 96 MiB VitaGL CDRAM pool for every texture (D-027), so
    # Ren'Py would never evict before running out. This only changes the
    # starting value: a game that sets config.image_cache_size(_mb) itself
    # still wins, and RENPY_VITA_IMAGE_CACHE_MB overrides it for tests.
    # renpy.config cannot be imported before bootstrap (it needs modules
    # import_all() loads first), so the value is set at the end of
    # import_all(), just before upstream snapshots every module for
    # reloads (renpy.backup.backup()); a reload then restores our default.
    try:
        import renpy

        cache_mb = int(os.environ.get("RENPY_VITA_IMAGE_CACHE_MB", "80"))
        mipmap = os.environ.get("RENPY_VITA_MIPMAP", "0") == "1"
        if True:
            def apply_vita_defaults():
                try:
                    added = install_engine_compat(renpy)
                    if added:
                        live("boot: restored for older games: %s" % ", ".join(added))
                except Exception as exc:  # noqa: BLE001 - only those games need it
                    live("boot: engine compat not installed: %r" % (exc,))
                hooks = engine_hooks_supported(renpy)
                if os.environ.get("RENPY_VITA_SCREEN_CLIP", "1") == "1":
                    try:
                        if install_screen_clip(renpy):
                            live("boot: what a frame draws past the game's screen is kept off the bars around "
                                 "it, as OpenGL's viewport does on a PC (TEST_REPORT 7dh, 7dt)")
                    except Exception as exc:  # noqa: BLE001 - unclipped then
                        live("boot: screen clip not installed: %r" % (exc,))
                if os.environ.get("RENPY_VITA_FOCUS_FIX", "1") == "1":
                    try:
                        if install_focus_fixes(renpy):
                            live("boot: hover transitions do not swallow taps, and the d-pad reaches buttons "
                                 "a hovered one disables (TEST_REPORT 7du)")
                    except Exception as exc:  # noqa: BLE001 - upstream's focus then
                        live("boot: focus fixes not installed: %r" % (exc,))
                if os.environ.get("RENPY_VITA_PREDICT_SLICE", "1") == "1":
                    try:
                        ms = float(os.environ.get("RENPY_VITA_PREDICT_SLICE_MS", "4"))
                        if install_predict_slice(renpy, ms / 1000.0):
                            live("boot: image prediction gets %.0f ms a frame while frames are late (TEST_REPORT "
                                 "7dv)" % ms)
                    except Exception as exc:  # noqa: BLE001 - upstream's prediction then
                        live("boot: prediction slice not installed: %r" % (exc,))
                # Both engines (TEST_REPORT 7dj): Summertime Saga 21.0 (Ren'Py
                # 8.5.3) asks for 512 MB; 8.5.3's Cache.init is 7.8.7's.
                if os.environ.get("RENPY_VITA_IMAGE_CACHE_CAP", "1") == "1":
                    try:
                        install_image_cache_cap(renpy, cache_mb)
                    except Exception as exc:  # noqa: BLE001 - the game's own limit then
                        live("boot: image cache cap not installed: %r" % (exc,))
                # Both engines (TEST_REPORT 7dm).
                rollback_cap = int(os.environ.get("RENPY_VITA_ROLLBACK_LENGTH", str(ROLLBACK_LENGTH_VITA)) or 0)
                if rollback_cap > 0:
                    try:
                        install_rollback_cap(renpy, rollback_cap)
                    except Exception as exc:  # noqa: BLE001 - the game's own length then
                        live("boot: rollback cap not installed: %r" % (exc,))
                if os.environ.get("RENPY_VITA_LOW_MEMORY_SAVE", "1") == "1":
                    try:
                        install_low_memory_save(renpy)
                    except Exception as exc:  # noqa: BLE001 - upstream's save then
                        live("boot: low-memory save not installed: %r" % (exc,))
                if hooks and os.environ.get("RENPY_VITA_HEAP_WATCH", "1") == "1":
                    try:
                        import _renpyvita
                        if hasattr(_renpyvita, "heap_info") and install_heap_watch(renpy, _renpyvita.heap_info):
                            size, used, big = _renpyvita.heap_info()
                            live("boot: Python heap %.0f MiB%s; a game that fills %.0f%% of it gets a bigger "
                                 "heap at its next start (TEST_REPORT 7dl)"
                                 % (size / 1048576.0, " (big-heap mode)" if big else "", HEAP_WATCH_FULL * 100))
                    except ImportError:
                        pass  # the PC twin: no Vita heap
                    except Exception as exc:  # noqa: BLE001 - no marker then
                        live("boot: heap watch not installed: %r" % (exc,))
                if not mipmap and os.environ.get("RENPY_VITA_NO_AUTO_MIPMAP", "1") == "1":
                    try:
                        install_no_auto_mipmap(renpy)
                    except Exception as exc:  # noqa: BLE001 - the game's setting then
                        live("boot: auto mipmaps not turned off: %r" % (exc,))
                if not hooks:
                    try:
                        if install_walkdir_7(renpy):
                            live("boot: Ren'Py 7 file walk takes entry types from the listing (TEST_REPORT 7cq)")
                    except Exception as exc:  # noqa: BLE001 - upstream's walk then
                        live("boot: Ren'Py 7 file walk not installed: %r" % (exc,))
                    try:
                        install_compile_log_7(renpy)
                    except Exception as exc:  # noqa: BLE001 - diagnostics only
                        live("boot: Ren'Py 7 compile log not installed: %r" % (exc,))
                    limit = int(os.environ.get("RENPY_VITA_SCRIPT_LIMIT_MB", "0") or 0)
                    if limit > 0:
                        try:
                            install_script_size_check(renpy, limit)
                        except Exception as exc:  # noqa: BLE001 - the game then just tries
                            live("boot: script size check not installed: %r" % (exc,))
                    try:
                        half, why = image_half_choice(data_dir, os.environ.get("RENPY_VITA_MOVIE_CACHE"))
                        install_image_half(renpy, half, why)
                        live("boot: images of games drawn at twice the screen's size or more: %s (D-063, D-064; "
                             "Ren'Py 7 since TEST_REPORT 7cv)" % ("half size" if half else "full size, " + why))
                    except Exception as exc:  # noqa: BLE001 - full-size images then
                        live("boot: half-size images not installed: %r" % (exc,))
                    # Mipmaps off, as config.mipmap = False below does on
                    # Ren'Py 8 (D-041): 7.8.7 has no config.mipmap, every
                    # texture got a chain, and VitaGL builds it at
                    # power-of-two sizes: 22 MB of GPU memory per 1920x1080
                    # image, which ran Lake of Voices out (TEST_REPORT 7cv).
                    if not mipmap:
                        renpy.config.max_mipmap_level = 0
                    live("boot: Ren'Py 7: config.max_mipmap_level %r (upstream 1000)"
                         % renpy.config.max_mipmap_level)
                    if os.environ.get("RENPY_VITA_LAYER_INDEX", "1") == "1":
                        # After init (every layered image defined), before
                        # the first show (TEST_REPORT 7da).
                        renpy.config.display_start_callbacks.append(fast_layers_register_module().fast_layers_start)
                    if os.environ.get("RENPY_VITA_OLD_TIMERS", "1") == "1":
                        try:
                            if install_old_timers(renpy):
                                live("boot: timers of games made before Ren'Py 7.5 start at their first event, "
                                     "as there (TEST_REPORT 7df)")
                        except Exception as exc:  # noqa: BLE001 - 7.8.7's timers then
                            live("boot: old timers not installed: %r" % (exc,))
                    if os.environ.get("RENPY_VITA_FREE_MEMORY", "1") == "1":
                        try:
                            if install_vita_free_memory(renpy, cache_mb):
                                live("boot: renpy.free_memory keeps up to %d MB of images and collects garbage "
                                     "fully only when the heap grew (TEST_REPORT 7db)" % cache_mb)
                        except Exception as exc:  # noqa: BLE001 - upstream's then
                            live("boot: free_memory not replaced: %r" % (exc,))
                    if os.environ.get("RENPY_VITA_LOOSE_INDEX", "1") == "1":
                        try:
                            if install_loose_file_index(renpy):
                                live("boot: names that are not loose files are not looked for on the memory card "
                                     "(TEST_REPORT 7db)")
                        except Exception as exc:  # noqa: BLE001 - upstream's lookups then
                            live("boot: loose file index not installed: %r" % (exc,))
                    if os.environ.get("RENPY_VITA_FAST_ROUND", "1") == "1":
                        try:
                            live("boot: round() without decimal in %d engine modules (TEST_REPORT 7db)"
                                 % install_fast_round(renpy))
                        except Exception as exc:  # noqa: BLE001 - newround then
                            live("boot: fast round not installed: %r" % (exc,))
                    if os.environ.get("RENPY_VITA_DEFER_SCREENS", "1") == "1":
                        try:
                            if install_deferred_screen_prepare(renpy):
                                live("boot: screens are prepared once, at the first interaction (TEST_REPORT 7db)")
                        except Exception as exc:  # noqa: BLE001 - upstream's passes then
                            live("boot: deferred screen preparation not installed: %r" % (exc,))
                    if os.environ.get("RENPY_VITA_PREPARE") == "1" and install_prepare_pass(renpy):
                        live("boot: PC preparation: the screens are prepared before the command ends (D-073)")
                    # Converted movies (D-059): the launcher's movie cache is
                    # used by both engines (overlay_install maps the files);
                    # here their size, and the frame counts (TEST_REPORT 7dr).
                    try:
                        scaled = install_movie_scale(renpy, os.environ.get("RENPY_VITA_MOVIE_CACHE"))
                        live("boot: Ren'Py 7: %d converted movies drawn at their original size" % scaled)
                    except Exception as exc:  # noqa: BLE001 - converted movies then look small
                        live("boot: converted movie size not installed: %r" % (exc,))
                    try:
                        install_movie_stats(renpy)
                    except Exception as exc:  # noqa: BLE001 - no movie frame counts then
                        live("boot: movie frame counts not installed: %r" % (exc,))
                    live("boot: Ren'Py %s: RenPy-Vita's other engine hooks (deep files, FontGroup ranges, "
                         "presplash throttle, tolerant file walk) are not ported to Ren'Py 7 yet (R7-4); upstream "
                         "behaviour" % renpy.version_only)
                if hooks:
                    try:
                        if os.environ.get("RENPY_VITA_PYC_IMPORTS", "1") == "1" and install_pyc_imports(renpy):
                            live("boot: Python modules shipped as .pyc only can be imported (TEST_REPORT 7dg)")
                    except Exception as exc:  # noqa: BLE001 - .py modules only then
                        live("boot: .pyc imports not installed: %r" % (exc,))
                    try:
                        if install_fontgroup_ranges(renpy):
                            live("boot: FontGroup keeps ranges of %d+ characters as ranges (D-062)"
                                 % renpy.text.font._renpyvita_range_min)
                    except Exception as exc:  # noqa: BLE001 - upstream's FontGroup then
                        live("boot: compact FontGroup ranges not installed: %r" % (exc,))
                    try:
                        half, why = image_half_choice(data_dir, os.environ.get("RENPY_VITA_MOVIE_CACHE"))
                        install_image_half(renpy, half, why)
                        live("boot: images of games drawn at twice the screen's size or more: %s (D-063, D-064)"
                             % ("half size" if half else "full size, " + why))
                    except Exception as exc:  # noqa: BLE001 - full-size images then
                        live("boot: half-size images not installed: %r" % (exc,))
                    try:
                        install_presplash_throttle(renpy)
                    except Exception as exc:  # noqa: BLE001 - upstream's 24 Hz then
                        live("boot: presplash throttle not installed: %r" % (exc,))
                    try:
                        scaled = install_movie_scale(renpy, os.environ.get("RENPY_VITA_MOVIE_CACHE"))
                        if scaled:
                            live("boot: %d converted movies drawn at their original size" % scaled)
                    except Exception as exc:  # noqa: BLE001 - converted movies then look small
                        live("boot: converted movie size not installed: %r" % (exc,))
                    try:
                        install_movie_stats(renpy)
                    except Exception as exc:  # noqa: BLE001 - no movie frame counts then
                        live("boot: movie frame counts not installed: %r" % (exc,))
                    try:
                        install_tolerant_walkdir(renpy)
                    except Exception as exc:  # noqa: BLE001 - upstream's walk then
                        live("boot: tolerant file walk not installed: %r" % (exc,))
                    try:
                        served = install_deep_files(renpy, os.environ.get("RENPY_VITA_MOVIE_CACHE"))
                        if served:
                            live("boot: %d game files nested too deep for the Vita come from the cache (D-061)"
                                 % served)
                    except Exception as exc:  # noqa: BLE001 - those files are then missing
                        live("boot: deep game files not served: %r" % (exc,))
                renpy.config.image_cache_size_mb = cache_mb
                # Mipmaps off (D-041 addendum, TEST_REPORT 7bd): VitaGL builds
                # a mip chain for an NPOT texture (Ren'Py's 1001x563 tiles of
                # large images) with power-of-two offsets, so the levels are
                # sampled from the wrong place (garbled bands on device,
                # black in Vita3K) and each tile costs a 1024x1024 chain of
                # VRAM. Games that ask for mipmap=True per image still get it.
                renpy.config.mipmap = mipmap
                live("boot: image cache default %d MB (upstream 400); config.mipmap %r (upstream True)"
                     % (cache_mb, mipmap))
                # The Select overlay (D-051): pad events go through our map
                # (a game that sets config.map_pad_event itself wins), and the
                # screen and keymap are added once the display starts, after
                # every init block has set config.underlay.
                # Both engines (R7-4): the overlay uses only public Ren'Py
                # settings and screens, checked against 7.8.7 (TEST_REPORT 7cr).
                if os.environ.get("RENPY_VITA_OVERLAY", "1") == "1":
                    overlay = overlay_register_module()
                    renpy.config.map_pad_event = overlay.overlay_map_pad_event
                    renpy.config.display_start_callbacks.append(overlay.overlay_install)

            if getattr(renpy.backup, "backup", None) is not None:
                # Ren'Py 8: import_all() ends with renpy.backup.backup().
                if not getattr(renpy.backup, "_vita_defaults", False):
                    orig_backup = renpy.backup.backup

                    def backup_with_vita_defaults():
                        apply_vita_defaults()
                        orig_backup()

                    renpy.backup.backup = backup_with_vita_defaults
                    renpy.backup._vita_defaults = True
            elif not getattr(renpy.Backup, "_vita_defaults", False):
                # Ren'Py 7: renpy.backup is None until import_all() ends
                # with `backup = Backup()`. The class is wrapped in place, so
                # it still pickles by reference.
                orig_init = renpy.Backup.__init__

                def init_with_vita_defaults(self, *args, **kwargs):
                    apply_vita_defaults()
                    orig_init(self, *args, **kwargs)

                renpy.Backup.__init__ = init_with_vita_defaults
                renpy.Backup._vita_defaults = True
    except Exception as exc:  # noqa: BLE001 - reported, not fatal
        lines.append("boot: image cache default not set: %r" % (exc,))
    # Files a PC prepared for this game (PREPARED FILES), before the engine
    # looks for them.
    prepared_cache = os.environ.get("RENPY_VITA_MOVIE_CACHE")
    if prepared_cache and os.environ.get("RENPY_VITA_PREPARED", "1") == "1":
        try:
            import renpy
            for line in install_prepared_files(game_base, prepared_cache, getattr(renpy, "version_only", ""),
                                               sys.version_info[0]):
                live(line)
                lines.append(line)
        except Exception as exc:  # noqa: BLE001 - the Vita writes them itself then
            live("prepared: not installed: %r" % (exc,))
    try:
        stop_watchdog = start_stack_watchdog(data_dir + "/boot_stacks.txt", 5.0,
                                             "while %s runs" % game_base)
        lines.append("boot: stack watchdog -> %s/boot_stacks.txt" % data_dir)
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        lines.append("boot: stack watchdog not enabled: %r" % (exc,))
    stop_freeze_watch = None
    try:
        import _renpyvita
        if hasattr(_renpyvita, "frame_age"):
            stop_freeze_watch = start_freeze_watch(_renpyvita.frame_age, live)
            lines.append("boot: freeze watch: the main thread's stack goes to the log after 2 s without a frame (D-067)")
    except ImportError:
        pass  # the PC: no frame counter
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        lines.append("boot: freeze watch not enabled: %r" % (exc,))

    live("boot: entering upstream renpy.py main() (live line; the full report follows when it returns)")
    t0 = time_monotonic()
    status = None
    try:
        module.main()
        status = 0
    except SystemExit as exc:
        status = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    except BaseException as exc:  # noqa: BLE001 - reported with traceback
        status = -1
        lines.append("FAIL %s: %s" % (type(exc).__name__, exc))
        for tb_line in traceback.format_exc().splitlines()[-24:]:
            lines.append("  " + tb_line)
    finally:
        if saved_argv is not None:
            sys.argv = saved_argv
        if stop_watchdog is not None:
            stop_watchdog()
        if stop_freeze_watch is not None:
            stop_freeze_watch()

    lines.append("boot: game returned exit status %r after %.2f s" % (status, time_monotonic() - t0))
    try:
        import renpy.display.im

        limit = renpy.display.im.cache.cache_limit
        lines.append("boot: image cache limit in effect: %.1f MB" % (limit * 4 / 1048576.0))
    except Exception:  # noqa: BLE001 - diagnostics only
        pass
    result["exit_status"] = status

    # Ren'Py's own evidence, written into the game's base directory.
    marks = []
    for name in ("log.txt", "traceback.txt", "errors.txt"):
        path = game_base + "/" + name
        if not os.path.exists(path):
            continue
        with _open_text(path, "r", errors="replace") as f:
            content = f.read().splitlines()
        if name == "log.txt":
            marks = [l for l in content if "BOOT-FIXTURE:" in l or "COMPILE-MODULES:" in l]
            keep = content[-60:]
        else:
            keep = content[-40:]
        lines.append("---- %s (%d lines, last %d) ----" % (name, len(content), len(keep)))
        lines.extend("  " + l for l in keep)

    result["marks"] = marks
    if _script_check["reason"]:
        result["reason"] = _script_check["reason"]
    # A user's game succeeds by quitting normally; the boot fixture must also
    # have reached its last mark (TEST_REPORT 7bd: requiring the mark for
    # every game made each normal quit report an error).
    result["ok"] = status == 0 and (not fixture or any("dialogue shown" in m for m in marks))
    return result
