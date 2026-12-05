"""Convert a PNG into a Sony-compliant LiveArea icon (8-bit indexed PNG).

The Vita system installer (and VitaShell, which uses it) rejects LiveArea
images that are not 8-bit palette PNGs with error 0x8010113D. Emulators do not
enforce this, so a VPK can install fine in Vita3K and still fail on hardware.

This module decodes an 8-bit non-interlaced PNG, builds an exact palette when
the image has at most 256 distinct RGBA colours, and writes a colour-type-3
PNG with no interlacing. It deliberately refuses to quantize a richer image
instead of silently degrading it; run pngquant/ImageMagick first in that case.

No third-party modules are used, so it runs on a bare host Python.
"""

from __future__ import annotations

import hashlib
import struct
import sys
import zlib
from pathlib import Path
from typing import Iterable

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Sony's documented limits for LiveArea images.
LIVEAREA_LIMITS = {
    "icon0.png": (128, 128, 128 * 1024),
    "startup.png": (280, 158, 64 * 1024),
    "bg0.png": (840, 500, 128 * 1024),
    "pic0.png": (960, 544, 256 * 1024),
    "splash.png": (960, 544, 256 * 1024),  # drawn by the app, same limits as pic0
}


class PngError(ValueError):
    """The input is not a PNG this converter can safely handle."""


def _iter_chunks(data: bytes) -> Iterable[tuple[bytes, bytes]]:
    if not data.startswith(PNG_SIGNATURE):
        raise PngError("not a PNG file (bad signature)")

    offset = len(PNG_SIGNATURE)
    while offset + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[offset : offset + 8])
        start = offset + 8
        end = start + length
        if end + 4 > len(data):
            raise PngError(f"truncated {kind!r} chunk")
        payload = data[start:end]
        (stored_crc,) = struct.unpack(">I", data[end : end + 4])
        actual_crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        if stored_crc != actual_crc:
            raise PngError(f"CRC mismatch in {kind!r} chunk")
        yield kind, payload
        offset = end + 4


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_rgba(data: bytes) -> tuple[int, int, bytes]:
    """Decode an 8-bit non-interlaced PNG to tightly packed RGBA bytes."""

    width = height = None
    colour_type = bit_depth = interlace = None
    palette = b""
    transparency = b""
    idat = bytearray()

    for kind, payload in _iter_chunks(data):
        if kind == b"IHDR":
            width, height, bit_depth, colour_type, compression, filter_method, interlace = (
                struct.unpack(">IIBBBBB", payload)
            )
            if compression != 0 or filter_method != 0:
                raise PngError("unsupported PNG compression/filter method")
            if interlace != 0:
                raise PngError("interlaced PNGs are not supported")
            if bit_depth != 8:
                raise PngError(f"only 8-bit PNGs are supported (got {bit_depth})")
        elif kind == b"PLTE":
            palette = payload
        elif kind == b"tRNS":
            transparency = payload
        elif kind == b"IDAT":
            idat += payload
        elif kind == b"IEND":
            break

    if width is None or height is None or colour_type is None:
        raise PngError("missing IHDR")

    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour_type)
    if channels is None:
        raise PngError(f"unsupported PNG colour type {colour_type}")
    if colour_type == 3 and not palette:
        raise PngError("indexed PNG without a PLTE chunk")

    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise PngError(f"corrupt IDAT stream: {exc}") from exc

    stride = width * channels
    if len(raw) != height * (stride + 1):
        raise PngError(
            f"unexpected IDAT size {len(raw)}, expected {height * (stride + 1)}"
        )

    out = bytearray(width * height * 4)
    previous = bytearray(stride)

    for row in range(height):
        base = row * (stride + 1)
        filter_type = raw[base]
        line = bytearray(raw[base + 1 : base + 1 + stride])

        if filter_type == 1:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + left) & 0xFF
        elif filter_type == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 0xFF
        elif filter_type == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                up = previous[i]
                upleft = previous[i - channels] if i >= channels else 0
                line[i] = (line[i] + _paeth(left, up, upleft)) & 0xFF
        elif filter_type != 0:
            raise PngError(f"unsupported scanline filter {filter_type}")

        for x in range(width):
            offset = (row * width + x) * 4
            if colour_type == 0:
                grey = line[x]
                out[offset : offset + 4] = bytes((grey, grey, grey, 255))
            elif colour_type == 2:
                out[offset : offset + 3] = line[x * 3 : x * 3 + 3]
                out[offset + 3] = 255
            elif colour_type == 3:
                index = line[x]
                if index * 3 + 3 > len(palette):
                    raise PngError(f"palette index {index} out of range")
                out[offset : offset + 3] = palette[index * 3 : index * 3 + 3]
                out[offset + 3] = transparency[index] if index < len(transparency) else 255
            elif colour_type == 4:
                grey, alpha = line[x * 2 : x * 2 + 2]
                out[offset : offset + 4] = bytes((grey, grey, grey, alpha))
            else:
                out[offset : offset + 4] = line[x * 4 : x * 4 + 4]

        previous = line

    return width, height, bytes(out)


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def encode_indexed_png(width: int, height: int, rgba: bytes) -> tuple[bytes, int]:
    """Encode RGBA pixels as an 8-bit indexed, non-interlaced PNG.

    Returns the PNG bytes and the number of palette entries. Raises PngError
    when the image has more than 256 distinct colours.
    """

    if len(rgba) != width * height * 4:
        raise PngError("pixel buffer does not match the dimensions")

    colours = []
    seen = {}
    for i in range(0, len(rgba), 4):
        pixel = rgba[i : i + 4]
        if pixel not in seen:
            if len(colours) == 256:
                raise PngError(
                    "image has more than 256 distinct colours; quantize it first "
                    "(for example: pngquant --force --ext .png 256 icon0.png)"
                )
            seen[pixel] = len(colours)
            colours.append(pixel)

    # Sort for a deterministic palette independent of pixel order.
    order = sorted(range(len(colours)), key=lambda index: colours[index])
    remap = {old: new for new, old in enumerate(order)}
    palette = [colours[old] for old in order]

    indices = bytearray(width * height)
    for pixel_index, i in enumerate(range(0, len(rgba), 4)):
        indices[pixel_index] = remap[seen[rgba[i : i + 4]]]

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = b"".join(pixel[:3] for pixel in palette)

    # tRNS is only meaningful when at least one palette entry is not opaque.
    alphas = bytes(pixel[3] for pixel in palette)
    chunks = [_chunk(b"IHDR", ihdr), _chunk(b"PLTE", plte)]
    if any(alpha != 255 for alpha in alphas):
        last = max(i for i, alpha in enumerate(alphas) if alpha != 255)
        chunks.append(_chunk(b"tRNS", alphas[: last + 1]))

    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter: None, keeps the encoder deterministic
        rows += indices[y * width : (y + 1) * width]
    chunks.append(_chunk(b"IDAT", zlib.compress(bytes(rows), 9)))
    chunks.append(_chunk(b"IEND", b""))

    return PNG_SIGNATURE + b"".join(chunks), len(palette)


