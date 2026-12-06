# -*- coding: utf-8 -*-
"""Prepare a Ren'Py 7 game on a PC so its first start on the Vita is quick
(D-073, TEST_REPORT 7dw). Runs under Ren'Py 7.8.7's own Python 2.7 (the
interpreter in renpy.org's 7.8.7 SDK, or the PC twin's):

    <sdk>/lib/py2-<platform>/python -E -B tools/renpy7_prepare.py \\
        --renpy <sdk> --game "<game folder>" --out <dir>/prepared --work <scratch dir>

prepare-games.bat / prepare-games.sh run it; it is not meant to be typed.

It does what the Vita does at the game's first start, with RenPy-Vita's own
launcher (runtime/python/vita_launcher.py: the same hooks as on the Vita):
Ren'Py's `quit` command loads every script (recompiling the .rpyc that do
not match their source, as on the Vita; `compile` would recompile all of
them, and 7.8.7's parser refuses lines older releases accepted: Echo's
extras.rpy), runs the init code, prepares the screens, and writes Ren'Py's caches
and RenPy-Vita's (start index, init cache, screen expression cache). Then
<out>/manifest.json and <out>/files/<sha256> hold what the Vita should copy
into the game (vita_launcher.install_prepared_files).

The game's folder is only read: the scripts are copied to a scratch copy of
game/ (the files Ren'Py writes next to them), Ren'Py is pointed at that copy
first and at the real game/ second (RENPY_SEARCHPATH: archives, images, the
rest), and everything it writes lands in the scratch copy or in --work. The
real folder's sizes and times are compared before and after; a difference is
an error.
"""

import hashlib
import json
import os
import shutil
import sys
import time
import types

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORMAT = 1  # vita_launcher.PREPARED_FORMAT
SCRIPT_EXTS = (".rpy", ".rpyc", ".rpym", ".rpymc")
SCRIPT_SUFFIXES = ("_ren.py",)


def say(msg):
    # Straight to fd 1: once renpy is imported, sys.stdout is Ren'Py's log
    # redirector (renpy.log.StdoutRedirector).
    if not isinstance(msg, bytes):
        msg = msg.encode("utf-8", "replace")
    os.write(1, msg + b"\n")


def is_script(name):
    return name.endswith(SCRIPT_EXTS) or name.endswith(SCRIPT_SUFFIXES)


