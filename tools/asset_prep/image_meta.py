"""Read-only image metadata inspection for the host asset-prep tool.

This module intentionally does not decode pixels. It parses headers only, so it
can inventory large game folders without allocating full RGBA surfaces. The
numbers are planning estimates, not Vita allocator measurements.
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

MAX_HEADER_BYTES = 64 * 1024 * 1024
IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".avif",
}


@dataclass(frozen=True)
class ImageInfo:
    format: str
    width: int
    height: int
    bit_depth: int
    has_alpha: bool
    is_animated: bool
    frame_count: int
    decoded_rgba_bytes: int
    notes: str = ""

    @property
    def total_decoded_rgba_bytes(self) -> int:
        return self.decoded_rgba_bytes * max(1, self.frame_count)


def _u16be(data: bytes, off: int) -> int:
    return struct.unpack_from(">H", data, off)[0]


def _u32be(data: bytes, off: int) -> int:
    return struct.unpack_from(">I", data, off)[0]


def _u16le(data: bytes, off: int) -> int:
    return struct.unpack_from("<H", data, off)[0]


def _u32le(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def _rgba(width: int, height: int) -> int:
    if width <= 0 or height <= 0:
        return 0
    return width * height * 4


def _png(data: bytes) -> Optional[ImageInfo]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 33:
        return None
    if data[12:16] != b"IHDR":
        return None

    width = _u32be(data, 16)
    height = _u32be(data, 20)
    bit_depth = data[24]
    color_type = data[25]

    has_alpha = color_type in (4, 6)
    animated = False
    frame_count = 1
    has_trns = False

    off = 8
    while off + 12 <= len(data):
        length = _u32be(data, off)
        chunk_type = data[off + 4 : off + 8]
        if chunk_type == b"tRNS":
            has_trns = True
        if chunk_type == b"acTL" and length >= 8:
            animated = True
            # acTL payload: num_frames (u32) then num_plays (u32).
            frame_count = _u32be(data, off + 8)
        off += 12 + length
        if chunk_type in (b"IDAT", b"IEND"):
            break

    return ImageInfo(
        format="png",
        width=width,
        height=height,
        bit_depth=bit_depth,
        has_alpha=has_alpha or has_trns,
        is_animated=animated,
        frame_count=max(1, frame_count),
        decoded_rgba_bytes=_rgba(width, height),
    )


_SOF_MARKERS = {
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
}


def _jpeg(data: bytes) -> Optional[ImageInfo]:
    if not data.startswith(b"\xff\xd8"):
        return None

    off = 2
    while off + 4 <= len(data):
        if data[off] != 0xFF:
            off += 1
            continue
        while off < len(data) and data[off] == 0xFF:
            off += 1
        if off >= len(data):
            break
        marker = data[off]
        off += 1
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            continue
        if off + 2 > len(data):
            break
        length = _u16be(data, off)
        if length < 2 or off + length > len(data):
            break
        if marker in _SOF_MARKERS and length >= 8:
            bit_depth = data[off + 2]
            height = _u16be(data, off + 3)
            width = _u16be(data, off + 5)
            components = data[off + 7]
            return ImageInfo(
                format="jpeg",
                width=width,
                height=height,
                bit_depth=bit_depth,
                has_alpha=False,
                is_animated=False,
                frame_count=1,
                decoded_rgba_bytes=_rgba(width, height),
                notes=f"{components} component(s)",
            )
        if marker == 0xDA:
            break
        off += length

    return ImageInfo(
        format="jpeg",
        width=0,
        height=0,
        bit_depth=0,
        has_alpha=False,
        is_animated=False,
        frame_count=1,
        decoded_rgba_bytes=0,
        notes="SOF marker not found",
    )


def _gif_skip_subblocks(data: bytes, off: int) -> int:
    while off < len(data):
        length = data[off]
        off += 1
        if length == 0:
            return off
        off += length
    return off


def _gif(data: bytes) -> Optional[ImageInfo]:
    if not (data.startswith(b"GIF87a") or data.startswith(b"GIF89a")) or len(data) < 13:
        return None
    width = _u16le(data, 6)
    height = _u16le(data, 8)

    packed = data[10]
    off = 13
    if packed & 0x80:
        off += 3 * (2 ** ((packed & 0x07) + 1))

    frames = 0
    has_transparency = False
    while off < len(data):
        introducer = data[off]
        off += 1
        if introducer == 0x3B:
            break
        if introducer == 0x21 and off < len(data):
            label = data[off]
            off += 1
            if label == 0xF9 and off + 1 < len(data):
                block_size = data[off]
                if block_size >= 4 and off + 2 < len(data):
                    has_transparency = bool(data[off + 1] & 0x01)
            off = _gif_skip_subblocks(data, off)
        elif introducer == 0x2C:
            if off + 9 > len(data):
                break
            image_packed = data[off + 8]
            off += 9
            if image_packed & 0x80:
                off += 3 * (2 ** ((image_packed & 0x07) + 1))
            if off < len(data):
                off += 1  # LZW minimum code size
            off = _gif_skip_subblocks(data, off)
            frames += 1
        else:
            break

    return ImageInfo(
        format="gif",
        width=width,
        height=height,
        bit_depth=8,
        has_alpha=has_transparency,
        is_animated=frames > 1,
        frame_count=max(1, frames),
        decoded_rgba_bytes=_rgba(width, height),
    )


def _webp(data: bytes) -> Optional[ImageInfo]:
    if len(data) < 30 or not data.startswith(b"RIFF") or data[8:12] != b"WEBP":
        return None

    chunk = data[12:16]
    width = height = 0
    has_alpha = False
    animated = False
    frames = 1

    if chunk == b"VP8X" and len(data) >= 30:
        flags = data[20]
        has_alpha = bool(flags & 0x10)
        animated = bool(flags & 0x02)
        width = 1 + (data[24] | (data[25] << 8) | (data[26] << 16))
        height = 1 + (data[27] | (data[28] << 8) | (data[29] << 16))
        if animated:
            # ANIM chunk normally follows VP8X; frame count is in ANMF count.
            frames = max(2, data.count(b"ANMF"))
    elif chunk == b"VP8 " and len(data) >= 30:
        # Lossy key frame: 3-byte frame tag, then 3-byte start code.
        width = _u16le(data, 26) & 0x3FFF
        height = _u16le(data, 28) & 0x3FFF
    elif chunk == b"VP8L" and len(data) >= 25:
        bits = data[21] | (data[22] << 8) | (data[23] << 16) | (data[24] << 24)
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
        has_alpha = bool((bits >> 28) & 0x01)

    return ImageInfo(
        format="webp",
        width=width,
        height=height,
        bit_depth=8,
        has_alpha=has_alpha,
        is_animated=animated,
        frame_count=max(1, frames),
        decoded_rgba_bytes=_rgba(width, height),
    )


def _bmp(data: bytes) -> Optional[ImageInfo]:
    if len(data) < 30 or not data.startswith(b"BM"):
        return None
    width = struct.unpack_from("<i", data, 18)[0]
    height = struct.unpack_from("<i", data, 22)[0]
    bpp = _u16le(data, 28)
    return ImageInfo(
        format="bmp",
        width=abs(width),
        height=abs(height),
        bit_depth=bpp,
        has_alpha=bpp == 32,
        is_animated=False,
        frame_count=1,
        decoded_rgba_bytes=_rgba(abs(width), abs(height)),
    )


def _avif(data: bytes) -> Optional[ImageInfo]:
    if len(data) < 32 or data[4:8] != b"ftyp":
        return None
    brands = {data[8:12], data[16:20], data[20:24]}
    if not any(b in (b"avif", b"avis") for b in brands):
        return None

    # Full AVIF dimensions require parsing the ispe box. Keep this explicit:
    # do not guess dimensions or claim support before a decoder fixture exists.
    return ImageInfo(
        format="avif",
        width=0,
        height=0,
        bit_depth=0,
        has_alpha=False,
        is_animated=b"avis" in brands,
        frame_count=1,
        decoded_rgba_bytes=0,
        notes="AVIF header recognised; ispe dimensions not parsed yet",
    )


def inspect_bytes(data: bytes) -> ImageInfo:
    for parser in (_png, _jpeg, _gif, _webp, _bmp, _avif):
        info = parser(data)
        if info is not None:
            return info
    return ImageInfo(
        format="unknown",
        width=0,
        height=0,
        bit_depth=0,
        has_alpha=False,
        is_animated=False,
        frame_count=1,
        decoded_rgba_bytes=0,
        notes="unrecognised image header",
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_file(path: Path) -> tuple[ImageInfo, str, int]:
    size = path.stat().st_size
    if size > MAX_HEADER_BYTES:
        raise ValueError(f"{path} exceeds the {MAX_HEADER_BYTES} byte inspection limit")
    data = path.read_bytes()
    return inspect_bytes(data), hashlib.sha256(data).hexdigest(), size


def info_to_dict(info: ImageInfo) -> dict:
    return asdict(info)


def info_canonical_json(info: ImageInfo) -> str:
    return json.dumps(info_to_dict(info), sort_keys=True, separators=(",", ":"))
