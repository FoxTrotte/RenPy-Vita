#!/usr/bin/env python3
"""Prepare Ren'Py games for RenPy-Vita on a PC (D-059, D-073).

Started by prepare-games.bat (Windows) or prepare-games.sh (Linux, macOS)
at the top of the repository; drag game folders onto them, or start them
and drag the folders into the window. For each game:

- movies: converted to what the Vita plays in hardware (tools/convert_movies.py,
  the same rules as the Vita's own converter);
- Ren'Py 7 games: the work the Vita does at a game's first start (scripts
  recompiled, start caches written) is done here, with renpy.org's Ren'Py
  7.8.7, the release RenPy-Vita runs them on (tools/renpy7_prepare.py).

Everything goes to RenPy-Vita-cache/<game folder>/, to be copied into
ux0:data/RenPy-Vita/cache/ on the Vita. The games' own files are only read.

What is missing is downloaded once into .renpy-vita-tools/, from fixed
versions whose SHA-256 is checked here: FFmpeg (Windows, Linux; on macOS
through Homebrew) and the Ren'Py 7.8.7 SDK (only the parts that run scripts).

Needs Python 3.8+ (prepare-games.bat downloads one on Windows).
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    # Windows' embeddable Python ignores the script's folder (python312._pth).
    sys.path.insert(0, HERE)

import convert_movies  # noqa: E402

REPO = os.path.dirname(HERE)
TOOLS = os.environ.get("RENPY_VITA_TOOLS_DIR") or os.path.join(REPO, ".renpy-vita-tools")
OUT_DEFAULT = os.path.join(REPO, "RenPy-Vita-cache")
USER_AGENT = "RenPy-Vita-prepare/1"

# Pinned downloads: (url, sha256, size). Checked before anything is unpacked.
RENPY7_SDK = ("https://www.renpy.org/dl/7.8.7/renpy-7.8.7-sdk.tar.bz2",
              "65466068af7c181a143f13d84b0ddf7a6aa58dd8d26e7ccd97cdcadecabcae5a", 155464813)
RENPY7_RELEASE = "7.8.7"
FFMPEG = {
    # gyan.dev's essentials build (GPL, with libx264), mirrored on GitHub.
    "windows": ("https://github.com/GyanD/codexffmpeg/releases/download/7.1.1/ffmpeg-7.1.1-essentials_build.zip",
                "04861d3339c5ebe38b56c19a15cf2c0cc97f5de4fa8910e4d47e5e6404e4a2d4", 92234348),
    # John Van Sickle's static builds (GPL, with libx264).
    "linux-x86_64": ("https://johnvansickle.com/ffmpeg/old-releases/ffmpeg-6.0.1-amd64-static.tar.xz",
                     "28268bf402f1083833ea269331587f60a242848880073be8016501d864bd07a5", 41164188),
    "linux-aarch64": ("https://johnvansickle.com/ffmpeg/old-releases/ffmpeg-6.0.1-arm64-static.tar.xz",
                      "7dbd8e2f47bd83de591b9d6ea70e67d32d9aa97e7d47ae402b60c2fe3fd4d0ab", 18994172),
}
FFMPEG_MIN = (5, 1)


# ---- looks -------------------------------------------------------------------

class Style:
    on = False
    codes = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "blue": "34",
             "magenta": "35", "cyan": "36"}

    @classmethod
    def setup(cls):
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError):
                pass
        if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
            return
        if os.name == "nt":
            try:
                import ctypes
                k = ctypes.windll.kernel32
                h = k.GetStdHandle(-11)
                mode = ctypes.c_uint32()
                if not k.GetConsoleMode(h, ctypes.byref(mode)) or not k.SetConsoleMode(h, mode.value | 0x0004):
                    return
            except Exception:  # noqa: BLE001 - plain text then
                return
        cls.on = True


# Windows' console fonts (Consolas, Lucida Console) have the WGL4 symbols
# only: no check marks, arrows or rounded corners.
if os.name == "nt":
    G = {"tl": "┌", "tr": "┐", "bl": "└", "br": "┘", "h": "─", "v": "│", "step": "►", "ok": "√", "fail": "×",
         "dot": "·", "full": "█", "empty": "░"}
else:
    G = {"tl": "╭", "tr": "╮", "bl": "╰", "br": "╯", "h": "─", "v": "│", "step": "▶", "ok": "✔", "fail": "✘",
         "dot": "·", "full": "█", "empty": "░"}


def paint(text, *styles):
    if not Style.on or not styles:
        return text
    return "\033[%sm%s\033[0m" % (";".join(Style.codes[s] for s in styles), text)


def say(text=""):
    print(text, flush=True)


def banner():
    lines = ["RenPy-Vita  -  game preparation",
             "Movies for the Vita's video chip, and quick first starts for Ren'Py 7 games"]
    width = max(len(l) for l in lines) + 4
    say()
    say(paint("  " + G["tl"] + G["h"] * width + G["tr"], "cyan"))
    for i, l in enumerate(lines):
        say(paint("  " + G["v"] + "  ", "cyan") + paint(l.ljust(width - 2), "bold" if i == 0 else "dim") +
            paint(G["v"], "cyan"))
    say(paint("  " + G["bl"] + G["h"] * width + G["br"], "cyan"))
    say()


def step(text):
    say()
    say(paint(G["step"] + " ", "magenta") + paint(text, "bold"))


def ok(text):
    say("  " + paint(G["ok"], "green") + " " + text)


def warn(text):
    say("  " + paint("!", "yellow", "bold") + " " + text)


def fail(text):
    say("  " + paint(G["fail"], "red", "bold") + " " + text)


def info(text):
    say("    " + paint(text, "dim"))


def human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return str(n)


def progress(label, done, total, t0):
    width = 28
    frac = min(1.0, done / float(total)) if total else 0.0
    bar = G["full"] * int(frac * width) + G["empty"] * (width - int(frac * width))
    rate = done / max(0.001, time.time() - t0)
    line = "  %s %s %3d%%  %s of %s  %s/s" % (label, paint(bar, "cyan"), frac * 100, human(done), human(total),
                                               human(rate))
    sys.stdout.write("\r" + line + "   ")
    sys.stdout.flush()


# ---- downloads -----------------------------------------------------------------

class Problem(Exception):
    """Something the person can act on; the message says what."""


def download(pin, dest_dir, label):
    """Downloads a pinned file (url, sha256, size) into dest_dir once; returns
    its path. A file whose SHA-256 is not the pinned one is never kept."""
    url, sha, size = pin
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, url.rsplit("/", 1)[-1])
    if os.path.isfile(path) and os.path.getsize(path) == size and sha256_file(path) == sha:
        return path
    part = path + ".part"
    say("  Downloading %s (%s) from %s" % (label, human(size), url.split("/")[2]))
    h = hashlib.sha256()
    got = 0
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            last = 0.0
            while True:
                block = r.read(1 << 16)
                if not block:
                    break
                f.write(block)
                h.update(block)
                got += len(block)
                if time.time() - last > 0.2:
                    progress("", got, size, t0)
                    last = time.time()
        progress("", got, size, t0)
        say()
    except OSError as exc:
        say()
        if os.path.exists(part):
            os.remove(part)
        raise Problem("could not download %s: %s. Check the internet connection and try again." % (label, exc))
    if h.hexdigest() != sha:
        os.remove(part)
        raise Problem("the download of %s is not the expected file (SHA-256 %s); it was deleted. "
                      "Try again later." % (label, h.hexdigest()))
    os.replace(part, path)
    return path


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def safe_member(name):
    parts = name.replace("\\", "/").split("/")
    return not name.startswith(("/", "\\")) and ":" not in name and ".." not in parts


def unpack(archive, dest, keep):
    """Unpacks the members keep(name) returns a relative path for (None:
    skipped) into dest. Only regular files and folders; links are skipped."""
    tmp = dest + ".part"
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)
    count = 0
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                rel = keep(m.filename)
                if rel is None or m.is_dir() or not safe_member(m.filename):
                    continue
                target = os.path.join(tmp, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                count += 1
    else:
        with tarfile.open(archive) as t:
            for m in t:
                rel = keep(m.name)
                if rel is None or not m.isfile() or not safe_member(m.name):
                    continue
                target = os.path.join(tmp, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with t.extractfile(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                os.chmod(target, 0o755 if m.mode & 0o111 else 0o644)
                count += 1
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.replace(tmp, dest)
    return count


# ---- FFmpeg --------------------------------------------------------------------

def exe(name):
    return name + ".exe" if os.name == "nt" else name


def ffmpeg_usable(ffmpeg, ffprobe):
    """FFmpeg 5.1+ with libx264, and its ffprobe."""
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-version"], capture_output=True, text=True, timeout=30).stdout
        enc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30).stdout
        subprocess.run([ffprobe, "-version"], capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"ffmpeg version n?(\d+)\.(\d+)", out)
    if not m or "libx264" not in enc:
        return None
    version = (int(m.group(1)), int(m.group(2)))
    return "%d.%d" % version if version >= FFMPEG_MIN else None


def ffmpeg_platform():
    machine = platform.machine().lower()
    if os.name == "nt":
        return "windows"
    if sys.platform.startswith("linux"):
        if machine in ("x86_64", "amd64"):
            return "linux-x86_64"
        if machine in ("aarch64", "arm64"):
            return "linux-aarch64"
    if sys.platform == "darwin":
        return "macos"
    return None


def find_ffmpeg(ask):
    """(ffmpeg, ffprobe): ours in .renpy-vita-tools, the system's, or a
    pinned download."""
    local = os.path.join(TOOLS, "ffmpeg")
    mine = (os.path.join(local, exe("ffmpeg")), os.path.join(local, exe("ffprobe")))
    if all(os.path.isfile(p) for p in mine):
        version = ffmpeg_usable(*mine)
        if version:
            ok("FFmpeg %s (downloaded earlier)" % version)
            return mine
    system = (shutil.which("ffmpeg"), shutil.which("ffprobe"))
    if all(system):
        version = ffmpeg_usable(*system)
        if version:
            ok("FFmpeg %s (already on this computer)" % version)
            return system
    where = ffmpeg_platform()
    if where == "macos":
        brew = shutil.which("brew")
        if not brew:
            raise Problem("FFmpeg is needed for the movies. On a Mac, install Homebrew (https://brew.sh), "
                          "then run this again: it will install FFmpeg for you.")
        if not ask("FFmpeg is needed for the movies. Install it now with Homebrew (brew install ffmpeg)?"):
            raise Problem("FFmpeg was not installed; the movies were skipped.")
        subprocess.run([brew, "install", "ffmpeg"], check=False)
        system = (shutil.which("ffmpeg"), shutil.which("ffprobe"))
        if all(system) and ffmpeg_usable(*system):
            ok("FFmpeg installed with Homebrew")
            return system
        raise Problem("Homebrew did not install a usable FFmpeg (5.1 or later, with libx264).")
    if where not in FFMPEG:
        raise Problem("no FFmpeg download for this computer (%s %s): install FFmpeg 5.1 or later with "
                      "libx264, then run this again." % (platform.system(), platform.machine()))
    archive = download(FFMPEG[where], os.path.join(TOOLS, "downloads"), "FFmpeg")
    wanted = {exe("ffmpeg"), exe("ffprobe")}

    def keep(name):
        base = name.replace("\\", "/").rsplit("/", 1)[-1]
        return base if base in wanted else None

    unpack(archive, local, keep)
    os.remove(archive)
    version = ffmpeg_usable(*mine)
    if not version:
        raise Problem("the downloaded FFmpeg does not run on this computer.")
    ok("FFmpeg %s downloaded" % version)
    return mine


# ---- Ren'Py 7.8.7 --------------------------------------------------------------

def sdk_python_dir():
    machine = platform.machine().lower()
    if os.name == "nt":
        return "py2-windows-x86_64"
    if sys.platform.startswith("linux") and machine in ("x86_64", "amd64"):
        return "py2-linux-x86_64"
    if sys.platform.startswith("linux") and re.match(r"i[3-6]86$", machine):
        return "py2-linux-i686"
    if sys.platform == "darwin":
        return "py2-mac-universal"
    return None


def renpy7_command():
    """The command that runs tools/renpy7_prepare.py: Ren'Py 7.8.7's own
    Python from the SDK (downloaded once). RENPY_VITA_R7_COMMAND (a JSON
    list) replaces it, for tests with the PC twin."""
    override = os.environ.get("RENPY_VITA_R7_COMMAND")
    if override:
        return json.loads(override), None
    plat = sdk_python_dir()
    if plat is None:
        raise Problem("Ren'Py 7 has no Python for this computer (%s %s); its games' movies are still "
                      "converted." % (platform.system(), platform.machine()))
    base = os.path.join(TOOLS, "renpy-" + RENPY7_RELEASE)
    py = os.path.join(base, "lib", plat, exe("python"))
    if not os.path.isfile(py):
        archive = download(RENPY7_SDK, os.path.join(TOOLS, "downloads"), "Ren'Py %s" % RENPY7_RELEASE)
        say("  Unpacking the parts of Ren'Py %s that load scripts ..." % RENPY7_RELEASE)
        top = "renpy-%s-sdk/" % RENPY7_RELEASE
        keep_dirs = ("renpy/", "lib/python2.7/", "lib/%s/" % plat)

        def keep(name):
            if not name.startswith(top):
                return None
            rel = name[len(top):]
            if rel == "renpy.py" or rel == "LICENSE.txt" or rel.startswith(keep_dirs):
                return rel
            return None

        unpack(archive, base, keep)
        os.remove(archive)
        ok("Ren'Py %s ready" % RENPY7_RELEASE)
    else:
        ok("Ren'Py %s (downloaded earlier)" % RENPY7_RELEASE)
    apply_engine_patches(base)
    # -O: the SDK's standard library is .pyo only, as Ren'Py runs it; -E:
    # no PYTHON* settings from this computer.
    return [py, "-E", "-O", os.path.join(HERE, "renpy7_prepare.py")], base


# Our engine's own changes to Ren'Py 7.8.7's Python, which renpy7.zip on
# the Vita carries (runtime/renpy/python_patches_7/README.md): the PC copy
# must load a game as the Vita does. Applied here in Python (Windows has no
# `patch`), always from the file as renpy.org ships it, kept next to it as
# <file>.renpyvita-orig, so a changed or added patch is picked up.
ENGINE_PATCHES = os.path.join(REPO, "runtime", "renpy", "python_patches_7")
ORIG_SUFFIX = ".renpyvita-orig"
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_patch(text):
    """{relative path: [(old_start, [(op, line)])]} from a unified diff whose
    paths start with a/ and b/ (patch -p1)."""
    files, path, hunk = {}, None, None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("--- "):
            hunk = None
            continue
        if line.startswith("+++ "):
            name = line[4:].split("\t")[0].strip()
            path = name.split("/", 1)[1] if "/" in name else name
            files.setdefault(path, [])
            continue
        m = HUNK.match(line)
        if m and path is not None:
            hunk = []
            files[path].append((int(m.group(1)), hunk))
            continue
        if hunk is not None and line[:1] in (" ", "-", "+"):
            hunk.append((line[0], line[1:]))
        elif hunk is not None and line == "":
            hunk.append((" ", ""))
        elif line.startswith("\\"):
            continue
        else:
            hunk = None
    return files


def apply_hunks(lines, hunks, where):
    """lines (no line ends) with every hunk applied; its old lines must be
    there exactly, at the stated line or else at one place only."""
    out = list(lines)
    shift = 0
    for start, hunk in hunks:
        old = [t for op, t in hunk if op != "+"]
        new = [t for op, t in hunk if op != "-"]
        at = start - 1 + shift
        if out[at:at + len(old)] != old:
            found = [i for i in range(len(out) - len(old) + 1) if out[i:i + len(old)] == old]
            if len(found) != 1:
                raise Problem("an engine patch does not fit %s (Ren'Py's file is not the expected one)" % where)
            at = found[0]
        out[at:at + len(old)] = new
        shift += len(new) - len(old)
    return out


def apply_engine_patches(base):
    """Patches renpy.org's Ren'Py under base as renpy7.zip is; returns how
    many files differ from renpy.org's."""
    changes = {}
    names = sorted(n for n in os.listdir(ENGINE_PATCHES) if n.endswith(".patch")) \
        if os.path.isdir(ENGINE_PATCHES) else []
    for name in names:
        with open(os.path.join(ENGINE_PATCHES, name), encoding="utf-8") as f:
            for rel, hunks in parse_patch(f.read()).items():
                changes.setdefault(rel, []).append((name, hunks))
    # Files patched by an earlier run but by no patch now go back as shipped.
    for root, _dirs, files in os.walk(base):
        for f in files:
            if f.endswith(ORIG_SUFFIX):
                rel = os.path.relpath(os.path.join(root, f[:-len(ORIG_SUFFIX)]), base).replace(os.sep, "/")
                if rel not in changes:
                    os.replace(os.path.join(root, f), os.path.join(root, f[:-len(ORIG_SUFFIX)]))
    for rel, patches in changes.items():
        parts = rel.split("/")
        if rel.startswith("/") or ".." in parts or not parts[0] == "renpy":
            raise Problem("an engine patch names an unexpected file: %s" % rel)
        target = os.path.join(base, *parts)
        orig = target + ORIG_SUFFIX
        if not os.path.isfile(orig):
            if not os.path.isfile(target):
                raise Problem("an engine patch names a file Ren'Py does not have: %s" % rel)
            shutil.copy2(target, orig)
        with open(orig, "rb") as f:
            data = f.read().decode("utf-8")
        eol = "\r\n" if "\r\n" in data else "\n"
        lines = data.split(eol)
        for name, hunks in patches:
            lines = apply_hunks(lines, hunks, "%s (%s)" % (rel, name))
        result = eol.join(lines).encode("utf-8")
        current = None
        if os.path.isfile(target):
            with open(target, "rb") as f:
                current = f.read()
        if current != result:
            with open(target + ".part", "wb") as f:
                f.write(result)
            os.replace(target + ".part", target)
            for compiled in (target[:-3] + ".pyo", target[:-3] + ".pyc"):
                if target.endswith(".py") and os.path.isfile(compiled):
                    os.remove(compiled)
    return len(changes)


