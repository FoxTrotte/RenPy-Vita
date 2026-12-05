#!/usr/bin/env python3
"""Create a deterministic pure-Python stdlib zip for the Vita probes.

The Vita probes ship the CPython standard library as a zip next to eboot.bin
(``app0:/python312.zip``). Only pure-Python modules belong in it: every C
extension the interpreter needs is linked statically into the probe binary.

This script deliberately does not use the host's ``zip`` command so the output
is byte-for-byte reproducible across machines.

Usage:
    python3 make_stdlib_zip.py <host-lib/python3.12> <out.zip>
    python3 make_stdlib_zip.py --bytecode-python <python3.12> <lib> <out.zip>

With ``--bytecode-python`` every ``.py`` also gets an unchecked hash-based
3.12 ``.pyc`` next to it (same mechanism and emitter as renpy.zip, D-030),
so the Vita stops recompiling the standard library on every launch. The
interpreter must be CPython 3.12 - the Vita's exact minor version.
"""

import argparse
import os
import sys
import zipfile

EXCLUDE_DIRS = {
    "test",
    "tkinter",
    "idlelib",
    "lib2to3",
    "ensurepip",
    "venv",
    "site-packages",
    "__pycache__",
    "turtledemo",
    "lib-dynload",
}

EXCLUDE_TOP_PREFIXES = ("config-3.12-",)

EXCLUDE_SUFFIXES = (".pyc", ".so", ".a", ".o")

# Fixed timestamp so repeated runs produce identical archives.
FIXED_DATE_TIME = (2026, 1, 1, 0, 0, 0)


def collect(src):
    entries = []
    for root, dirs, files in os.walk(src):
        rel_root = os.path.relpath(root, src)
        if rel_root == ".":
            rel_root = ""

        kept = []
        for d in sorted(dirs):
            rel = os.path.join(rel_root, d) if rel_root else d
            if d in EXCLUDE_DIRS or rel.startswith(EXCLUDE_TOP_PREFIXES):
                continue
            kept.append(d)
        dirs[:] = kept

        for f in sorted(files):
            if f.endswith(EXCLUDE_SUFFIXES):
                continue
            full = os.path.join(root, f)
            arc = os.path.join(rel_root, f) if rel_root else f
            entries.append((full, arc))

    entries.sort(key=lambda e: e[1])
    return entries


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", help="host lib/python3.12 directory")
    parser.add_argument("out", help="output zip path")
    parser.add_argument("--bytecode-python", default=None,
                        help="host CPython 3.12 used to emit .pyc entries")
    args = parser.parse_args(argv)

    if not os.path.isdir(args.src):
        parser.error(f"not a directory: {args.src}")

    entries = collect(args.src)

    payloads = []
    for full, arc in entries:
        with open(full, "rb") as fh:
            payloads.append((arc, fh.read()))

    if args.bytecode_python:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
        from tools.pack_renpy_zip import emit_bytecode

        sources = [(arc, data) for arc, data in payloads if arc.endswith(".py")]
        compiled = emit_bytecode(sources, args.bytecode_python,
                                 archive_prefix="app0:/python312.zip/")
        payloads.extend(compiled.items())
        payloads.sort(key=lambda e: e[0])

    with zipfile.ZipFile(args.out, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=9) as z:
        for arc, data in payloads:
            info = zipfile.ZipInfo(arc, date_time=FIXED_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)

    size = os.path.getsize(args.out)
    print(f"wrote {args.out}: {size} bytes ({size / 1024 / 1024:.2f} MiB), "
          f"{len(payloads)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
