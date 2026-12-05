"""Shared synthetic image fixtures for host tests.

These helpers build tiny, structurally valid headers without any third-party
dependency. They are not intended to decode pixels; they exist so the
metadata parsers can be tested deterministically and offline.
"""

from __future__ import annotations

import struct
import zlib


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def make_png(width: int = 4, height: int = 3, *, alpha: bool = True) -> bytes:
    color_type = 6 if alpha else 2
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    raw = b"".join(
        b"\x00" + bytes([255, 0, 0, 255] if alpha else [255, 0, 0]) * width
        for _ in range(height)
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(raw))
        + _png_chunk(b"IEND", b"")
    )


def make_png_trns(width: int = 2, height: int = 2) -> bytes:
    """Palette PNG with a tRNS chunk but colour type 3 (no alpha channel)."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = bytes([0, 0, 0, 255, 255, 255])
    trns = bytes([0])
    raw = b"".join(b"\x00" + b"\x00" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"PLTE", plte)
        + _png_chunk(b"tRNS", trns)
        + _png_chunk(b"IDAT", zlib.compress(raw))
        + _png_chunk(b"IEND", b"")
    )


def make_png_animated(width: int = 2, height: int = 2, frames: int = 3) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    actl = struct.pack(">II", frames, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"acTL", actl)
        + _png_chunk(b"IEND", b"")
    )


def make_jpeg(width: int = 640, height: int = 480, components: int = 3) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof_payload = (
        b"\x08"
        + struct.pack(">HH", height, width)
        + bytes([components])
        + b"\x01\x22\x00" * components
    )
    sof = b"\xff\xc0" + struct.pack(">H", len(sof_payload) + 2) + sof_payload
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def make_gif(
    width: int = 10,
    height: int = 8,
    *,
    frames: int = 1,
    transparent: bool = False,
) -> bytes:
    header = b"GIF89a"
    lsd = struct.pack("<HH", width, height) + b"\x80\x00\x00"
    gct = bytes([0, 0, 0, 255, 255, 255])
    out = bytearray(header + lsd + gct)
    for _ in range(frames):
        flags = 0x01 if transparent else 0x00
        out += b"\x21\xf9\x04" + bytes([flags, 0, 0, 0]) + b"\x00"
        out += b"\x2c" + struct.pack("<HHHH", 0, 0, width, height) + b"\x00"
        out += b"\x02\x02\x44\x01\x00"  # LZW min code size + one sub-block + terminator
    out += b"\x3b"
    return bytes(out)


def make_webp_vp8x(width: int = 320, height: int = 200, *, alpha: bool = True, animated: bool = False) -> bytes:
    flags = 0
    if alpha:
        flags |= 0x10
    if animated:
        flags |= 0x02
    payload = bytes([flags, 0, 0, 0]) + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    chunk = b"VP8X" + struct.pack("<I", len(payload)) + payload
    body = b"WEBP" + chunk
    if animated:
        body += b"ANMF" + struct.pack("<I", 0)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def make_bmp(width: int = 7, height: int = 5, bpp: int = 24) -> bytes:
    header = b"BM" + struct.pack("<IHHI", 54, 0, 0, 54)
    dib = struct.pack("<IiiHHIIiiII", 40, width, height, 1, bpp, 0, 0, 0, 0, 0, 0)
    return header + dib


def make_avif(animated: bool = False) -> bytes:
    brand = b"avis" if animated else b"avif"
    ftyp = b"ftyp" + brand + struct.pack(">I", 0) + b"mif1" + brand
    box = struct.pack(">I", len(ftyp) + 4) + ftyp
    return box + b"\x00" * 8


def make_pe(
    machine: int = 0x8664,
    *,
    dll: bool = False,
    pe32plus: bool = True,
    executable: bool = True,
) -> bytes:
    """Build a minimal PE header. It is not a runnable program."""
    e_lfanew = 0x80
    data = bytearray(0x100)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, e_lfanew)
    data[e_lfanew : e_lfanew + 4] = b"PE\x00\x00"
    struct.pack_into("<H", data, e_lfanew + 4, machine)
    struct.pack_into("<H", data, e_lfanew + 20, 0xF0 if pe32plus else 0xE0)
    characteristics = 0
    if executable:
        characteristics |= 0x0002
    if dll:
        characteristics |= 0x2000
    struct.pack_into("<H", data, e_lfanew + 22, characteristics)
    struct.pack_into("<H", data, e_lfanew + 24, 0x20B if pe32plus else 0x10B)
    return bytes(data)


def make_elf(machine: int = 40, *, elf_class: int = 1, e_type: int = 3) -> bytes:
    """Build a minimal ELF header. It is not a runnable program."""
    ident = bytearray(16)
    ident[0:4] = b"\x7fELF"
    ident[4] = elf_class
    ident[5] = 1  # little-endian
    ident[6] = 1  # ELF version
    return bytes(ident) + struct.pack("<HH", e_type, machine) + b"\x00" * 44


# ---------------------------------------------------------------------------
# Ren'Py .rpyc fixtures
#
# These helpers implement the RPYC2 container independently of tools.rpyc so
# that the reader is checked against the documented format rather than against
# its own writer. The format is defined by renpy/script.py in the pinned tree.
# ---------------------------------------------------------------------------

RPYC2_HEADER = b"RENPY RPC2"
RPYC_SLOT_TABLE_SIZE = 36
RPYC_DATA_OFFSET = len(RPYC2_HEADER) + RPYC_SLOT_TABLE_SIZE


def make_rpyc(
    payloads: dict[int, bytes],
    *,
    digest: bytes = b"\x00" * 16,
) -> bytes:
    """Build an RPYC2 container from ``{slot: uncompressed payload}``."""

    table = bytearray(RPYC_SLOT_TABLE_SIZE)
    body = bytearray()

    for slot in sorted(payloads):
        compressed = zlib.compress(payloads[slot], 3)
        start = RPYC_DATA_OFFSET + len(body)
        struct.pack_into("III", table, (slot - 1) * 12, slot, start, len(compressed))
        body += compressed

    return RPYC2_HEADER + bytes(table) + bytes(body) + digest


def make_legacy_rpyc(payload: bytes, *, digest: bytes = b"") -> bytes:
    """Build a pre-RPYC2 file: one zlib stream for slot 1."""

    return zlib.compress(payload, 3) + digest


def make_script_payload(
    version: int = 5003000,
    key: str = "unlocked",
    extra: dict | None = None,
) -> bytes:
    """Build the ``(data, statements)`` pickle Ren'Py stores in a slot."""

    import pickle

    data = {"version": version, "key": key, "deferred_parse_errors": None}
    if extra:
        data.update(extra)
    return pickle.dumps((data, []), protocol=5)


