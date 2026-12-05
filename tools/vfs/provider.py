"""Read-only virtual game filesystem: loose files plus ``.rpa`` archives.

Ren'Py does not distinguish "a file on disk" from "a file in an archive" at the
game-script level. ``renpy.loadable`` / ``renpy.open_file`` /
``renpy.list_files`` resolve both through one namespace. This module provides
the same view for the host tools and, later, the Vita runtime.

Semantics replicated from ``renpy/loader.py`` (pinned 8.5.3):

- logical paths use ``/`` and are normalised by collapsing repeated slashes and
  stripping leading slashes;
- loose files are indexed with a case-insensitive, NFC-normalised map, so
  ``Images/BG.PNG`` resolves to ``images/bg.png`` on a case-sensitive
  filesystem;
- loose files win over archive members;
- archives are searched in *descending* order of their path-without-extension,
  matching ``arc_files.sort(reverse=True)``;
- ``.rpa``/``.rpi`` files are archives, not listable game files;
- ``cache/`` and ``saves/`` entries are never listed;
- hidden files/directories (leading ``.``) are skipped;
- symlinks are never followed.

Everything is read-only. Game data is untrusted: paths are validated, archive
bounds are re-checked on every read, and sizes are capped.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from tools.rpa.archive import (
    RpaArchive,
    RpaError,
    is_safe_logical_path,
    parse_archive,
    read_entry,
)

ARCHIVE_EXTENSIONS = {".rpa", ".rpi"}
HIDDEN_PREFIX = "."
EXCLUDED_PREFIXES = ("cache/", "saves/")

DEFAULT_MAX_ENTRY_BYTES = 256 * 1024 * 1024
DEFAULT_MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
DEFAULT_MAX_ARCHIVES = 64


class VfsError(Exception):
    """Raised when the virtual filesystem cannot satisfy a request."""


@dataclass(frozen=True)
class VfsEntry:
    logical_path: str
    source: str  # "loose" or "archive"
    size: int
    archive: str | None = None
    physical_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "logical_path": self.logical_path,
            "source": self.source,
            "size": self.size,
            "archive": self.archive,
            "physical_path": self.physical_path,
        }


@dataclass(frozen=True)
class _ArchiveSource:
    stem: str
    relative_path: str
    archive: RpaArchive
    data: bytes


def normalize_logical_path(name: str) -> str:
    """Apply Ren'Py's ``load()`` path normalisation."""

    return re.sub(r"/+", "/", name).lstrip("/")


def nfc_lower(name: str) -> str:
    return unicodedata.normalize("NFC", name.lower())


def _iter_tree(root: Path) -> Iterator[tuple[Path, str]]:
    """Yield ``(path, relative_posix)`` for files, skipping hidden/symlinks."""

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(HIDDEN_PREFIX)
            and not (Path(dirpath) / name).is_symlink()
        )

        for name in sorted(filenames):
            if name.startswith(HIDDEN_PREFIX):
                continue

            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                continue

            relative = path.relative_to(root).as_posix()
            yield path, relative


class GameFilesystem:
    """A read-only merged view of a game directory and its archives."""

    def __init__(
        self,
        root: str | os.PathLike[str],
        *,
        include_archives: bool = True,
        force_archives: bool = False,
        max_archives: int = DEFAULT_MAX_ARCHIVES,
        max_archive_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
    ) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise VfsError(f"game root is not a directory: {self.root}")

        self.force_archives = force_archives
        self.warnings: list[str] = []

        # logical path -> absolute physical path (loose files)
        self._loose: dict[str, Path] = {}
        # NFC-lowercased logical path -> canonical logical path
        self._lower_map: dict[str, str] = {}
        # logical path -> entry (deduped, loose first)
        self._entries: dict[str, VfsEntry] = {}
        # archive candidates, sorted later
        self._archive_files: list[tuple[str, str, Path]] = []
        self._archives: list[_ArchiveSource] = []

        for path, relative in _iter_tree(self.root):
            if relative.startswith(EXCLUDED_PREFIXES):
                continue

            suffix = path.suffix.lower()
            if suffix in ARCHIVE_EXTENSIONS:
                self._archive_files.append(
                    (str(path.with_suffix("")), suffix, path)
                )
                continue

            self._loose[relative] = path
            self._lower_map.setdefault(nfc_lower(relative), relative)
            self._entries.setdefault(
                relative,
                VfsEntry(
                    logical_path=relative,
                    source="loose",
                    size=path.stat().st_size,
                    physical_path=str(path),
                ),
            )

        if include_archives:
            self._load_archives(
                max_archives=max_archives,
                max_archive_bytes=max_archive_bytes,
            )

    # -- construction ----------------------------------------------------

    def _load_archives(
        self, *, max_archives: int, max_archive_bytes: int
    ) -> None:
        # Upstream: arc_files.sort(reverse=True) over (stem, ext, fn).
        self._archive_files.sort(reverse=True)

        if len(self._archive_files) > max_archives:
            self.warnings.append(
                f"archive limit {max_archives} reached; "
                f"{len(self._archive_files) - max_archives} archive(s) not indexed"
            )

        for stem, _ext, path in self._archive_files[:max_archives]:
            relative = path.relative_to(self.root).as_posix()
            try:
                size = path.stat().st_size
                if size > max_archive_bytes:
                    self.warnings.append(
                        f"{relative}: {size} bytes exceeds the "
                        f"{max_archive_bytes}-byte archive limit"
                    )
                    continue
                data = path.read_bytes()
                archive = parse_archive(data)
            except (OSError, RpaError) as exc:
                self.warnings.append(f"{relative}: {exc}")
                continue

            for warning in archive.warnings:
                self.warnings.append(f"{relative}: {warning}")

            self._archives.append(
                _ArchiveSource(
                    stem=stem,
                    relative_path=relative,
                    archive=archive,
                    data=data,
                )
            )

            for name in archive.names():
                if name.startswith(EXCLUDED_PREFIXES):
                    continue
                self._entries.setdefault(
                    name,
                    VfsEntry(
                        logical_path=name,
                        source="archive",
                        size=archive.entry_size(name),
                        archive=relative,
                    ),
                )

    # -- queries ---------------------------------------------------------

    def list_files(self) -> tuple[str, ...]:
        """All logical game files, sorted, excluding ``saves/`` and ``cache/``."""

        return tuple(
            sorted(
                name
                for name in self._entries
                if not name.startswith(EXCLUDED_PREFIXES)
            )
        )

    def __len__(self) -> int:
        return len(self.list_files())

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.resolve(name) is not None

    def canonical_name(self, name: str) -> str:
        """Normalise and apply the loose-file case map."""

        normalised = normalize_logical_path(name)
        return self._lower_map.get(nfc_lower(normalised), normalised)

    def resolve(self, name: str) -> VfsEntry | None:
        """Find ``name`` using Ren'Py's lookup order."""

        normalised = normalize_logical_path(name)
        if not normalised or not is_safe_logical_path(normalised):
            return None

        canonical = self._lower_map.get(nfc_lower(normalised), normalised)

        if not self.force_archives:
            loose = self._loose.get(canonical)
            if loose is not None:
                return self._entries[canonical]

        for source in self._archives:
            if canonical in source.archive.segments:
                return VfsEntry(
                    logical_path=canonical,
                    source="archive",
                    size=source.archive.entry_size(canonical),
                    archive=source.relative_path,
                )

        return None

    def loadable(self, name: str) -> bool:
        return self.resolve(name) is not None

    def stat(self, name: str) -> VfsEntry | None:
        return self.resolve(name)

    def read(
        self,
        name: str,
        *,
        max_bytes: int = DEFAULT_MAX_ENTRY_BYTES,
    ) -> bytes:
        """Return the bytes of ``name`` or raise :class:`VfsError`."""

        normalised = normalize_logical_path(name)
        entry = self.resolve(normalised)
        if entry is None:
            raise FileNotFoundError(f"couldn't find file {name!r}")

        if entry.size > max_bytes:
            raise VfsError(
                f"{entry.logical_path!r} is {entry.size} bytes, "
                f"over the {max_bytes}-byte limit"
            )

        if entry.source == "loose":
            path = self._loose[entry.logical_path]
            self._ensure_inside_root(path)
            try:
                data = path.read_bytes()
            except OSError as exc:
                raise VfsError(f"{entry.logical_path!r}: {exc}") from exc
            if len(data) > max_bytes:
                raise VfsError(f"{entry.logical_path!r} grew past the size limit")
            return data

        for source in self._archives:
            if (
                source.relative_path == entry.archive
                and entry.logical_path in source.archive.segments
            ):
                try:
                    return read_entry(
                        source.data,
                        source.archive,
                        entry.logical_path,
                        max_bytes=max_bytes,
                    )
                except RpaError as exc:
                    raise VfsError(
                        f"{entry.logical_path!r}: {exc}"
                    ) from exc

        raise VfsError(
            f"{entry.logical_path!r} is listed in {entry.archive!r} "
            "but no archive provides it"
        )

    def _ensure_inside_root(self, path: Path) -> None:
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root):
            raise VfsError(f"{path} escapes the game root {self.root}")

    def archive_names(self) -> tuple[str, ...]:
        return tuple(source.relative_path for source in self._archives)

    def to_dict(self) -> dict[str, Any]:
        files = self.list_files()
        return {
            "root": str(self.root),
            "files": len(files),
            "loose_files": sum(
                1 for name in files if self._entries[name].source == "loose"
            ),
            "archive_files": sum(
                1 for name in files if self._entries[name].source == "archive"
            ),
            "archives": list(self.archive_names()),
            "warnings": list(self.warnings),
        }
