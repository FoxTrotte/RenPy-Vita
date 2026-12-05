/*
 * Half-size premultiplied RGBA textures (RenPy-Vita, native patch 0004,
 * D-063, TEST_REPORT 7ce).
 *
 * Games drawn at 1920x1080 or more on the Vita's 960x544 screen: Ren'Py's
 * image cache uploads their images at half size. Each output pixel is the
 * average of a 2x2 block (1 or 2 pixels on an odd last column/row) of the
 * straight-alpha source, averaged premultiplied:
 *   colour = round(sum(c * a) / (255 * k)),  alpha = round(sum(a) / k)
 * so a transparent pixel's colour never bleeds into an edge (no dark or
 * coloured halos), and the result is what the GPU's bilinear filter gives
 * a premultiplied texture. For k = 1 it is exactly patch 0003's
 * round(c * a / 255).
 *
 * Copied into Ren'Py's src/ (on the include path) by build_renpy_native.sh;
 * tests/host/test_texture_half.py compiles it directly.
 */
#ifndef RENPYVITA_TEXTURE_HALF_H
#define RENPYVITA_TEXTURE_HALF_H

#include <stdint.h>
#include <string.h>
#include <time.h>

/* Monotonic seconds for timing the loops below without the GIL (native
 * patch 0007, D-066): CLOCK_MONOTONIC, as CPython's perf_counter on the
 * Vita and on the PC. */