def make_script_payload_with_classes(
    classes: tuple[str, ...] = ("renpy.ast.Say", "renpy.ast.Menu"),
    *,
    version: int = 5003000,
    key: str = "unlocked",
) -> bytes:
    """Build a script pickle that references ``renpy.ast.*`` classes.

    This produces the same ``GLOBAL`` opcodes a real compiled script does, so
    the class-surface report can be tested without shipping Ren'Py.
    """

    import pickle
    import sys
    import types

    module_name = "renpy.ast"
    package_name = "renpy"
    created: list[str] = []

    package = types.ModuleType(package_name)
    package.__path__ = []
    module = types.ModuleType(module_name)
    package.ast = module

    try:
        for dotted in classes:
            _, _, short = dotted.rpartition(".")
            cls = type(short, (), {"__module__": module_name, "__qualname__": short})
            setattr(module, short, cls)
            created.append(short)

        sys.modules[package_name] = package
        sys.modules[module_name] = module
        statements = [getattr(module, name)() for name in created]
        data = {"version": version, "key": key, "deferred_parse_errors": None}
        return pickle.dumps((data, statements), protocol=5)
    finally:
        sys.modules.pop(module_name, None)
        sys.modules.pop(package_name, None)


def make_system_call_payload(target: str) -> bytes:
    """Build a pickle that would run ``os.system('touch <target>')``."""

    command = f"touch {target}".encode()
    if len(command) > 255:
        raise ValueError("target path is too long for this fixture")
    return (
        b"\x80\x04"  # PROTO 4
        + b"\x8c\x02os"  # SHORT_BINUNICODE 'os'
        + b"\x8c\x06system"  # SHORT_BINUNICODE 'system'
        + b"\x93"  # STACK_GLOBAL
        + b"\x8c" + bytes([len(command)]) + command  # SHORT_BINUNICODE command
        + b"\x85"  # TUPLE1
        + b"\x52"  # REDUCE
        + b"\x2e"  # STOP
    )


