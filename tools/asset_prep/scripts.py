"""Bounded inventory of compiled Ren'Py scripts in a game folder.

This is a host-side summary used for compatibility checks: how many scripts
exist, which Ren'Py script version compiled them, and whether any container is
malformed. It never unpickles or executes a script.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.rpyc import RpycError, inspect_rpyc

SCRIPT_EXTENSIONS = {".rpyc", ".rpymc"}
DEFAULT_MAX_SCRIPTS = 512
DEFAULT_MAX_SCRIPT_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class ScriptEntry:
    path: str
    size: int
    slot: int
    version: int | None
    key: str | None
    is_script_tuple: bool
    classes: tuple[str, ...]

    @property
    def globals_count(self) -> int:
        return len(self.classes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "slot": self.slot,
            "version": self.version,
            "key": self.key,
            "is_script_tuple": self.is_script_tuple,
            "globals_count": self.globals_count,
            "classes": list(self.classes),
        }


@dataclass(frozen=True)
class ScriptReport:
    entries: tuple[ScriptEntry, ...]
    failures: tuple[str, ...]
    scanned: int
    truncated: bool

    @property
    def versions(self) -> dict[int, int]:
        counts: dict[int, int] = {}
        for entry in self.entries:
            if entry.version is None:
                continue
            counts[entry.version] = counts.get(entry.version, 0) + 1
        return counts

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(sorted({entry.key for entry in self.entries if entry.key is not None}))

    @property
    def slot_layouts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.entries:
            label = str(entry.slot)
            counts[label] = counts.get(label, 0) + 1
        return counts

    @property
    def classes(self) -> dict[str, int]:
        """How many scripts reference each class (``renpy.ast.Say`` etc.)."""

        counts: dict[str, int] = {}
        for entry in self.entries:
            for name in entry.classes:
                counts[name] = counts.get(name, 0) + 1
        return counts

    @property
    def renpy_classes(self) -> dict[str, int]:
        return {
            name: count
            for name, count in self.classes.items()
            if name.startswith("renpy.")
        }

    @property
    def version_mismatch(self) -> bool:
        return len(self.versions) > 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": len(self.entries),
            "scanned": self.scanned,
            "truncated": self.truncated,
            "versions": {str(k): v for k, v in sorted(self.versions.items())},
            "version_mismatch": self.version_mismatch,
            "keys": list(self.keys),
            "slot_layouts": dict(sorted(self.slot_layouts.items())),
            "classes": dict(sorted(self.classes.items())),
            "failures": list(self.failures),
        }


def _iter_scripts(root: Path):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            name for name in dirnames if not (Path(dirpath) / name).is_symlink()
        )
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            if path.suffix.lower() not in SCRIPT_EXTENSIONS:
                continue
            yield path


def scan_scripts(
    root: Path,
    *,
    limit: int = DEFAULT_MAX_SCRIPTS,
    max_bytes: int = DEFAULT_MAX_SCRIPT_BYTES,
) -> ScriptReport:
    """Inspect up to ``limit`` compiled scripts under ``root``."""

    root = root.resolve()
    entries: list[ScriptEntry] = []
    failures: list[str] = []
    scanned = 0
    truncated = False

    for path in _iter_scripts(root):
        if scanned >= limit:
            truncated = True
            break
        scanned += 1

        relative = path.relative_to(root).as_posix()
        try:
            size = path.stat().st_size
            if size > max_bytes:
                failures.append(
                    f"{relative}: {size} bytes exceeds the {max_bytes}-byte limit"
                )
                continue
            info = inspect_rpyc(path.read_bytes(), max_bytes=max_bytes)
        except (OSError, RpycError) as exc:
            failures.append(f"{relative}: {exc}")
            continue

        entries.append(
            ScriptEntry(
                path=relative,
                size=size,
                slot=info.slot,
                version=info.pickle.version,
                key=info.pickle.key,
                is_script_tuple=info.pickle.is_script_tuple,
                classes=info.pickle.globals,
            )
        )

    return ScriptReport(
        entries=tuple(entries),
        failures=tuple(failures),
        scanned=scanned,
        truncated=truncated,
    )