static inline double renpyvita_seconds(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

/* Full-size premultiply (native patch 0005, D-065, TEST_REPORT 7cg): the
 * result of patch 0003's byte loop, round(c * a / 255) per colour byte, but
 * opaque and fully transparent pixels are handled four at a time as words.
 * Movie frames (opaque, with a transparent 4-pixel border Ren'Py removes)
 * and opaque backgrounds then cost little more than a copy: patch 0003's
 * loop took ~56 ms per 960x540 movie frame on the device (7cf).
 * dst: w x h, tight (w * 4 bytes per row); src: pitch bytes per row. */
static inline void renpyvita_premultiply_pixel(unsigned char *d, const unsigned char *s)
{
    unsigned int a = s[3], t;

    if (a == 255) {
        memcpy(d, s, 4);
    } else if (a == 0) {
        memset(d, 0, 4);
    } else {
        t = s[0] * a + 128;
        d[0] = (unsigned char)((t + (t >> 8)) >> 8);
        t = s[1] * a + 128;
        d[1] = (unsigned char)((t + (t >> 8)) >> 8);
        t = s[2] * a + 128;
        d[2] = (unsigned char)((t + (t >> 8)) >> 8);
        d[3] = (unsigned char)a;
    }
}

static inline void renpyvita_premultiply(unsigned char *dst, const unsigned char *src, int w, int h, int pitch)
{
    int x, y;

    for (y = 0; y < h; y++) {
        const unsigned char *s = src + (size_t)y * (size_t)pitch;
        unsigned char *d = dst + (size_t)y * (size_t)w * 4;

        x = 0;
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
        /* RGBA bytes as a little-endian word: alpha is the top byte. */
        for (; x + 4 <= w; x += 4, s += 16, d += 16) {
            uint32_t p[4];

            memcpy(p, s, 16);
            if ((p[0] & p[1] & p[2] & p[3]) >= 0xFF000000u) {
                memcpy(d, p, 16);
            } else if (((p[0] | p[1] | p[2] | p[3]) >> 24) == 0) {
                memset(d, 0, 16);
            } else {
                renpyvita_premultiply_pixel(d, s);
                renpyvita_premultiply_pixel(d + 4, s + 4);
                renpyvita_premultiply_pixel(d + 8, s + 8);
                renpyvita_premultiply_pixel(d + 12, s + 12);
            }
        }
#endif
        for (; x < w; x++, s += 4, d += 4) {
            renpyvita_premultiply_pixel(d, s);
        }
    }
}

/* One output pixel of renpyvita_premultiply_half: the block at column x of
 * rows r0 and r1 (r1 NULL on an odd last row; one column on an odd last
 * column), averaged premultiplied. */
static inline void renpyvita_half_one(unsigned char *d, const unsigned char *r0, const unsigned char *r1, int x,
                                      int sw)
{
    const unsigned char *p = r0 + 8 * x;
    int two = (2 * x + 1 < sw);
    unsigned int a, sr = 0, sg = 0, sb = 0, sa = 0, k = 0;

    /* Up to four samples: (2x, 2y), (2x+1, 2y), (2x, 2y+1), (2x+1, 2y+1). */
    a = p[3]; sr += p[0] * a; sg += p[1] * a; sb += p[2] * a; sa += a; k++;
    if (two) {
        a = p[7]; sr += p[4] * a; sg += p[5] * a; sb += p[6] * a; sa += a; k++;
    }
    if (r1) {
        p = r1 + 8 * x;
        a = p[3]; sr += p[0] * a; sg += p[1] * a; sb += p[2] * a; sa += a; k++;
        if (two) {
            a = p[7]; sr += p[4] * a; sg += p[5] * a; sb += p[6] * a; sa += a; k++;
        }
    }
    if (k == 4) { /* constant divisors: the compiler turns them into multiplies */
        d[0] = (unsigned char)((sr + 510) / 1020);
        d[1] = (unsigned char)((sg + 510) / 1020);
        d[2] = (unsigned char)((sb + 510) / 1020);
        d[3] = (unsigned char)((sa + 2) / 4);
    } else if (k == 2) {
        d[0] = (unsigned char)((sr + 255) / 510);
        d[1] = (unsigned char)((sg + 255) / 510);
        d[2] = (unsigned char)((sb + 255) / 510);
        d[3] = (unsigned char)((sa + 1) / 2);
    } else {
        d[0] = (unsigned char)((sr + 127) / 255);
        d[1] = (unsigned char)((sg + 127) / 255);
        d[2] = (unsigned char)((sb + 127) / 255);
        d[3] = (unsigned char)sa;
    }
}

/* dst: dw x dh pixels, tight (dw * 4 bytes per row), dw = (sw + 1) / 2,
 * dh = (sh + 1) / 2. src: sw x sh RGBA pixels, pitch bytes per row.
 *
 * Full 2x2 blocks that are entirely opaque or entirely transparent take a
 * shortcut (D-067, TEST_REPORT 7cj): ~50-150 ms per 1920x1080 image on the
 * device went into this loop, and backgrounds, sprite margins and drawing
 * canvases are mostly such blocks. The bytes are the general formula's: for
 * an opaque block round(sum(c * 255) / 1020) = (sum(c) + 2) / 4 exactly, and
 * a transparent block is all zero. */
static inline void renpyvita_premultiply_half(unsigned char *dst, const unsigned char *src, int sw, int sh, int pitch,
                                              int dw, int dh)
{
    int x, y;

    for (y = 0; y < dh; y++) {
        const unsigned char *r0 = src + (2 * y) * pitch;
        const unsigned char *r1 = (2 * y + 1 < sh) ? r0 + pitch : (const unsigned char *)0;
        unsigned char *d = dst + y * dw * 4;

        x = 0;
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
        if (r1) {
            /* RGBA bytes as a little-endian word: R and B in the even
             * bytes, G and A in the odd ones; each 16-bit lane holds a sum
             * of four bytes (at most 1022) without carrying into the next. */
            for (; x < sw / 2; x++, d += 4) {
                uint32_t a0, a1, b0, b1;

                memcpy(&a0, r0 + 8 * x, 4);
                memcpy(&a1, r0 + 8 * x + 4, 4);
                memcpy(&b0, r1 + 8 * x, 4);
                memcpy(&b1, r1 + 8 * x + 4, 4);
                if ((a0 & a1 & b0 & b1) >= 0xFF000000u) {
                    uint32_t rb = (a0 & 0x00FF00FFu) + (a1 & 0x00FF00FFu) + (b0 & 0x00FF00FFu) +
                                  (b1 & 0x00FF00FFu) + 0x00020002u;
                    uint32_t ga = ((a0 >> 8) & 0x00FF00FFu) + ((a1 >> 8) & 0x00FF00FFu) +
                                  ((b0 >> 8) & 0x00FF00FFu) + ((b1 >> 8) & 0x00FF00FFu) + 0x00020002u;
                    uint32_t out = ((rb >> 2) & 0x00FF00FFu) | (((ga >> 2) & 0x00FF00FFu) << 8);

                    memcpy(d, &out, 4);
                } else if (((a0 | a1 | b0 | b1) >> 24) == 0) {
                    memset(d, 0, 4);
                } else {
                    renpyvita_half_one(d, r0, r1, x, sw);
                }
            }
        }
#endif
        for (; x < dw; x++, d += 4) {
            renpyvita_half_one(d, r0, r1, x, sw);
        }
    }
}

#endif