# ---------------------------------------------------------------------------
# RPA archives
#
# An independent writer so the tests do not exercise the reader with the
# reader's own assumptions. Layout follows renpy/loader.py in the pinned tree.
# ---------------------------------------------------------------------------


def make_rpa(
    files: dict[str, bytes],
    *,
    version: int = 3,
    key: int = 0,
    prefix: dict[str, bytes] | None = None,
) -> bytes:
    """Build an RPA archive from ``{logical_path: bytes}``.

    ``version`` 3 writes the current header with XOR obfuscation (``key``),
    version 2 writes the older header, version 1 writes a bare zlib index.
    """

    import pickle

    prefix = prefix or {}

    if version == 1:
        # RPA-1.0: the whole file is one zlib stream holding the index, and
        # entry data follows it. Offsets are absolute, so the compressed index
        # length feeds back into the offsets. Iterate until it stabilises.
        names = sorted(files)
        offsets = {name: 0 for name in names}
        blob = b""

        for _ in range(16):
            index = {
                name: [(offsets[name], len(files[name]))] for name in names
            }
            blob = zlib.compress(pickle.dumps(index, protocol=4), 6)

            running = len(blob)
            new_offsets = {}
            for name in names:
                new_offsets[name] = running
                running += len(files[name])

            if new_offsets == offsets:
                break
            offsets = new_offsets

        return blob + b"".join(files[name] for name in names)

    if version == 3:
        header_size = 40
    elif version == 2:
        header_size = 24
    else:
        raise ValueError(f"unsupported RPA version {version}")

    body = bytearray()
    index: dict[str, list[tuple]] = {}

    for name in sorted(files):
        payload = files[name]
        start = header_size + len(body)
        body += payload
        if name in prefix:
            index[name] = [(start ^ key, len(payload) ^ key, prefix[name])]
        else:
            index[name] = [(start ^ key, len(payload) ^ key)]

    index_offset = header_size + len(body)
    index_blob = zlib.compress(pickle.dumps(index, protocol=4), 6)

    if version == 3:
        header = b"RPA-3.0 " + b"%016x" % index_offset + b" " + b"%08x" % key
        header += b"\n"
        header += b"\x00" * (header_size - len(header))
    else:
        header = b"RPA-2.0 " + b"%016x" % index_offset
        header += b"\x00" * (header_size - len(header))

    return header + bytes(body) + index_blob


def make_rpa_with_index(
    index: object,
    *,
    version: int = 3,
    key: int = 0,
    body: bytes = b"",
) -> bytes:
    """Build an archive around an arbitrary index object (for fuzz tests)."""

    import pickle

    if version == 3:
        header_size = 40
    elif version == 2:
        header_size = 24
    else:
        header_size = 0

    index_offset = header_size + len(body)
    index_blob = zlib.compress(pickle.dumps(index, protocol=4), 6)

    if version == 3:
        header = b"RPA-3.0 " + b"%016x" % index_offset + b" " + b"%08x" % key
        header += b"\n"
        header += b"\x00" * (header_size - len(header))
    elif version == 2:
        header = b"RPA-2.0 " + b"%016x" % index_offset
        header += b"\x00" * (header_size - len(header))
    else:
        header = b""

    return header + body + index_blob