def run_renpy7(command, sdk_base, game_base, out_dir, work_dir):
    args = list(command)
    if sdk_base is not None:
        args += ["--renpy", sdk_base]
    args += ["--game", game_base, "--out", out_dir, "--work", work_dir]
    t0 = time.time()
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=work_dir) as p:
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if line.strip():
                info(line.strip())
        code = p.wait()
    return code, time.time() - t0


# ---- games ---------------------------------------------------------------------

def is_game(folder):
    return os.path.isdir(os.path.join(folder, "game"))


def find_games(path):
    """A game's folder, the folder holding it (as unzipped downloads are),
    or a folder of games: the game base folders found."""
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        return []
    if is_game(path):
        return [path]
    subs = sorted(os.path.join(path, d) for d in os.listdir(path) if os.path.isdir(os.path.join(path, d)))
    games = [s for s in subs if is_game(s)]
    if games:
        return games
    if len(subs) == 1:
        return find_games(subs[0])
    return []


def read_head(path, n):
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def rpa_protocol(path):
    """The pickle protocol of an RPA-3.0/2.0 index (only two bytes are
    inflated; nothing is unpickled): 2 under Python 2, 3+ under Python 3."""
    head = read_head(path, 40)
    if not head.startswith((b"RPA-3.0 ", b"RPA-2.0 ")):
        return 0
    try:
        off = int(head[8:24], 16)
        with open(path, "rb") as f:
            f.seek(off)
            data = f.read(512)
        out = zlib.decompressobj().decompress(data, 2)
    except (ValueError, OSError, zlib.error):
        return 0
    return out[1] if len(out) == 2 and out[0] == 0x80 else 0


