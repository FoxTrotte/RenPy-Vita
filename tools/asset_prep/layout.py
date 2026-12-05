"""Detect the canonical Windows Ren'Py build layout.

The runtime targets Windows Ren'Py builds as its primary game corpus. This
module classifies a user-selected folder without rejecting other layouts: it
reports what it found so the CLI can warn about incomplete or unexpected game
packages.

It never executes, imports or modifies anything in the game folder.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class BuildLayout:
    root: str
    has_game_dir: bool
    has_renpy_dir: bool
    has_lib_dir: bool
    launcher_files: tuple[str, ...]
    rpa_files: int
    rpyc_files: int
    rpy_files: int
    looks_like_windows_build: bool
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "has_game_dir": self.has_game_dir,
            "has_renpy_dir": self.has_renpy_dir,
            "has_lib_dir": self.has_lib_dir,
            "launcher_files": list(self.launcher_files),
            "rpa_files": self.rpa_files,
            "rpyc_files": self.rpyc_files,
            "rpy_files": self.rpy_files,
            "looks_like_windows_build": self.looks_like_windows_build,
            "warnings": list(self.warnings),
        }


def _count_script_assets(game_dir: Path) -> tuple[int, int, int]:
    """Count .rpa/.rpyc/.rpy files without following symlinks."""
    rpa = rpyc = rpy = 0
    if not game_dir.is_dir():
        return rpa, rpyc, rpy

    for dirpath, dirnames, filenames in os.walk(game_dir, followlinks=False):
        # Never descend into symlinked directories.
        dirnames[:] = [
            name for name in dirnames if not (Path(dirpath) / name).is_symlink()
        ]
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            suffix = path.suffix.lower()
            if suffix == ".rpa":
                rpa += 1
            elif suffix == ".rpyc":
                rpyc += 1
            elif suffix == ".rpy":
                rpy += 1
    return rpa, rpyc, rpy


def detect_build_layout(root: Path) -> BuildLayout:
    root = root.resolve()
    game_dir = root / "game"
    renpy_dir = root / "renpy"
    lib_dir = root / "lib"

    launchers = tuple(
        sorted(path.name for path in root.glob("*.exe") if path.is_file())
    )
    rpa, rpyc, rpy = _count_script_assets(game_dir)

    warnings: list[str] = []
    if not game_dir.is_dir():
        warnings.append("missing game/ directory")
    if not renpy_dir.is_dir():
        warnings.append("missing renpy/ directory; engine version may be unavailable")
    if not lib_dir.is_dir():
        warnings.append("missing lib/ directory")
    if not launchers:
        warnings.append("no .exe launcher found")

    looks_like_windows_build = game_dir.is_dir() and (
        renpy_dir.is_dir() or bool(launchers)
    )

    return BuildLayout(
        root=str(root),
        has_game_dir=game_dir.is_dir(),
        has_renpy_dir=renpy_dir.is_dir(),
        has_lib_dir=lib_dir.is_dir(),
        launcher_files=launchers,
        rpa_files=rpa,
        rpyc_files=rpyc,
        rpy_files=rpy,
        looks_like_windows_build=looks_like_windows_build,
        warnings=tuple(warnings),
    )
