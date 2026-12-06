#!/usr/bin/env python3
"""Build the game preparation kit attached to a RenPy-Vita release.

The kit is a small zip holding prepare-games.bat, prepare-games.sh and the
files they run, in the repository's own layout (the scripts find each other
by relative path), so preparing games on a PC does not need a copy of the
whole repository:

    RenPy-Vita-<version>-prepare-games/
        README.txt            what it does and how to use it
        LICENSE.txt           GPL-3.0-or-later (the source is the kit itself)
        prepare-games.bat
        prepare-games.sh
        tools/prepare_games.py, convert_movies.py, renpy7_prepare.py
        runtime/renpy/python_patches_7/
        runtime/python/vita_launcher.py

Files are taken from git at the given tag (not the working tree), with the
line endings a checkout gives them (.gitattributes: .bat CRLF, .sh LF) and
the executable bit kept.

Usage:
    python3 tools/make_prepare_kit.py --tag v0.1.0 --out DIR
"""

import argparse
import os
import subprocess
import sys
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Everything prepare-games.* reaches: the scripts run tools/prepare_games.py,
# which imports tools/convert_movies.py, applies runtime/renpy/
# python_patches_7 to its Ren'Py 7.8.7 copy, and runs tools/renpy7_prepare.py
# with runtime/python/vita_launcher.py.
KIT_PATHS = [
    "prepare-games.bat",
    "prepare-games.sh",
    "tools/prepare_games.py",
    "tools/convert_movies.py",
    "tools/renpy7_prepare.py",
    "runtime/renpy/python_patches_7",
    "runtime/python/vita_launcher.py",
]

README = """\
RenPy-Vita {version} - game preparation on a PC
=============================================

Optional. RenPy-Vita does all of this on the Vita by itself, but a PC is
much faster for two things:

- Movies the Vita cannot play in hardware (WebM, Ogg, MPEG, H.264 above
  1280x720 or 10-bit) are converted once to H.264 at up to 960x544.
- The first start of Ren'Py 7 games: scripts compiled for Ren'Py 7.8.7 and
  the start-up caches written (Summertime Saga 0.20: about 20 seconds on a
  PC, about 5 minutes on the Vita).

How to use it
-------------

1. Unzip this folder anywhere.
2. Windows: drag your game folders onto prepare-games.bat, or double-click
   it and drag them into its window.
   Linux and macOS: run ./prepare-games.sh "path/to/MyGame-1.0-pc", or run
   it with no arguments and drag the folders into the terminal. (If your
   unzip tool dropped the permission to run it: sh prepare-games.sh)
   In the window, press Enter after each folder you drop, and once more on
   an empty line to start. You can also drop the folder holding all your
   games.
3. Copy what it writes into RenPy-Vita-cache/ (next to the scripts) into
   ux0:data/RenPy-Vita/cache/ on the Vita. Each game gets a folder named
   after the game's folder.
4. Start the game from RenPy-Vita: it finds the prepared files by itself.

The games' own files are only read. The first run downloads what it needs
into .renpy-vita-tools/, once, each download checked against a fixed
SHA-256: Python 3.12 if the computer has no Python 3.8 or later, FFmpeg for
movies if there is no FFmpeg 5.1+ with libx264 (on macOS it is installed
with Homebrew), and renpy.org's Ren'Py 7.8.7 SDK for Ren'Py 7 games.

Tested on Windows and Linux; not yet on macOS.

More: https://github.com/FoxTrotte/RenPy-Vita#preparing-games-on-a-pc

This kit is part of RenPy-Vita {version} ({tag}, commit {commit}), free
software under the GNU General Public License, version 3 or later
(LICENSE.txt).
"""


def git(*args):
    return subprocess.run(["git", "-C", REPO] + list(args), check=True,
                          capture_output=True).stdout


def kit_files(tag):
    """(path, mode, blob id) for every file of KIT_PATHS at tag."""
    out = git("ls-tree", "-r", "-z", tag, "--", *KIT_PATHS).decode()
    files = []
    for entry in filter(None, out.split("\0")):
        meta, path = entry.split("\t", 1)
        mode, kind, blob = meta.split()
        if kind != "blob":
            raise SystemExit("unexpected %s at %s" % (kind, path))
        files.append((path, mode, blob))
    found = {p for p, _, _ in files}
    for want in KIT_PATHS:
        if not any(p == want or p.startswith(want + "/") for p in found):
            raise SystemExit("%s is missing at %s" % (want, tag))
    return sorted(files)


def add(z, name, data, executable=False):
    info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3  # Unix, so the mode below is honoured
    info.external_attr = (0o100755 if executable else 0o100644) << 16
    z.writestr(info, data)


def build(tag, out_dir):
    commit = git("rev-parse", tag + "^{commit}").decode().strip()
    version = tag[1:] if tag.startswith("v") else tag
    top = "RenPy-Vita-%s-prepare-games" % version
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, top + ".zip")
    with zipfile.ZipFile(path + ".part", "w") as z:
        add(z, top + "/README.txt",
            README.format(version=version, tag=tag, commit=commit)
            .replace("\n", "\r\n").encode())
        add(z, top + "/LICENSE.txt", git("show", "%s:LICENSE" % tag))
        for name, mode, _blob in kit_files(tag):
            # --filters: as a checkout writes it (.gitattributes eol rules),
            # so the .bat has the CRLF line ends cmd.exe needs for labels.
            add(z, "%s/%s" % (top, name),
                git("cat-file", "--filters", "%s:%s" % (tag, name)),
                executable=(mode == "100755"))
    os.replace(path + ".part", path)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tag", required=True, help="release tag, e.g. v0.1.0")
    ap.add_argument("--out", required=True, help="output directory")
    a = ap.parse_args(argv)
    path = build(a.tag, a.out)
    print("wrote %s (%d bytes)" % (path, os.path.getsize(path)))


if __name__ == "__main__":
    sys.exit(main())