def renpy_version(base):
    """The Ren'Py version the game shipped with, as far as its files say."""
    vc = read_head(os.path.join(base, "renpy", "vc_version.py"), 4096).decode("latin-1")
    m = re.search(r"^version\s*=\s*u?['\"]([\d.]+)", vc, re.M)
    if m:
        return m.group(1)
    for name in ("vc_version.pyc", "vc_version.pyo"):
        m = re.search(rb"(\d+\.\d+\.\d+\.\d+)", read_head(os.path.join(base, "renpy", name), 4096))
        if m:
            return m.group(1).decode()
    init = read_head(os.path.join(base, "renpy", "__init__.py"), 1 << 16).decode("latin-1")
    tuples = re.findall(r"version_tuple\s*=\s*(?:VersionTuple)?\((\d+),\s*(\d+),\s*(\d+)", init)
    if tuples:
        return ".".join(tuples[0]) if len(tuples) == 1 else "/".join(".".join(t) for t in tuples)
    m = re.search(r"version\s*=\s*\"Ren'Py ([\d.]+)", init)
    return m.group(1) if m else None


def python_major(base):
    """2 or 3 (docs/VERSION_DETECTION.md, the order app/game_library.c uses),
    or None."""
    lib = os.path.join(base, "lib")
    if os.path.isdir(lib):
        names = os.listdir(lib)
        if any(n.startswith(("py3-", "python3")) for n in names):
            return 3
        if any(n.startswith(("py2-", "python2", "pythonlib2", "mac-")) or
               n in ("windows-i686", "windows-x86_64", "linux-i686", "linux-x86_64", "darwin-x86_64")
               for n in names):
            return 2
    rp = os.path.join(base, "renpy")
    if os.path.isdir(os.path.join(rp, "__pycache__")):
        return 3
    magic = read_head(os.path.join(rp, "__init__.pyc"), 2)
    if len(magic) == 2:
        number = magic[0] | (magic[1] << 8)
        if number == 62211:
            return 2
        if 3000 <= number <= 3999:
            return 3
    if os.path.isfile(os.path.join(rp, "__init__.pyo")):
        return 2
    game = os.path.join(base, "game")
    rpas = sorted((os.path.getsize(os.path.join(game, n)), n) for n in os.listdir(game) if n.endswith(".rpa"))
    if rpas:
        proto = rpa_protocol(os.path.join(game, rpas[0][1]))
        if proto >= 3:
            return 3
        if proto == 2:
            return 2
    cache = os.path.join(game, "cache")
    if os.path.isdir(cache):
        for n in os.listdir(cache):
            m = re.match(r"bytecode-([23])\d", n)
            if m:
                return int(m.group(1))
    version = renpy_version(base)
    if version and "/" not in version:
        return 3 if int(version.split(".")[0]) >= 8 else 2
    sv = read_head(os.path.join(game, "script_version.txt"), 64).decode("latin-1")
    m = re.match(r"\s*\(?\s*(\d+)", sv)
    if m:
        return 3 if int(m.group(1)) >= 8 else 2
    return None


