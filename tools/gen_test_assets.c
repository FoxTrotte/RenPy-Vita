/*
 * Deterministic synthetic test assets for RenPy-Vita.
 *
 * These are not commercial game assets. They exist to exercise PNG/JPEG
 * decoding, alpha blending, UV orientation, texture sizes and layer counts.
 *
 * Build (host):
 *   cc -O2 -Ithird_party/stb tools/gen_test_assets.c -lm -o /tmp/gen_test_assets
 *   /tmp/gen_test_assets assets/generated assets/vita/sce_sys
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb_image_write.h"

static void put(uint8_t *p, int w, int x, int y, int r, int g, int b, int a) {
    uint8_t *q = p + ((size_t)y * (size_t)w + (size_t)x) * 4u;
    q[0] = (uint8_t)(r < 0 ? 0 : r > 255 ? 255 : r);
    q[1] = (uint8_t)(g < 0 ? 0 : g > 255 ? 255 : g);
    q[2] = (uint8_t)(b < 0 ? 0 : b > 255 ? 255 : b);
    q[3] = (uint8_t)(a < 0 ? 0 : a > 255 ? 255 : a);
}

static void make_background(const char *path) {
    const int w = 960, h = 544;
    uint8_t *px = malloc((size_t)w * h * 4u);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float u = (float)x / (float)(w - 1);
            float v = (float)y / (float)(h - 1);
            int r = (int)(18 + 60 * v + 30 * sinf(u * 6.0f));
            int g = (int)(34 + 80 * v + 20 * sinf(u * 4.0f + 1.0f));
            int b = (int)(70 + 110 * v + 35 * cosf(u * 5.0f));
            /* Horizon band and a few simple shapes. */
            if (v > 0.62f) {
                int ground = (int)(28 + 40 * (1.0f - v));
                r = ground + 18;
                g = ground + 24;
                b = ground + 12;
            }
            if (v > 0.58f && v < 0.62f) {
                r = 120;
                g = 100;
                b = 80;
            }
            int dx = x - 740;
            int dy = y - 120;
            if (dx * dx + dy * dy < 58 * 58) {
                r = 255;
                g = 220;
                b = 120;
            }
            put(px, w, x, y, r, g, b, 255);
        }
    }
    stbi_write_jpg(path, w, h, 4, px, 88);
    free(px);
}

static void make_photo(const char *path) {
    const int w = 512, h = 512;
    uint8_t *px = malloc((size_t)w * h * 4u);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float u = (float)x / (float)(w - 1);
            float v = (float)y / (float)(h - 1);
            int checker = (((x / 32) + (y / 32)) & 1) ? 28 : 0;
            int r = (int)(40 + 150 * u + checker);
            int g = (int)(30 + 120 * v + checker);
            int b = (int)(90 + 90 * (1.0f - u * v) + checker);
            if (x > 160 && x < 350 && y > 120 && y < 390) {
                r = 240 - y / 4;
                g = 90 + x / 5;
                b = 80;
            }
            put(px, w, x, y, r, g, b, 255);
        }
    }
    stbi_write_jpg(path, w, h, 4, px, 82);
    free(px);
}

static void make_sprite(const char *path, int opaque) {
    const int w = 256, h = 256;
    uint8_t *px = malloc((size_t)w * h * 4u);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float dx = (float)x - 127.5f;
            float dy = (float)y - 127.5f;
            float d = sqrtf(dx * dx + dy * dy);
            int a = 0;
            if (d < 104.0f) a = 255;
            else if (d < 110.0f) a = (int)(255.0f * (110.0f - d) / 6.0f);

            int r = 80, g = 170, b = 255;
            if (d < 76.0f) {
                r = 250;
                g = 190;
                b = 80;
            }
            if (d < 48.0f) {
                r = 250;
                g = 245;
                b = 230;
            }
            /* A visible cross and ring make rotation/UV mistakes obvious. */
            if ((abs(x - 128) < 4 || abs(y - 128) < 4) && d < 100.0f) {
                r = 20;
                g = 30;
                b = 60;
            }
            if (d > 92.0f && d < 98.0f) {
                r = 30;
                g = 40;
                b = 90;
            }
            if (opaque) {
                a = 255;
                if (d > 110.0f) {
                    r = 20;
                    g = 28;
                    b = 44;
                }
            }
            put(px, w, x, y, r, g, b, a);
        }
    }
    stbi_write_png(path, w, h, 4, px, w * 4);
    free(px);
}

static void make_icon(const char *path) {
    const int w = 128, h = 128;
    uint8_t *px = malloc((size_t)w * h * 4u);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float dx = (float)x - 63.5f;
            float dy = (float)y - 63.5f;
            float d = sqrtf(dx * dx + dy * dy);
            int r = 24, g = 28, b = 52, a = 255;
            if (d < 56.0f) {
                r = 40 + (int)(40 * (1.0f - d / 56.0f));
                g = 60 + (int)(100 * (1.0f - d / 56.0f));
                b = 120 + (int)(100 * (1.0f - d / 56.0f));
            }
            if (d < 34.0f) {
                r = 250;
                g = 210;
                b = 90;
            }
            if (d < 20.0f) {
                r = 30;
                g = 34;
                b = 60;
            }
            put(px, w, x, y, r, g, b, a);
        }
    }
    stbi_write_png(path, w, h, 4, px, w * 4);
    free(px);
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: %s <asset-dir> <sce_sys-dir>\n", argv[0]);
        return 2;
    }

    char path[1024];

    snprintf(path, sizeof(path), "%s/background.jpg", argv[1]);
    make_background(path);
    printf("wrote %s\n", path);

    snprintf(path, sizeof(path), "%s/photo.jpg", argv[1]);
    make_photo(path);
    printf("wrote %s\n", path);

    snprintf(path, sizeof(path), "%s/sprite.png", argv[1]);
    make_sprite(path, 0);
    printf("wrote %s\n", path);

    snprintf(path, sizeof(path), "%s/sprite_opaque.png", argv[1]);
    make_sprite(path, 1);
    printf("wrote %s\n", path);

    snprintf(path, sizeof(path), "%s/icon0.png", argv[2]);
    make_icon(path);
    printf("wrote %s\n", path);

    return 0;
}
