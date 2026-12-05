"""SELF unpacking tests.

A Vita SELF keeps the program headers and the segment bytes of the VELF it was
made from, so a VELF can be rebuilt from it and handed back to
vita-make-fself. That is how the Phase 4 probes can be repackaged with
different flags without rebuilding CPython.

These tests use a synthetic SELF built in the test itself, so they run without
VitaSDK. The real-artefact check (rebuild the renderer's VELF from its SELF,
repack, compare) is done by hand and recorded in docs/TEST_REPORT.md.
"""

from __future__ import annotations

import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from tools.vita_self import (
    ELF_HEADER,
    PHDR,
    SECTION_INFO,
    SELF_HEADER,
    SelfError,
    build_velf,
    read_self,
)

PT_LOAD = 0x1
PT_SCE_RELA = 0x60000000

ELF_MAGIC = b"\x7fELF\x01\x01\x01\x00" + b"\x00" * 8


def _segment(p_type: int, p_offset: int, p_vaddr: int, data: bytes, memsz: int = 0) -> bytes:
    return PHDR.pack(
        p_type,
        p_offset,
        p_vaddr,
        p_vaddr,
        len(data),
        memsz or len(data),
        5 if p_type == PT_LOAD else 0,
        0x1000 if p_type == PT_LOAD else 0x10,
    )


def make_self(segments, *, compressed=True, encryption=0) -> bytes:
    """Assemble a minimal but structurally valid SELF.

    `segments` is a list of (p_type, p_vaddr, payload) tuples.
    """
    elf_offset = 0xA0
    phdr_offset = 0xE0
    section_info_offset = 0x140
    data_offset = 0x200

    phdrs = []
    section_info = []
    blobs = []
    cursor = data_offset
    for index, (p_type, p_vaddr, payload) in enumerate(segments):
        p_offset = 0x1000 + index * 0x10000
        phdrs.append(_segment(p_type, p_offset, p_vaddr, payload))
        if payload:
            blob = zlib.compress(payload, 9) if compressed else payload
            mode = 2 if compressed else 0
        else:
            blob = b""
            mode = 0
        section_info.append(SECTION_INFO.pack(cursor, len(blob), mode, encryption))
        blobs.append(blob)
        cursor += len(blob)

    elf_header = ELF_HEADER.pack(
        ELF_MAGIC,
        0xFE04,                 # ET_SCE_RELEXEC
        0x28,                   # EM_ARM
        1,
        0x1234,                 # e_entry (module-relative)
        ELF_HEADER.size,
        0,
        0x5000000,
        ELF_HEADER.size,
        PHDR.size,
        len(segments),
        0,
        0,
        0,
    )

    header_len = 0x1000
    out = bytearray(max(cursor, header_len))
    out[0:ELF_HEADER.size] = elf_header

    fields = [
        0x00454353,  # magic
        3,           # version
        0x00C0,      # sdk_type
        1,           # header_type
        0x600,       # metadata_offset
    ]
    fields += [
        header_len,             # 5 header_len
        len(out),               # 6 elf_filesize
        len(out),               # 7 self_filesize
        0,                      # 8 unknown
        4,                      # 9 self_offset
        0x80,                   # 10 appinfo_offset
        elf_offset,             # 11 elf_offset
        phdr_offset,            # 12 phdr_offset
        0,                      # 13 shdr_offset
        section_info_offset,    # 14 section_info_offset
        0x1A0,                  # 15 sceversion_offset
        0x1B0,                  # 16 controlinfo_offset
        0x2C0,                  # 17 controlinfo_size
        0,                      # 18 padding
    ]
    struct.pack_into(SELF_HEADER.format, out, 0, *fields)

    out[elf_offset : elf_offset + ELF_HEADER.size] = elf_header
    out[phdr_offset : phdr_offset + len(phdrs) * PHDR.size] = b"".join(phdrs)
    out[section_info_offset : section_info_offset + len(section_info) * SECTION_INFO.size] = (
        b"".join(section_info)
    )
    cursor = data_offset
    for blob in blobs:
        out[cursor : cursor + len(blob)] = blob
        cursor += len(blob)
    return bytes(out)