class Game:
    def __init__(self, base, name):
        self.base = base
        self.name = name
        self.py = python_major(base)
        version = renpy_version(base)
        if version and "/" in version:
            pick = [v for v in version.split("/") if v.startswith("8." if self.py == 3 else "7.")]
            version = pick[0] if pick else None
        self.version = version
        self.movies = convert_movies.walk(os.path.join(base, "game"))

    @property
    def engine(self):
        if self.version and self.version.split(".")[0] in ("5", "6"):
            return "old"
        return {2: "renpy7", 3: "renpy8"}.get(self.py)

    def describe(self):
        label = {"renpy7": "Ren'Py 7", "renpy8": "Ren'Py 8", "old": "Ren'Py 6 (not supported yet)"}.get(
            self.engine, "Ren'Py (version unknown)")
        if self.version and self.engine != "old":
            label += " (%s)" % self.version
        return label


# ---- the run -------------------------------------------------------------------

def make_asker(assume_yes):
    def ask(question):
        if assume_yes:
            return True
        try:
            answer = input("  %s [Y/n] " % question).strip().lower()
        except EOFError:
            return True
        return answer in ("", "y", "yes", "o", "oui")
    return ask


def ask_for_folders():
    say("  Drag a game's folder into this window, then press Enter.")
    say("  " + paint("(Several games: drop them one after the other, or drop the folder holding them.)", "dim"))
    found = []
    while True:
        if found:
            say("")
            say("  " + paint("%d game%s ready." % (len(found), "" if len(found) == 1 else "s"), "green", "bold") +
                " Drop another game, or " + paint("press Enter to start", "bold") + ".")
            prompt = "  another game, or Enter to start > "
        else:
            prompt = "  game folder > "
        try:
            line = input(paint(prompt, "cyan")).strip()
        except EOFError:
            break
        if not line:
            if found:
                break
            warn("drop a game's folder into this window first (or close the window to stop)")
            continue
        for path in split_dropped(line):
            games = find_games(path)
            if not games:
                warn("no Ren'Py game in %s (a game's folder holds a 'game' folder)" % path)
            for g in games:
                if g in found:
                    info("%s is already in the list" % os.path.basename(g))
                else:
                    ok(os.path.basename(g))
                    found.append(g)
    return found


