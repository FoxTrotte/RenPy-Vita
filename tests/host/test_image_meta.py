"""Header-only image metadata tests.

No Pillow or other decoder is required. All fixtures are synthetic and built
by ``fixtures.py`` so the tests are deterministic and run offline.
"""

from __future__ import annotations

import unittest

from fixtures import (
    make_avif,
    make_bmp,
    make_gif,
    make_jpeg,
    make_png,
    make_png_animated,
    make_png_trns,
    make_webp_vp8x,
)
from tools.asset_prep.image_meta import inspect_bytes


class PngTests(unittest.TestCase):
    def test_rgba_png_reports_alpha_and_dimensions(self) -> None:
        info = inspect_bytes(make_png(4, 3, alpha=True))
        self.assertEqual(info.format, "png")
        self.assertEqual((info.width, info.height), (4, 3))
        self.assertEqual(info.bit_depth, 8)
        self.assertTrue(info.has_alpha)
        self.assertFalse(info.is_animated)
        self.assertEqual(info.frame_count, 1)
        self.assertEqual(info.decoded_rgba_bytes, 4 * 3 * 4)

    def test_rgb_png_has_no_alpha(self) -> None:
        info = inspect_bytes(make_png(5, 2, alpha=False))
        self.assertFalse(info.has_alpha)

    def test_trns_chunk_marks_alpha(self) -> None:
        info = inspect_bytes(make_png_trns(2, 2))
        self.assertEqual(info.format, "png")
        self.assertTrue(info.has_alpha)

    def test_animated_png_frame_count(self) -> None:
        info = inspect_bytes(make_png_animated(2, 2, frames=7))
        self.assertTrue(info.is_animated)
        self.assertEqual(info.frame_count, 7)
        self.assertEqual(info.total_decoded_rgba_bytes, 2 * 2 * 4 * 7)

    def test_truncated_png_is_unknown(self) -> None:
        info = inspect_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 10)
        self.assertEqual(info.format, "unknown")


class JpegTests(unittest.TestCase):
    def test_sof0_dimensions(self) -> None:
        info = inspect_bytes(make_jpeg(640, 480, components=3))
        self.assertEqual(info.format, "jpeg")
        self.assertEqual((info.width, info.height), (640, 480))
        self.assertEqual(info.bit_depth, 8)
        self.assertFalse(info.has_alpha)
        self.assertEqual(info.decoded_rgba_bytes, 640 * 480 * 4)

    def test_grayscale_component_count_note(self) -> None:
        info = inspect_bytes(make_jpeg(16, 16, components=1))
        self.assertIn("1 component", info.notes)

    def test_sof_not_found_reports_zero(self) -> None:
        info = inspect_bytes(b"\xff\xd8\xff\xd9")
        self.assertEqual(info.format, "jpeg")
        self.assertEqual((info.width, info.height), (0, 0))
        self.assertIn("SOF", info.notes)


class GifTests(unittest.TestCase):
    def test_single_frame(self) -> None:
        info = inspect_bytes(make_gif(10, 8, frames=1))
        self.assertEqual(info.format, "gif")
        self.assertEqual((info.width, info.height), (10, 8))
        self.assertFalse(info.is_animated)
        self.assertFalse(info.has_alpha)

    def test_multi_frame_and_transparency(self) -> None:
        info = inspect_bytes(make_gif(10, 8, frames=3, transparent=True))
        self.assertTrue(info.is_animated)
        self.assertEqual(info.frame_count, 3)
        self.assertTrue(info.has_alpha)
        self.assertEqual(info.total_decoded_rgba_bytes, 10 * 8 * 4 * 3)


class WebpTests(unittest.TestCase):
    def test_vp8x_dimensions_and_alpha(self) -> None:
        info = inspect_bytes(make_webp_vp8x(320, 200, alpha=True))
        self.assertEqual(info.format, "webp")
        self.assertEqual((info.width, info.height), (320, 200))
        self.assertTrue(info.has_alpha)

    def test_animated_webp(self) -> None:
        info = inspect_bytes(make_webp_vp8x(64, 48, alpha=False, animated=True))
        self.assertTrue(info.is_animated)
        self.assertGreaterEqual(info.frame_count, 2)


class BmpTests(unittest.TestCase):
    def test_32_bit_has_alpha(self) -> None:
        info = inspect_bytes(make_bmp(7, 5, bpp=32))
        self.assertEqual(info.format, "bmp")
        self.assertEqual((info.width, info.height), (7, 5))
        self.assertTrue(info.has_alpha)

    def test_negative_height_is_absolutised(self) -> None:
        data = bytearray(make_bmp(7, 5, bpp=24))
        data[22:26] = (-5).to_bytes(4, "little", signed=True)
        info = inspect_bytes(bytes(data))
        self.assertEqual(info.height, 5)


class AvifAndUnknownTests(unittest.TestCase):
    def test_avif_recognised_without_guessing_dimensions(self) -> None:
        info = inspect_bytes(make_avif())
        self.assertEqual(info.format, "avif")
        self.assertEqual((info.width, info.height), (0, 0))
        self.assertIn("ispe", info.notes)

    def test_unknown_bytes(self) -> None:
        info = inspect_bytes(b"not an image at all")
        self.assertEqual(info.format, "unknown")
        self.assertEqual(info.decoded_rgba_bytes, 0)


if __name__ == "__main__":
    unittest.main()
