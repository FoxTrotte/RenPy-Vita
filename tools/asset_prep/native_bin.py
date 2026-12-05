"""Read-only inventory of native binaries in a Ren'Py game folder.

Published Windows builds contain PE executables and DLLs (and sometimes `.pyd`
extension modules). They are x86/x64 platform binaries and cannot be executed
on an ARM Vita. This module reads only their headers to classify them; it never
loads, maps or executes them.

The Vita runtime replaces the Ren'Py engine and its bundled libraries. Native
code shipped specifically by the game (for example a custom `.pyd` in `game/`)
cannot be replaced automatically and is flagged as requiring a Vita rebuild.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NATIVE_EXTENSIONS = {".exe", ".dll", ".pyd", ".so", ".dylib"}
MAX_HEADER_BYTES = 4096
MAX_NATIVE_BINARIES = 1024

_PE_MACHINES = {
    0x014C: "x86",
    0x8664: "x86_64",
    0x01C0: "arm",
    0x01C4: "arm",
    0xAA64: "arm64",
}

_ELF_MACHINES = {
    3: "x86",
    62: "x86_64",
    40: "arm",
    183: "arm64",
}


@dataclass(frozen=True)
class NativeBinary:
    path: str
    size: int
    format: str
    arch: str
    kind: str
    category: str
    is_dll: bool
    is_executable: bool
    requires_vita_rebuild: bool
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "format": self.format,
            "arch": self.arch,
            "kind": self.kind,
            "category": self.category,
            "is_dll": self.is_dll,
            "is_executable": self.is_executable,
            "requires_vita_rebuild": self.requires_vita_rebuild,
            "note": self.note,
        }


@dataclass(frozen=True)
class NativeBinaryReport:
    entries: tuple[NativeBinary, ...]
    warnings: tuple[str, ...]

    @property
    def game_specific_count(self) -> int:
        return sum(1 for entry in self.entries if entry.requires_vita_rebuild)

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": len(self.entries),
            "game_specific_count": self.game_specific_count,
            "entries": [entry.to_dict() for entry in self.entries],
            "warnings": list(self.warnings),
        }


def _u16le(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def _u32le(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _category(relative_path: str, kind: str) -> str:
    parts = Path(relative_path).parts
    lowered = relative_path.lower()
    if kind == "exe" and len(parts) == 1:
        return "launcher"
    if parts and parts[0].lower() == "lib":
        return "engine_or_bundled_library"
    if parts and parts[0].lower() == "game":
        return "game_specific"
    return "unknown"


def _kind(suffix: str) -> str:
    return {
        ".exe": "exe",
        ".dll": "dll",
        ".pyd": "pyd",
        ".so": "so",
        ".dylib": "dylib",
    }.get(suffix, "unknown")


def _parse_pe(data: bytes, relative_path: str, size: int) -> NativeBinary | None:
    if len(data) < 0x40 or data[0:2] != b"MZ":
        return None
    pe_offset = _u32le(data, 0x3C)
    if pe_offset + 24 > len(data):
        return None
    if data[pe_offset : pe_offset + 4] != b"PE\x00\x00":
        return None

    machine = _u16le(data, pe_offset + 4)
    characteristics = _u16le(data, pe_offset + 22)
    optional_magic = _u16le(data, pe_offset + 24) if pe_offset + 26 <= len(data) else 0

    is_dll = bool(characteristics & 0x2000)
    is_executable = bool(characteristics & 0x0002)
    kind = _kind(Path(relative_path).suffix.lower())
    category = _category(relative_path, kind)
    arch = _PE_MACHINES.get(machine, f"pe-machine-0x{machine:04x}")

    notes = []
    if optional_magic == 0x20B:
        notes.append("PE32+")
    elif optional_magic == 0x10B:
        notes.append("PE32")
    if category == "game_specific":
        notes.append("game-supplied native code; requires a Vita rebuild")
    elif category == "engine_or_bundled_library":
        notes.append("assumed engine/bundled library; replaced by the Vita runtime")

    return NativeBinary(
        path=relative_path,
        size=size,
        format="pe",
        arch=arch,
        kind=kind,
        category=category,
        is_dll=is_dll,
        is_executable=is_executable,
        requires_vita_rebuild=category in ("game_specific", "unknown"),
        note="; ".join(notes),
    )


def _parse_elf(data: bytes, relative_path: str, size: int) -> NativeBinary | None:
    if len(data) < 20 or data[0:4] != b"\x7fELF":
        return None

    elf_class = data[4]
    elf_data = data[5]
    endian = "<" if elf_data == 1 else ">" if elf_data == 2 else None
    if endian is None:
        return None

    e_type = struct.unpack_from(f"{endian}H", data, 16)[0]
    e_machine = struct.unpack_from(f"{endian}H", data, 18)[0]
    kind = _kind(Path(relative_path).suffix.lower())
    category = _category(relative_path, kind)
    arch = _ELF_MACHINES.get(e_machine, f"elf-machine-{e_machine}")
    is_dll = e_type == 3 and kind in ("so", "dylib")
    is_executable = e_type == 2

    notes = [f"ELF{'64' if elf_class == 2 else '32'}"]
    if category == "game_specific":
        notes.append("game-supplied native code; requires a Vita rebuild")

    return NativeBinary(
        path=relative_path,
        size=size,
        format="elf",
        arch=arch,
        kind=kind,
        category=category,
        is_dll=is_dll,
        is_executable=is_executable,
        requires_vita_rebuild=category in ("game_specific", "unknown"),
        note="; ".join(notes),
    )


def classify_native(relative_path: str, data: bytes, size: int) -> NativeBinary | None:
    pe = _parse_pe(data, relative_path, size)
    if pe is not None:
        return pe
    return _parse_elf(data, relative_path, size)


def scan_native_binaries(root: Path) -> NativeBinaryReport:
    root = root.resolve()
    entries: list[NativeBinary] = []
    warnings: list[str] = []
    seen = 0

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            name for name in dirnames if not (Path(dirpath) / name).is_symlink()
        ]
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            if path.suffix.lower() not in NATIVE_EXTENSIONS:
                continue

            seen += 1
            if seen > MAX_NATIVE_BINARIES:
                warnings.append(
                    f"stopped after {MAX_NATIVE_BINARIES} native binaries; inventory truncated"
                )
                return NativeBinaryReport(tuple(entries), tuple(warnings))

            relative_path = path.relative_to(root).as_posix()
            try:
                size = path.stat().st_size
                with path.open("rb") as handle:
                    header = handle.read(MAX_HEADER_BYTES)
            except OSError as exc:
                warnings.append(f"{relative_path}: {exc}")
                continue

            parsed = classify_native(relative_path, header, size)
            if parsed is None:
                warnings.append(
                    f"{relative_path}: unrecognised native binary header "
                    f"({header[:4].hex()})"
                )
                continue
            entries.append(parsed)

    entries.sort(key=lambda entry: entry.path)
    return NativeBinaryReport(tuple(entries), tuple(warnings))