def split_dropped(line):
    """Paths as a terminal types them when folders are dropped: quoted, or
    with backslash-escaped spaces (macOS, Linux)."""
    if os.path.isdir(line.strip("\"'")):
        return [line.strip("\"'")]
    out, cur, quote, i = [], "", None, 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == quote:
                quote = None
            else:
                cur += c
        elif c in "\"'":
            quote = c
        elif c == "\\" and os.name != "nt" and i + 1 < len(line):
            i += 1
            cur += line[i]
        elif c == " ":
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    if cur:
        out.append(cur)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Prepare Ren'Py games for RenPy-Vita (movies, Ren'Py 7 first starts).")
    ap.add_argument("games", nargs="*", help="game folders (or folders holding games)")
    ap.add_argument("--out", default=OUT_DEFAULT, help="where to write <game folder>/ (default: %(default)s)")
    ap.add_argument("--name", help="with one game: its folder's name on the Vita, if different")
    ap.add_argument("--no-movies", action="store_true", help="do not convert movies")
    ap.add_argument("--no-scripts", action="store_true", help="do not prepare Ren'Py 7 first starts")
    ap.add_argument("--yes", action="store_true", help="do not ask anything")
    ap.add_argument("--no-pause", action="store_true", help="do not wait for Enter at the end")
    args = ap.parse_args(argv)
    Style.setup()
    banner()
    interactive = not args.yes and sys.stdin.isatty()
    try:
        code = run(args, interactive)
    except KeyboardInterrupt:
        say()
        fail("Stopped. Nothing in the games was changed; run it again to carry on.")
        code = 130
    if interactive and not args.no_pause:
        try:
            input(paint("\n  Press Enter to close this window.", "dim"))
        except EOFError:
            pass
    return code