class ReadSelfTests(unittest.TestCase):
    def _write(self, payload: bytes) -> Path:
        directory = tempfile.mkdtemp()
        path = Path(directory) / "eboot.bin"
        path.write_bytes(payload)
        return path

    def test_reads_segments_and_relocations(self):
        text = bytes(range(256)) * 4
        data = b"module-info" * 8
        relocs = b"\x00\x02\x00\x00" * 6          # two 12-byte entries
        raw = make_self(
            [
                (PT_LOAD, 0x81000000, text),
                (PT_LOAD, 0x81570000, data),
                (PT_SCE_RELA, 0x00000000, relocs),
            ]
        )

        parsed = read_self(self._write(raw))

        self.assertEqual(len(parsed.segments), 3)
        self.assertEqual(parsed.segments[0].p_vaddr, 0x81000000)
        self.assertEqual(parsed.segments[0].data, text)
        self.assertEqual(parsed.segments[1].p_vaddr, 0x81570000)
        self.assertEqual(parsed.segments[1].data, data)
        self.assertEqual(parsed.relocation_count, 2)

    def test_rejects_wrong_magic(self):
        raw = bytearray(make_self([(PT_LOAD, 0x81000000, b"\x01\x02\x03\x04")]))
        raw[0] = 0x00
        with self.assertRaises(SelfError):
            read_self(self._write(bytes(raw)))

    def test_rejects_encrypted_segment(self):
        raw = make_self([(PT_LOAD, 0x81000000, b"payload")], encryption=1)
        with self.assertRaises(SelfError):
            read_self(self._write(raw))

    def test_rejects_truncated_segment(self):
        raw = bytearray(make_self([(PT_LOAD, 0x81000000, b"payload" * 32)]))
        # Point the segment's stored bytes past the end of the file.
        entry = 0x140
        struct.pack_into("<Q", raw, entry, len(raw) - 4)
        with self.assertRaises(SelfError):
            read_self(self._write(bytes(raw)))

    def test_rejects_size_mismatch(self):
        raw = bytearray(make_self([(PT_LOAD, 0x81000000, b"payload" * 32)]))
        # Tell the program header the segment is one byte shorter than the
        # bytes actually stored, so the length check must reject it.
        phdr_p_filesz = 0xE0 + 16
        filesz = struct.unpack_from("<I", raw, phdr_p_filesz)[0]
        struct.pack_into("<I", raw, phdr_p_filesz, filesz - 1)
        with self.assertRaises(SelfError):
            read_self(self._write(bytes(raw)))


class BuildVelfTests(unittest.TestCase):
    def _write(self, payload: bytes) -> Path:
        directory = tempfile.mkdtemp()
        path = Path(directory) / "eboot.bin"
        path.write_bytes(payload)
        return path

    def test_round_trips_segments(self):
        text = bytes(range(256)) * 8
        data = b"rw-data" * 16
        raw = make_self(
            [
                (PT_LOAD, 0x81000000, text),
                (PT_LOAD, 0x81570000, data),
                (PT_SCE_RELA, 0x00000000, b"\x00\x02\x00\x00" * 3),
            ]
        )
        parsed = read_self(self._write(raw))
        velf = build_velf(parsed)

        (e_ident, e_type, e_machine, _version, e_entry, e_phoff, e_shoff,
         e_flags, _ehsize, e_phentsize, e_phnum, _shentsize, e_shnum,
         _shstrndx) = ELF_HEADER.unpack_from(velf, 0)

        self.assertEqual(e_ident[:4], b"\x7fELF")
        self.assertEqual(e_type, 0xFE04)
        self.assertEqual(e_machine, 0x28)
        self.assertEqual(e_entry, parsed.e_entry)
        self.assertEqual(e_flags, parsed.e_flags)
        self.assertEqual(e_phoff, ELF_HEADER.size)
        self.assertEqual(e_phentsize, PHDR.size)
        self.assertEqual(e_phnum, 3)
        self.assertEqual(e_shoff, 0)
        self.assertEqual(e_shnum, 0)

        for seg in parsed.segments:
            if seg.p_filesz:
                start = seg.p_offset
                self.assertEqual(velf[start : start + seg.p_filesz], seg.data)

    def test_preserves_uncompressed_segments(self):
        payload = b"stored-uncompressed" * 4
        raw = make_self([(PT_LOAD, 0x81000000, payload)], compressed=False)
        parsed = read_self(self._write(raw))
        self.assertEqual(parsed.segments[0].data, payload)
        self.assertEqual(build_velf(parsed)[0x1000 : 0x1000 + len(payload)], payload)

    def test_empty_segment_is_handled(self):
        raw = make_self([(PT_LOAD, 0x81000000, b"code"), (PT_SCE_RELA, 0, b"")])
        parsed = read_self(self._write(raw))
        self.assertEqual(parsed.relocation_count, 0)
        # Only the first segment has bytes, so the image ends after them.
        self.assertEqual(len(build_velf(parsed)), 0x1000 + len(b"code"))


if __name__ == "__main__":
    unittest.main()