def walk_files(root):
    """(relative '/' path, absolute path) of every file under root."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            out.append((rel, full))
    return out


def snapshot(root):
    rv = {}
    for rel, full in walk_files(root):
        st = os.stat(full)
        rv[rel] = (st.st_size, int(st.st_mtime))
    return rv


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(1 << 20)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def find_gamedir(base):
    for name in ("game",):
        if os.path.isdir(os.path.join(base, name)):
            return name
    raise SystemExit("%s has no game folder" % base)


def make_stage(game_base, gamedir_name, stage_base):
    """A scratch copy of game/ with the script files only (see the module
    docstring); returns how many were copied."""
    src = os.path.join(game_base, gamedir_name)
    dst = os.path.join(stage_base, gamedir_name)
    if os.path.isdir(stage_base):
        shutil.rmtree(stage_base)
    os.makedirs(dst)
    n = 0
    for rel, full in walk_files(src):
        top = rel.split("/", 1)[0]
        if top in ("cache", "saves") or not is_script(rel):
            continue
        target = os.path.join(dst, *rel.split("/"))
        if not os.path.isdir(os.path.dirname(target)):
            os.makedirs(os.path.dirname(target))
        # Contents and times, not permissions: a read-only game (or one on
        # a read-only disc) would make Ren'Py's .rpyc writes fail here.
        shutil.copyfile(full, target)
        st = os.stat(full)
        os.utime(target, (st.st_atime, st.st_mtime))
        n += 1
    return n


def install_host_module(log_lines):
    """renpy7.bin's _renpyvita, as the PC twin has it (run_host_twin7.py):
    the launcher's live lines, no heartbeat, the file walk's entry types."""
    fake = types.ModuleType("_renpyvita")

    def log(msg):
        if isinstance(msg, bytes):
            msg = msg.decode("utf-8", "replace")
        log_lines.append(msg)

    fake.log = log
    fake.heartbeat = lambda: None

    def listdir_types(path):
        if not isinstance(path, bytes):
            path = path.encode(sys.getfilesystemencoding() or "utf-8")
        return [(n, os.path.isdir(os.path.join(path, n))) for n in os.listdir(path)]

    fake.listdir_types = listdir_types
    sys.modules["_renpyvita"] = fake


def load_launcher(path):
    ns = {"__name__": "vita_launcher"}
    with open(path, "rb") as f:
        exec(compile(f.read(), path, "exec"), ns)
    return ns


def collect(launcher, game_base, gamedir_name, stage_base, out_dir):
    """The files the Vita should copy, into out_dir (files/<sha256>) and its
    manifest."""
    real = os.path.join(game_base, gamedir_name)
    stage = os.path.join(stage_base, gamedir_name)
    entries = []
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(os.path.join(out_dir, "files"))

    def add(rel, path, replaces):
        digest = sha256_file(path)
        target = os.path.join(out_dir, "files", digest)
        if not os.path.exists(target):
            shutil.copyfile(path, target)
        entries.append({"path": rel, "size": os.path.getsize(path), "sha256": digest, "replaces": replaces})

    # Ren'Py's and RenPy-Vita's caches, as written by this run.
    for name in launcher["PREPARED_CACHE_FILES"]:
        path = os.path.join(stage, "cache", name)
        if not os.path.isfile(path):
            continue
        if name == launcher["PAGING_INDEX_FILE"]:
            # Entries of loose script files are keyed by their folder on
            # this PC and checked by file times, which a copy to the Vita
            # does not keep: they could never match there (the Vita reads
            # those files at the first start, as before). Archived scripts
            # are keyed by their place in the archive.
            with open(path, "rb") as f:
                data = json.loads(f.read().decode("utf-8"))
            files = data.get("files", {})
            kept = dict((k, v) for k, v in files.items() if k.startswith("|"))
            data["files"] = kept
            path = os.path.join(stage_base, "paging-portable.json")
            with open(path, "wb") as f:
                f.write(json.dumps(data, ensure_ascii=True, sort_keys=True).encode("ascii"))
        add("cache/" + name, path, None)

    # Scripts Ren'Py compiled again (out of date, or no .rpyc shipped).
    for rel, full in walk_files(stage):
        if rel.split("/", 1)[0] in ("cache", "saves") or not rel.endswith((".rpyc", ".rpymc")):
            continue
        orig = os.path.join(real, *rel.split("/"))
        replaces = None
        if os.path.isfile(orig):
            if sha256_file(orig) == sha256_file(full):
                continue
            replaces = {"size": os.path.getsize(orig), "sha256": sha256_file(orig)}
        add(rel, full, replaces)

    import renpy
    manifest = {
        "format": FORMAT,
        "kind": "RenPy-Vita prepared files",
        "engine": launcher["engine_release"](getattr(renpy, "version_only", "")),
        "python": sys.version_info[0],
        "gamedir": gamedir_name,
        "made": time.strftime("%Y-%m-%d %H:%M:%S"),
        "files": entries,
    }
    with open(os.path.join(out_dir, "manifest.json"), "wb") as f:
        f.write(json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8"))
    return entries


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--renpy", required=True, help="the Ren'Py 7.8.7 base (renpy.py, renpy/)")
    ap.add_argument("--game", required=True, help="the game's base folder (holding game/)")
    ap.add_argument("--out", required=True, help="where to write manifest.json and files/")
    ap.add_argument("--work", required=True, help="a scratch folder")
    ap.add_argument("--launcher", default=os.path.join(REPO, "runtime", "python", "vita_launcher.py"))
    args = ap.parse_args(argv)

    renpy_base = os.path.abspath(args.renpy)
    game_base = os.path.abspath(args.game)
    work = os.path.abspath(args.work)
    gamedir_name = find_gamedir(game_base)
    real_gamedir = os.path.join(game_base, gamedir_name)
    stage_base = os.path.join(work, "stage", os.path.basename(game_base.rstrip("/\\")) or "game")
    data_dir = os.path.join(work, "data")
    for d in (work, data_dir):
        if not os.path.isdir(d):
            os.makedirs(d)

    # Python 2's logging complains once when a library logs with no handler.
    import logging
    logging.getLogger().addHandler(logging.NullHandler())

    # The tools folder (this file's) is first on sys.path when run as a
    # script; nothing there is meant for Ren'Py's imports.
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]

    before = snapshot(real_gamedir)
    make_stage(game_base, gamedir_name, stage_base)

    # The game's own files after the scratch copy (scripts there win: Ren'Py
    # keeps the first file of a name it finds along its search path).
    os.environ["RENPY_SEARCHPATH"] = real_gamedir
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    # Script paging on, so its start index and init cache are written, with
    # a budget that keeps everything in memory on the PC (it does not change
    # what is written); and the screen pass before `quit` ends.
    os.environ["RENPY_VITA_SCRIPT_LIMIT_MB"] = "1000000"
    os.environ["RENPY_VITA_PAGING"] = "1"
    os.environ["RENPY_VITA_PREPARE"] = "1"
    os.environ["RENPY_VITA_OVERLAY"] = "0"
    os.environ.pop("RENPY_VITA_MOVIE_CACHE", None)
    os.environ.pop("RENPY_VITA_BIG_HEAP", None)

    # renpy.org's SDK: the engine's Python is in <sdk>/renpy. (The PC twin
    # imports it from renpy7.zip, already on its path; its base only has
    # renpy.py and renpy/common.)
    if os.path.isfile(os.path.join(renpy_base, "renpy", "__init__.py")) and renpy_base not in sys.path:
        sys.path.insert(0, renpy_base)
    log_lines = []
    install_host_module(log_lines)
    launcher = load_launcher(args.launcher)

    t0 = time.time()
    result = launcher["boot_game"](renpy_base, stage_base, data_dir, command="quit")
    took = time.time() - t0

    with open(os.path.join(work, "prepare-log.txt"), "wb") as f:
        text = "\n".join(["live: " + l for l in log_lines] + list(result["lines"]))
        f.write(text.encode("utf-8", "replace"))

    after = snapshot(real_gamedir)
    if after != before:
        changed = sorted(set(k for k in set(before) | set(after) if before.get(k) != after.get(k)))
        say("ERROR: the game's folder changed while it was prepared: %s" % ", ".join(changed[:10]))
        say("(Was the game running, or being copied, at the same time?)")
        return 3

    if result.get("exit_status") != 0:
        say("ERROR: Ren'Py stopped with an error (exit status %r) after %.0f s:" % (result.get("exit_status"), took))
        for line in result["lines"][-30:]:
            say("  " + line)
        return 2

    entries = collect(launcher, game_base, gamedir_name, stage_base, os.path.abspath(args.out))
    for line in summary(log_lines, entries):
        say(line)
    return 0


def summary(log_lines, entries):
    """A few plain lines for the person running it (the details are in
    prepare-log.txt)."""
    import re
    text = "\n".join(log_lines)
    out = []
    m = re.search(r"paging: (\d+) script files.*init cache: (\d+) files saved", text)
    scripts = sum(1 for e in entries if not e["path"].startswith("cache/"))
    if m:
        out.append("%s script files loaded, %d of them compiled again for Ren'Py 7.8.7"
                   % (m.group(1), scripts))
        out.append("start cache: %s files' start-up work saved" % m.group(2))
    elif scripts:
        out.append("%d script files compiled again for Ren'Py 7.8.7" % scripts)
    m = re.search(r"screens: expression cache: \d+ parses from the cache, (\d+) parsed", text)
    if m:
        out.append("screens: %s expressions analysed" % m.group(1))
    size = sum(e["size"] for e in entries)
    out.append("%d files to copy (%.1f MB)" % (len(entries), size / 1048576.0))
    return out


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
