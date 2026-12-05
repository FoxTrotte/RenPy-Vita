"""Bounded inventory of Ren'Py ``.rpa`` archives in a game folder.

Host-side compatibility summary: which archive formats are present, how many
entries each holds, and whether any archive is malformed. The index is parsed
without unpickling; see :mod:`tools.rpa.archive`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.rpa import RpaError, parse_archive

ARCHIVE_EXTENSIONS = {".rpa", ".rpi"}
DEFAULT_MAX_ARCHIVES = 64
DEFAULT_MAX_ARCHIVE_BYTES = 512 * 1024 * 1024


@dataclass(frozen=True)
class ArchiveEntry:
    path: str
    size: int
    format: str
    version: int
    entries: int
    data_bytes: int
    key: int | None
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "format": self.format,
            "version": self.version,
            "entries": self.entries,
            "data_bytes": self.data_bytes,
            "key": self.key,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class ArchiveReport:
    entries: tuple[ArchiveEntry, ...]
    failures: tuple[str, ...]
    scanned: int
    truncated: bool

    @property
    def formats(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.entries:
            counts[entry.format] = counts.get(entry.format, 0) + 1
        return counts

    @property
    def total_entries(self) -> int:
        return sum(entry.entries for entry in self.entries)

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": len(self.entries),
            "scanned": self.scanned,
            "truncated": self.truncated,
            "formats": dict(sorted(self.formats.items())),
            "entries": self.total_entries,
            "failures": list(self.failures),
            "archives": [entry.to_dict() for entry in self.entries],
        }


def _iter_archives(root: Path):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            name for name in dirnames if not (Path(dirpath) / name).is_symlink()
        )
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            if path.suffix.lower() not in ARCHIVE_EXTENSIONS:
                continue
            yield path


def scan_archives(
    root: Path,
    *,
    limit: int = DEFAULT_MAX_ARCHIVES,
    max_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
) -> ArchiveReport:
    """Inspect up to ``limit`` archives under ``root``."""

    root = root.resolve()
    entries: list[ArchiveEntry] = []
    failures: list[str] = []
    scanned = 0
    truncated = False

    for path in _iter_archives(root):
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
            archive = parse_archive(path.read_bytes())
        except (OSError, RpaError) as exc:
            failures.append(f"{relative}: {exc}")
            continue

        data_bytes = sum(
            archive.entry_size(name) for name in archive.names()
        )
        entries.append(
            ArchiveEntry(
                path=relative,
                size=size,
                format=archive.format,
                version=archive.version,
                entries=len(archive),
                data_bytes=data_bytes,
                key=archive.key,
                warnings=archive.warnings,
            )
        )

    return ArchiveReport(
        entries=tuple(entries),
        failures=tuple(failures),
        scanned=scanned,
        truncated=truncated,
    )
