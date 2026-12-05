"""Pack python27.zip for the Ren'Py 7 runtime (D-068, docs/RENPY7_PLAN.md R7-1).

Runs under the pinned host CPython 2.7.18 (r7/host-python2): the Vita runs
2.7.18 and bytecode is that interpreter's format.

    python2.7 tools/pack_python27_zip.py [--archive NAME] [--all] OUT.zip ROOT [ROOT ...]

The first ROOT is usually the stdlib (Lib/ of the patched tree). Each ROOT is
a directory whose top-level modules and packages are added as they are (the
src/ folder of an sdist, for example); a later ROOT overrides an earlier one.

--archive NAME  the archive's name on the Vita, for co_filename
                (default app0:/python27.zip); renpy7.zip uses
                app0:/renpy7.zip (R7-3).
--all           keep every .py (no stdlib skip lists; Ren'Py's renpy/test
                is part of the engine). A file that is not Python 2 is
                then an error, not skipped.

Only compiled .pyc entries are written, no .py: Python 2's zipimport compares
a .pyc's timestamp with the .py entry's DOS time, converted with the device's
local time zone, and recompiles from source on any mismatch, at every import.
Ren'Py's own Python 2 builds ship bytecode only for the same reason. Every
code object's co_filename is "app0:/python27.zip/<name>", so tracebacks name
the archive entry. Entries are sorted with a fixed date, so the archive is a
function of its inputs.
"""

from __future__ import print_function

import imp
import marshal
import os
import struct
import sys
import zipfile

if sys.version_info[:3] != (2, 7, 18):
    sys.stderr.write("pack_python27_zip: needs CPython 2.7.18 (the Vita's); this is %s\n" % sys.version.split()[0])
    raise SystemExit(2)

# Not shipped: tests and tools, Tk, IDLE, and modules whose C parts the Vita
# build does not have (ctypes, sqlite3, bsddb, curses, multiprocessing,
# hotshot, the expat-based xml parsers' C side is absent too but the pure
# packages are small and harmless).
SKIP_DIRS = {
    "test", "tests", "idlelib", "lib-tk", "lib2to3", "ensurepip", "bsddb", "sqlite3", "curses", "ctypes",
    "multiprocessing", "hotshot", "pydoc_data", "lib-dynload", "site-packages", "config", "msilib",
    "plat-linux2", "plat-darwin", "plat-mac", "plat-generic", "unittest", "distutils", "wsgiref",
    "libfuturize", "libpasteurize", "tkinter", "winreg", "__pycache__",
}
SKIP_FILES = {"_sysconfigdata.py", "antigravity.py", "this.py", "pydoc.py", "turtle.py", "tabnanny.py"}
DATE = (1980, 1, 1, 0, 0, 0)
MTIME = 315532800  # 1980-01-01 UTC; never compared: no .py is shipped


def sources(root):
    """(archive name, path) for every .py under root, skipping SKIP_*."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel = os.path.relpath(dirpath, root)
        for f in sorted(filenames):
            if not f.endswith(".py") or f in SKIP_FILES:
                continue
            name = f if rel == "." else os.path.join(rel, f).replace(os.sep, "/")
            out.append((name, os.path.join(dirpath, f)))
    return out


def pyc(name, path, archive="app0:/python27.zip"):
    with open(path, "rb") as f:
        source = f.read()
    code = compile(source.replace(b"\r\n", b"\n"), archive + "/" + name, "exec", 0, True)
    return imp.get_magic() + struct.pack("<I", MTIME) + marshal.dumps(code)


def main(argv):
    args = list(argv[1:])
    archive = "app0:/python27.zip"
    keep_all = False
    while args and args[0].startswith("--"):
        opt = args.pop(0)
        if opt == "--archive":
            archive = args.pop(0)
        elif opt == "--all":
            keep_all = True
        else:
            sys.stderr.write("pack_python27_zip: unknown option %s\n" % opt)
            return 2
    if keep_all:
        SKIP_DIRS.clear()
        SKIP_DIRS.add("__pycache__")
        SKIP_FILES.clear()
    out, roots = args[0], args[1:]
    entries = {}
    for root in roots:
        for name, path in sources(root):
            entries[name] = path  # a later root overrides the stdlib
    failed = []
    with zipfile.ZipFile(out + ".part", "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(entries):
            try:
                data = pyc(name, entries[name], archive)
            except SyntaxError as exc:  # Python 3-only files in a package
                if keep_all:
                    raise
                failed.append("%s (%s)" % (name, exc))
                continue
            info = zipfile.ZipInfo(name[:-3] + ".pyc", DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    os.rename(out + ".part", out)
    print("wrote %s: %d modules, %d bytes" % (out, len(entries) - len(failed), os.path.getsize(out)))
    for f in failed:
        print("skipped, not Python 2: %s" % f)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