def run(args, interactive):
    ask = make_asker(not interactive)
    folders = []
    for path in args.games:
        games = find_games(path)
        if not games:
            warn("no Ren'Py game in %s (a game's folder holds a 'game' folder)" % path)
        folders.extend(games)
    if not args.games and interactive:
        folders = ask_for_folders()
    seen = set()
    folders = [f for f in folders if not (f in seen or seen.add(f))]
    if not folders:
        fail("No game to prepare.")
        say("    Drag game folders onto prepare-games.bat (Windows) or run ./prepare-games.sh \"<game folder>\".")
        return 1
    if args.name and len(folders) > 1:
        fail("--name works with one game at a time.")
        return 1

    step("Looking at %d game%s" % (len(folders), "s" if len(folders) > 1 else ""))
    games = [Game(f, args.name or os.path.basename(f.rstrip("/\\"))) for f in folders]
    for g in games:
        jobs = []
        if g.movies and not args.no_movies:
            jobs.append("%d movie%s" % (len(g.movies), "s" if len(g.movies) > 1 else ""))
        if g.engine == "renpy7" and not args.no_scripts:
            jobs.append("first start")
        say("  " + paint(g.name, "bold") + paint("  " + G["dot"] + "  " + g.describe(), "dim"))
        info("to do: " + (", ".join(jobs) if jobs else "nothing (no movies%s)" %
                          ("; Ren'Py 8 games need no script preparation" if g.engine == "renpy8" else "")))

    need_movies = [g for g in games if g.movies and not args.no_movies]
    need_r7 = [g for g in games if g.engine == "renpy7" and not args.no_scripts]
    if not need_movies and not need_r7:
        say()
        ok("Nothing to do: these games need no preparation.")
        return 0

    step("Getting the tools ready")
    ffmpeg = r7 = None
    problems = []
    if need_movies:
        try:
            ffmpeg = find_ffmpeg(ask)
        except Problem as exc:
            fail(str(exc))
            problems.append("movies not converted: %s" % exc)
    if need_r7:
        try:
            r7 = renpy7_command()
        except Problem as exc:
            fail(str(exc))
            problems.append("Ren'Py 7 first starts not prepared: %s" % exc)

    os.makedirs(args.out, exist_ok=True)
    results = []
    for n, g in enumerate(games, 1):
        if not ((g in need_movies and ffmpeg) or (g in need_r7 and r7)):
            continue
        step("%s  (%d of %d)" % (g.name, n, len(games)))
        out_dir = os.path.join(args.out, g.name)
        done = []
        if g in need_movies and ffmpeg:
            say("  " + paint("Movies", "bold"))
            t0 = time.time()
            counts = convert_movies.convert_game(os.path.join(g.base, "game"), out_dir, ffmpeg[0], ffmpeg[1], info)
            msg = "%d converted, %d play as they are" % (counts["conv"], counts["hw"])
            if counts.get("reused"):
                msg += ", %d converted earlier" % counts["reused"]
            if counts["fail"]:
                warn(msg + ", %d failed (the Vita can still try them itself)" % counts["fail"])
            else:
                ok(msg + "  (%s)" % duration(time.time() - t0))
            done.append("movies")
        if g in need_r7 and r7:
            say("  " + paint("First start (Ren'Py 7)", "bold"))
            work = os.path.join(TOOLS, "work", re.sub(r"[^\w.-]+", "_", g.name))
            if os.path.isdir(work):
                shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work, exist_ok=True)
            code, took = run_renpy7(r7[0], r7[1], g.base, os.path.join(out_dir, "prepared"), work)
            if code == 0:
                ok("ready  (%s)" % duration(took))
                done.append("first start")
                shutil.rmtree(work, ignore_errors=True)
            else:
                fail("not prepared (see above); the Vita will do it itself at the first start.")
                info("details: %s" % os.path.join(work, "prepare-log.txt"))
                problems.append("%s: first start not prepared" % g.name)
        if done:
            results.append((g, out_dir))

    finish(results, problems, args.out)
    return 0 if not problems else 1


def duration(seconds):
    seconds = int(round(seconds))
    return "%d s" % seconds if seconds < 90 else "%d min %02d s" % (seconds // 60, seconds % 60)


def finish(results, problems, out):
    step("Done")
    for p in problems:
        warn(p)
    if not results:
        return
    say()
    say("  " + paint("Now copy it to your Vita:", "bold", "green"))
    say("   1. Open this folder on your PC:")
    say("        " + paint(os.path.abspath(out), "cyan"))
    say("   2. Copy what is inside it into  " + paint("ux0:data/RenPy-Vita/cache/", "cyan") + "  on your Vita")
    say("      (with VitaShell over USB or FTP, or with the memory card in a card reader).")
    say("      You should end up with:")
    for g, _ in results[:6]:
        say("        ux0:data/RenPy-Vita/cache/" + paint(g.name, "bold") + "/")
    if len(results) > 6:
        say("        ... and %d more" % (len(results) - 6))
    say("      Each name must be the game's folder name in ux0:data/RenPy-Vita/games/.")
    say("   3. Start the game from RenPy-Vita as usual. It uses the prepared files by itself.")
    say()
    info("The games' own files were not changed. Delete a game's folder in the cache to undo.")


if __name__ == "__main__":
    sys.exit(main())
