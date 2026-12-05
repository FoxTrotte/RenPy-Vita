"""Host tests for runtime/renpy/native/renpyvita_texture_half.h: half-size
premultiplied textures for games drawn at twice the Vita's resolution
(D-063, TEST_REPORT 7ce) and the full-size premultiply (D-065, 7cg)."""

import os
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include "renpyvita_texture_half.h"
/* stdin: sw sh pitch, then sh*pitch bytes; stdout: dw*dh*4 bytes (half),
 * or with argument "full" sw*sh*4 bytes from renpyvita_premultiply. */
int main(int argc, char **argv) {
    (void)argv;
    int sw, sh, pitch;
    if (scanf("%d %d %d", &sw, &sh, &pitch) != 3) return 2;
    getchar();
    unsigned char *src = malloc((size_t)sh * pitch);
    if (fread(src, 1, (size_t)sh * pitch, stdin) != (size_t)sh * pitch) return 3;
    if (argc > 1) {
        unsigned char *full = malloc((size_t)sw * sh * 4);
        renpyvita_premultiply(full, src, sw, sh, pitch);
        fwrite(full, 1, (size_t)sw * sh * 4, stdout);
        free(full);
        free(src);
        return 0;
    }
    int dw = (sw + 1) / 2, dh = (sh + 1) / 2;
    unsigned char *dst = malloc((size_t)dw * dh * 4);
    renpyvita_premultiply_half(dst, src, sw, sh, pitch, dw, dh);
    fwrite(dst, 1, (size_t)dw * dh * 4, stdout);
    free(src);
    free(dst);
    return 0;
}
"""


@unittest.skipUnless(shutil.which("cc"), "no host C compiler")
class TestTextureHalf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        src = os.path.join(cls.tmp, "h.c")
        cls.exe = os.path.join(cls.tmp, "h")
        with open(src, "w") as f:
            f.write(HARNESS)
        subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                        "-I", str(ROOT / "runtime" / "renpy" / "native"), src, "-o", cls.exe], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def half(self, pixels, w, h, pad=0):
        """pixels: list of rows of (r, g, b, a); returns rows of output tuples."""
        pitch = w * 4 + pad
        data = b"".join(bytes(c for px in row for c in px) + b"\xee" * pad for row in pixels)
        out = subprocess.run([self.exe], input=b"%d %d %d\n" % (w, h, pitch) + data,
                             capture_output=True, check=True).stdout
        dw, dh = (w + 1) // 2, (h + 1) // 2
        self.assertEqual(len(out), dw * dh * 4)
        return [[tuple(out[(y * dw + x) * 4:(y * dw + x) * 4 + 4]) for x in range(dw)] for y in range(dh)]

    def test_transparent_edge_has_no_halo(self):
        white, clear_black = (255, 255, 255, 255), (0, 0, 0, 0)
        out = self.half([[white, clear_black], [white, clear_black]], 2, 2)
        # Premultiplied 50% white (straight averaging would give 50% grey).
        self.assertEqual(out, [[(128, 128, 128, 128)]])
        red, clear_green = (255, 0, 0, 255), (0, 255, 0, 0)
        self.assertEqual(self.half([[red, clear_green]], 2, 1), [[(128, 0, 0, 128)]])

    def test_single_pixels_match_patch_0003(self):
        # k = 1 (1x1 image): round(c * a / 255), as _vita_premultiply.
        for c, a in ((200, 100), (1, 254), (255, 128), (77, 0), (13, 255)):
            t = c * a + 128
            expected = (t + (t >> 8)) >> 8
            self.assertEqual(self.half([[(c, c, c, a)]], 1, 1), [[(expected, expected, expected, a)]])

    def test_random_images_against_reference(self):
        rng = random.Random(7)
        for w, h, pad in ((5, 3, 0), (4, 4, 8), (7, 6, 4), (1, 5, 0), (9, 1, 12)):
            pixels = [[(rng.randrange(256), rng.randrange(256), rng.randrange(256), rng.choice((0, 255, rng.randrange(256))))
                       for _ in range(w)] for _ in range(h)]
            out = self.half(pixels, w, h, pad)
            for y, row in enumerate(out):
                for x, px in enumerate(row):
                    block = [pixels[yy][xx] for yy in (2 * y, 2 * y + 1) for xx in (2 * x, 2 * x + 1)
                             if yy < h and xx < w]
                    k = len(block)
                    alpha = sum(p[3] for p in block) / k
                    self.assertLessEqual(abs(px[3] - alpha), 0.5, (w, h, x, y))
                    for ch in range(3):
                        exact = sum(p[ch] * p[3] for p in block) / (255 * k)
                        self.assertLessEqual(abs(px[ch] - exact), 0.5, (w, h, x, y, ch))
                        self.assertLessEqual(px[ch], px[3])  # valid premultiplied colour

    @staticmethod
    def half_formula(block):
        """The integer formula of renpyvita_premultiply_half (patch 0004) for
        one output pixel, block = its 1, 2 or 4 source pixels."""
        k = len(block)
        sr = sum(p[0] * p[3] for p in block)
        sg = sum(p[1] * p[3] for p in block)
        sb = sum(p[2] * p[3] for p in block)
        sa = sum(p[3] for p in block)
        div = {4: 1020, 2: 510, 1: 255}[k]
        return ((sr + div // 2) // div, (sg + div // 2) // div, (sb + div // 2) // div, (sa + k // 2) // k)

    def test_block_shortcuts_match_the_formula(self):
        """D-067: opaque and transparent 2x2 blocks take a shortcut; every byte
        must still be the general formula's. Images of opaque, transparent
        and mixed blocks, odd widths and heights (partial blocks), padded rows."""
        rng = random.Random(21)
        for w, h, pad in ((8, 6, 0), (9, 7, 4), (16, 3, 0), (2, 2, 0), (5, 9, 12), (31, 17, 8)):
            pixels = []
            for y in range(h):
                row = []
                for x in range(w):
                    kind = (hash((x // 2, y // 2, w)) & 3) if rng.random() < 0.9 else rng.randrange(4)
                    if kind == 0:
                        px = (rng.randrange(256), rng.randrange(256), rng.randrange(256), 255)
                    elif kind == 1:
                        px = (rng.randrange(256), rng.randrange(256), rng.randrange(256), 0)
                    elif kind == 2:
                        px = (255, 255, 255, 255)
                    else:
                        px = (rng.randrange(256), rng.randrange(256), rng.randrange(256), rng.randrange(256))
                    row.append(px)
                pixels.append(row)
            out = self.half(pixels, w, h, pad)
            for y, row in enumerate(out):
                for x, px in enumerate(row):
                    block = [pixels[yy][xx] for yy in (2 * y, 2 * y + 1) for xx in (2 * x, 2 * x + 1)
                             if yy < h and xx < w]
                    self.assertEqual(px, self.half_formula(block), (w, h, pad, x, y, block))

    def test_opaque_block_sums_do_not_carry(self):
        # Largest lane sums (4 x 255 + 2) and lanes next to them at 0: a carry
        # between the 16-bit lanes would change a neighbouring channel.
        for px in ((255, 0, 255, 255), (0, 255, 0, 255), (255, 255, 255, 255), (1, 2, 3, 255), (254, 1, 253, 255)):
            out = self.half([[px, px], [px, px]], 2, 2)
            self.assertEqual(out, [[self.half_formula([px] * 4)]])
        mixed = [[(255, 0, 3, 255), (0, 255, 2, 255)], [(1, 1, 1, 255), (6, 0, 255, 255)]]
        self.assertEqual(self.half(mixed, 2, 2), [[self.half_formula([p for r in mixed for p in r])]])

    def full(self, pixels, w, h, pad=0):
        pitch = w * 4 + pad
        data = b"".join(bytes(c for px in row for c in px) + b"\xee" * pad for row in pixels)
        out = subprocess.run([self.exe, "full"], input=b"%d %d %d\n" % (w, h, pitch) + data,
                             capture_output=True, check=True).stdout
        self.assertEqual(len(out), w * h * 4)
        return [[tuple(out[(y * w + x) * 4:(y * w + x) * 4 + 4]) for x in range(w)] for y in range(h)]

    @staticmethod
    def patch_0003(px):
        """Patch 0003's _vita_premultiply for one pixel (the reference)."""
        r, g, b, a = px
        if a == 255:
            return (r, g, b, a)
        if a == 0:
            return (0, 0, 0, 0)

        def m(c):
            t = c * a + 128
            return (t + (t >> 8)) >> 8

        return (m(r), m(g), m(b), a)

    def test_full_size_matches_patch_0003(self):
        """renpyvita_premultiply (patch 0005, D-065): byte for byte what patch
        0003's loop gives, on runs of opaque and transparent pixels (the
        four-at-a-time paths), mixed blocks, odd widths and padded rows."""
        rng = random.Random(11)

        def pixel(kind):
            c = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
            if kind == "opaque":
                return c + (255,)
            if kind == "clear":
                return c + (0,)  # colour under alpha 0 must become 0
            return c + (rng.randrange(256),)

        for w, h, pad in ((1, 1, 0), (3, 2, 4), (4, 3, 0), (8, 2, 12), (13, 5, 4), (64, 3, 32), (31, 4, 0)):
            for mode in ("opaque", "clear", "mixed", "runs"):
                rows = []
                for _ in range(h):
                    if mode == "runs":
                        row, x = [], 0
                        while x < w:
                            kind = rng.choice(("opaque", "clear", "any"))
                            n = rng.randrange(1, 9)
                            row.extend(pixel(kind) for _ in range(min(n, w - x)))
                            x += n
                        rows.append(row)
                    else:
                        rows.append([pixel(mode if mode != "mixed" else rng.choice(("opaque", "clear", "any")))
                                     for _ in range(w)])
                out = self.full(rows, w, h, pad)
                for y in range(h):
                    for x in range(w):
                        self.assertEqual(out[y][x], self.patch_0003(rows[y][x]), (w, h, pad, mode, x, y))


if __name__ == "__main__":
    unittest.main()
