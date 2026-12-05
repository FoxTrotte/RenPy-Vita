"""LiveArea icon converter tests.

The Vita system installer rejects LiveArea images that are not 8-bit palette
PNGs (error 0x8010113D). These tests cover the converter that produces a
compliant icon and check that the committed icon asset stays compliant.
"""

from __future__ import annotations

import struct
import unittest
import zlib
from pathlib import Path

from tools.vita_icon import (
    LIVEAREA_LIMITS,
    PngError,
    decode_png_rgba,
    encode_indexed_png,
    main,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ICON_PATH = REPO_ROOT / "assets" / "vita" / "sce_sys" / "icon0.png"


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def make_rgba_png(width: int, height: int, pixels: bytes) -> bytes:
    """Encode a minimal, unfiltered 8-bit RGBA PNG for tests."""

    rows = bytearray()
    stride = width * 4
    for y in range(height):
        rows.append(0)
        rows += pixels[y * stride : (y + 1) * stride]

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + _chunk(b"IEND", b"")
    )


def png_header(data: bytes) -> tuple[int, int, int, int, int]:
    width, height, bit_depth, colour_type, _comp, _filt, interlace = struct.unpack(
        ">IIBBBBB", data[16:29]
    )
    return width, height, bit_depth, colour_type, interlace


class IndexedEncodingTests(unittest.TestCase):
    def test_round_trip_preserves_pixels(self) -> None:
        pixels = bytes(
            (
                255, 0, 0, 255,
                0, 255, 0, 255,
                0, 0, 255, 255,
                10, 20, 30, 255,
            )
        )
        source = make_rgba_png(2, 2, pixels)
        width, height, decoded = decode_png_rgba(source)
        self.assertEqual((width, height), (2, 2))

        png, entries = encode_indexed_png(width, height, decoded)
        self.assertEqual(entries, 4)

        out_w, out_h, out_pixels = decode_png_rgba(png)
        self.assertEqual((out_w, out_h), (2, 2))
        self.assertEqual(out_pixels, decoded)

        # Sony requires an 8-bit palette PNG with no interlacing.
        self.assertEqual(png_header(png)[1:], (2, 8, 3, 0))

    def test_palette_and_output_are_deterministic(self) -> None:
        pixels = bytes((i * 17) % 256 for i in range(4 * 4 * 4))
        first, _ = encode_indexed_png(4, 4, pixels)
        second, _ = encode_indexed_png(4, 4, pixels)
        self.assertEqual(first, second)

    def test_transparency_emits_trns(self) -> None:
        pixels = bytes(
            (
                1, 2, 3, 0,
                1, 2, 3, 255,
                4, 5, 6, 128,
                4, 5, 6, 255,
            )
        )
        png, entries = encode_indexed_png(2, 2, pixels)
        # The palette is keyed by RGBA, so the two alphas are distinct entries.
        self.assertEqual(entries, 4)

        index = png.index(b"tRNS")
        (length,) = struct.unpack(">I", png[index - 4 : index])
        self.assertEqual(png[index + 4 : index + 4 + length], bytes((0, 255, 128)))
        self.assertEqual(decode_png_rgba(png)[2], pixels)

    def test_rejects_more_than_256_colours(self) -> None:
        # 257 distinct opaque colours.
        pixels = bytearray()
        for value in range(257):
            pixels += bytes((value & 0xFF, (value >> 8) & 0xFF, 0, 255))
        with self.assertRaises(PngError):
            encode_indexed_png(257, 1, bytes(pixels))

    def test_rejects_wrong_buffer_size(self) -> None:
        with self.assertRaises(PngError):
            encode_indexed_png(2, 2, b"\x00" * 8)


class DecoderTests(unittest.TestCase):
    def test_rejects_interlaced_png(self) -> None:
        ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 1)
        data = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00"))
            + _chunk(b"IEND", b"")
        )
        with self.assertRaises(PngError):
            decode_png_rgba(data)

    def test_rejects_bad_crc(self) -> None:
        good = make_rgba_png(1, 1, b"\x01\x02\x03\x04")
        broken = bytearray(good)
        broken[29] ^= 0xFF  # corrupt the first IDAT byte
        with self.assertRaises(PngError):
            decode_png_rgba(bytes(broken))


class CommittedIconTests(unittest.TestCase):
    def test_icon_is_sony_compliant(self) -> None:
        data = ICON_PATH.read_bytes()
        width, height, bit_depth, colour_type, interlace = png_header(data)
        limit = LIVEAREA_LIMITS["icon0.png"]

        self.assertEqual((width, height), (limit[0], limit[1]))
        self.assertEqual(bit_depth, 8)
        self.assertEqual(colour_type, 3, "icon0.png must be an 8-bit palette PNG")
        self.assertEqual(interlace, 0, "icon0.png must not be interlaced")
        self.assertLessEqual(len(data), limit[2])

    def test_livearea_images_are_sony_compliant(self) -> None:
        """The owner's artwork as packed in the VPK (tools/make_vita_artwork.py)."""

        base = REPO_ROOT / "assets" / "vita" / "sce_sys"
        for rel in ("pic0.png", "livearea/contents/bg0.png", "livearea/contents/startup.png"):
            data = (base / rel).read_bytes()
            width, height, bit_depth, colour_type, interlace = png_header(data)
            limit = LIVEAREA_LIMITS[Path(rel).name]
            self.assertEqual((width, height), (limit[0], limit[1]), rel)
            self.assertEqual((bit_depth, colour_type, interlace), (8, 3, 0), rel + " must be 8-bit palette")
            self.assertLessEqual(len(data), limit[2], rel)
        template = (base / "livearea" / "contents" / "template.xml").read_text("utf-8")
        self.assertIn("<image>bg0.png</image>", template)
        self.assertIn("<startup-image>startup.png</startup-image>", template)
        self.assertIn('content-rev="2"', template)

    def test_cli_converts_the_icon_byte_for_byte(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.png"
            target = Path(tmp) / "icon0.png"
            # Re-encode the committed icon as RGBA, then convert it back.
            width, height, pixels = decode_png_rgba(ICON_PATH.read_bytes())
            source.write_bytes(make_rgba_png(width, height, pixels))

            self.assertEqual(main(["vita_icon", str(source), str(target)]), 0)
            self.assertEqual(target.read_bytes(), ICON_PATH.read_bytes())


if __name__ == "__main__":
    unittest.main()
