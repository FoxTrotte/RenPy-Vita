#!/usr/bin/env python3
"""Inspect and unpack PlayStation Vita SELF files.

Why this exists
---------------
`vita-make-fself` turns a VELF into a SELF (the encrypted-looking `eboot.bin`
the console loads). There is no official inverse tool, but the SELF keeps
enough of the original ELF to rebuild one: the ELF header, the program
headers, a per-segment table describing where each segment's bytes live in the
SELF, and the segment bytes themselves (optionally zlib-compressed).

That matters here because a SELF can be repackaged with different
`vita-make-fself` flags without rebuilding the program. The Phase 4 probes are
multi-megabyte CPython links that take hours to rebuild, so being able to
repackage them is the difference between testing a fix today and testing it
tomorrow.

The rebuilt VELF is only a container for `vita-make-fself`; it carries no
section headers (the SELF does not store them). Round-trip fidelity is checked
by `tests/host/test_vita_self.py` and, on real artefacts, by repacking the
renderer app and comparing the result byte-for-byte with the SELF that the
CMake build produced.

SELF header layout (offsets are from the start of the file)
-----------------------------------------------------------
    0x00 u32 magic           0x00454353 ("SCE\\0")
    0x04 u32 version         3
    0x08 u16 sdk_type
    0x0A u16 header_type
    0x0C u32 metadata_offset
    0x10 u64 header_len
    0x18 u64 elf_filesize
    0x20 u64 self_filesize
    0x28 u64 unknown
    0x30 u64 self_offset
    0x38 u64 appinfo_offset
    0x40 u64 elf_offset
    0x48 u64 phdr_offset
    0x50 u64 shdr_offset
    0x58 u64 section_info_offset
    0x60 u64 sceversion_offset
    0x68 u64 controlinfo_offset
    0x70 u64 controlinfo_size
    0x78 u64 padding

Section info entry (32 bytes each, one per program header)
----------------------------------------------------------
    +0x00 u64 offset     where the segment bytes start inside the SELF
    +0x08 u64 size       length of those bytes (compressed length if compressed)
    +0x10 u32 compressed 0 = stored, 2 = zlib
    +0x14 u32 encryption 0 = plain
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

SELF_MAGIC = 0x00454353
SELF_HEADER = struct.Struct("<IIHHI" + "Q" * 14)
SECTION_INFO = struct.Struct("<QQII8x")
ELF_HEADER = struct.Struct("<16sHHIIIIIHHHHHH")
PHDR = struct.Struct("<8I")

PT_LOAD = 0x1
PT_SCE_RELA = 0x60000000

COMPRESSION_STORED = 0
COMPRESSION_ZLIB = 2


class SelfError(Exception):
    """Raised when a file cannot be understood as a SELF."""


@dataclass
class Segment:
    index: int
    p_type: int
    p_offset: int
    p_vaddr: int
    p_filesz: int
    p_memsz: int
    p_flags: int
    p_align: int
    data: bytes

    @property
    def is_relocation_table(self) -> bool:
        return self.p_type == PT_SCE_RELA


@dataclass
class SelfFile:
    path: Path
    header_len: int
    elf_offset: int
    phdr_offset: int
    section_info_offset: int
    controlinfo_offset: int
    controlinfo_size: int
    elf_header: bytes
    e_type: int
    e_machine: int
    e_entry: int
    e_flags: int
    segments: list

    @property
    def relocation_count(self) -> int:
        """Number of .sce.rel entries.

        Each entry is 12 bytes: a 32-bit relocation type, a 32-bit
        module-relative offset, and a 32-bit addend. (The renderer app's table
        is 0x46038 bytes, i.e. 23,898 entries, which matches the earlier
        hand count.)
        """
        for seg in self.segments:
            if seg.is_relocation_table:
                return len(seg.data) // 12
        return 0


def read_self(path: Path) -> SelfFile:
    raw = Path(path).read_bytes()
    if len(raw) < SELF_HEADER.size:
        raise SelfError(f"{path}: too short to be a SELF ({len(raw)} bytes)")

    fields = SELF_HEADER.unpack_from(raw, 0)
    magic = fields[0]
    if magic != SELF_MAGIC:
        raise SelfError(f"{path}: not a SELF (magic {magic:#010x}, expected {SELF_MAGIC:#010x})")

    elf_offset = fields[11]
    phdr_offset = fields[12]
    section_info_offset = fields[14]

    elf_header = raw[elf_offset : elf_offset + ELF_HEADER.size]
    if len(elf_header) != ELF_HEADER.size:
        raise SelfError(f"{path}: truncated ELF header at {elf_offset:#x}")

    (e_ident, e_type, e_machine, _e_version, e_entry, _e_phoff, _e_shoff,
     e_flags, _e_ehsize, e_phentsize, e_phnum, _e_shentsize, _e_shnum,
     _e_shstrndx) = ELF_HEADER.unpack(elf_header)

    if e_phentsize != PHDR.size:
        raise SelfError(f"{path}: unexpected program header size {e_phentsize}")

    segments = []
    for i in range(e_phnum):
        ph = PHDR.unpack_from(raw, phdr_offset + i * PHDR.size)
        p_type, p_offset, p_vaddr, _p_paddr, p_filesz, p_memsz, p_flags, p_align = ph

        if p_filesz == 0:
            data = b""
        else:
            soff, slen, compressed, encryption = SECTION_INFO.unpack_from(
                raw, section_info_offset + i * SECTION_INFO.size
            )
            if encryption != 0:
                raise SelfError(f"{path}: segment {i} is encrypted (mode {encryption})")
            blob = raw[soff : soff + slen]
            if len(blob) != slen:
                raise SelfError(f"{path}: segment {i} runs past end of file")
            if compressed == COMPRESSION_ZLIB:
                try:
                    data = zlib.decompress(blob)
                except zlib.error as exc:
                    raise SelfError(f"{path}: segment {i} is not valid zlib data ({exc})") from exc
            elif compressed == COMPRESSION_STORED:
                data = blob
            else:
                raise SelfError(f"{path}: segment {i} uses unknown compression {compressed}")

            if len(data) != p_filesz:
                raise SelfError(
                    f"{path}: segment {i} decompressed to {len(data)} bytes, "
                    f"program header says {p_filesz}"
                )

        segments.append(
            Segment(i, p_type, p_offset, p_vaddr, p_filesz, p_memsz, p_flags, p_align, data)
        )

    return SelfFile(
        path=Path(path),
        header_len=fields[5],
        elf_offset=elf_offset,
        phdr_offset=phdr_offset,
        section_info_offset=section_info_offset,
        controlinfo_offset=fields[16],
        controlinfo_size=fields[17],
        elf_header=elf_header,
        e_type=e_type,
        e_machine=e_machine,
        e_entry=e_entry,
        e_flags=e_flags,
        segments=segments,
    )


def build_velf(self_file: SelfFile) -> bytes:
    """Rebuild a minimal ET_SCE_RELEXEC ELF that vita-make-fself accepts.

    Program header offsets are preserved from the original, so the repacked
    SELF differs from the input only in the flags that were asked for.
    """
    segments = self_file.segments
    phdr_offset = ELF_HEADER.size
    phdr_bytes = b"".join(
        PHDR.pack(
            seg.p_type,
            seg.p_offset,
            seg.p_vaddr,
            seg.p_vaddr,
            seg.p_filesz,
            seg.p_memsz,
            seg.p_flags,
            seg.p_align,
        )
        for seg in segments
    )

    (
        e_ident, e_type, e_machine, e_version, e_entry, _e_phoff, _e_shoff,
        e_flags, _e_ehsize, _e_phentsize, _e_phnum, _e_shentsize, _e_shnum,
        _e_shstrndx,
    ) = ELF_HEADER.unpack(self_file.elf_header)

    header = ELF_HEADER.pack(
        e_ident,
        e_type,
        e_machine,
        e_version,
        e_entry,
        phdr_offset,
        0,                       # e_shoff
        e_flags,
        ELF_HEADER.size,
        PHDR.size,
        len(segments),
        0,                       # e_shentsize
        0,                       # e_shnum
        0,                       # e_shstrndx
    )

    end = phdr_offset + len(phdr_bytes)
    for seg in segments:
        if seg.p_filesz == 0:
            continue
        end = max(end, seg.p_offset + seg.p_filesz)

    image = bytearray(end)
    image[0 : len(header)] = header
    image[phdr_offset : phdr_offset + len(phdr_bytes)] = phdr_bytes
    for seg in segments:
        if seg.p_filesz:
            image[seg.p_offset : seg.p_offset + seg.p_filesz] = seg.data
    return bytes(image)


def describe(self_file: SelfFile) -> str:
    lines = [
        f"{self_file.path}",
        f"  ELF type {self_file.e_type:#x}, machine {self_file.e_machine:#x}, "
        f"entry {self_file.e_entry:#x}, flags {self_file.e_flags:#x}",
        f"  elf_offset {self_file.elf_offset:#x}, phdr_offset {self_file.phdr_offset:#x}, "
        f"section_info_offset {self_file.section_info_offset:#x}",
        f"  control info {self_file.controlinfo_offset:#x} "
        f"({self_file.controlinfo_size} bytes)",
        f"  relocations {self_file.relocation_count}",
    ]
    for seg in self_file.segments:
        kind = "RELA" if seg.is_relocation_table else ("LOAD" if seg.p_type == PT_LOAD else "?")
        lines.append(
            f"  segment {seg.index}: {kind} vaddr {seg.p_vaddr:#010x} "
            f"filesz {seg.p_filesz:#08x} memsz {seg.p_memsz:#08x} "
            f"flags {seg.p_flags:#x}"
        )
    return "\n".join(lines)


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="print the structure of a SELF")
    info.add_argument("self_file", type=Path)

    extract = sub.add_parser("extract", help="rebuild a VELF from a SELF")
    extract.add_argument("self_file", type=Path)
    extract.add_argument("output", type=Path)

    args = parser.parse_args(argv)

    try:
        parsed = read_self(args.self_file)
    except (OSError, SelfError, zlib.error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.command == "info":
        print(describe(parsed))
        return 0

    velf = build_velf(parsed)
    args.output.write_bytes(velf)
    print(f"wrote {args.output}: {len(velf)} bytes, {len(parsed.segments)} segments, "
          f"{parsed.relocation_count} relocations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