def convert(input_path: Path, output_path: Path, expected_size: tuple[int, int]) -> dict:
    data = input_path.read_bytes()
    width, height, rgba = decode_png_rgba(data)
    if (width, height) != expected_size:
        raise PngError(
            f"{input_path} is {width}x{height}, expected {expected_size[0]}x{expected_size[1]}"
        )

    png, palette_entries = encode_indexed_png(width, height, rgba)
    output_path.write_bytes(png)
    return {
        "width": width,
        "height": height,
        "palette_entries": palette_entries,
        "bytes": len(png),
        "sha256": hashlib.sha256(png).hexdigest(),
    }


def main(argv: list[str]) -> int:
    if len(argv) < 3 or len(argv) > 4:
        print(
            "usage: python3 -m tools.vita_icon <input.png> <output.png> [WxH]",
            file=sys.stderr,
        )
        return 2

    expected = (128, 128)
    if len(argv) == 4:
        try:
            w, h = argv[3].lower().split("x")
            expected = (int(w), int(h))
        except ValueError:
            print("error: size must look like 128x128", file=sys.stderr)
            return 2

    try:
        result = convert(Path(argv[1]), Path(argv[2]), expected)
    except (OSError, PngError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    limit = LIVEAREA_LIMITS.get(Path(argv[2]).name)
    print(
        f"wrote {argv[2]}: {result['width']}x{result['height']}, "
        f"{result['palette_entries']} palette entries, {result['bytes']} bytes, "
        f"sha256 {result['sha256']}"
    )
    if limit is not None and result["bytes"] > limit[2]:
        print(
            f"error: {Path(argv[2]).name} exceeds Sony's {limit[2]}-byte limit",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
