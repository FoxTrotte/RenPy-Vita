/*
 * CPU canvas for the launcher UI (game picker, D-040): antialiased shapes,
 * scaled/masked image blits and (with ui_font) text, composited into a
 * straight-alpha RGBA buffer that becomes one renderer texture.
 *
 * Portable C with no renderer or platform dependency, so the host tests and
 * the picker preview (tests/host/test_picker.py) draw exactly what the Vita
 * draws.
 */
#ifndef RENPYVITA_UI_CANVAS_H
#define RENPYVITA_UI_CANVAS_H

#include <stdint.h>

typedef struct UiCanvas {
    int w, h;
    uint8_t *px; /* w * h * 4, RGBA, straight alpha, row-major top-down */
} UiCanvas;

/* Colours are 0xRRGGBBAA, as in renderer.h. */
#define UI_RGBA(r, g, b, a) \
    ((((uint32_t)(r) & 0xFFu) << 24) | (((uint32_t)(g) & 0xFFu) << 16) | (((uint32_t)(b) & 0xFFu) << 8) | \
     ((uint32_t)(a) & 0xFFu))
#define UI_HEX(rgb) (((uint32_t)(rgb) << 8) | 0xFFu)

/* Returns NULL on bad size (<= 0 or > 4096) or out of memory. Cleared to
 * transparent. */
UiCanvas *ui_canvas_new(int w, int h);
void ui_canvas_free(UiCanvas *c);
void ui_canvas_clear(UiCanvas *c, uint32_t rgba);

/* Source-over of one pixel with coverage 0..1 (bounds-checked). */
void ui_canvas_blend(UiCanvas *c, int x, int y, uint32_t rgba, float coverage);

/* Filled rounded rectangle (radius clamped to half the shorter side); a
 * radius of h/2 makes a pill, w == h == 2r a circle. */
void ui_fill_round_rect(UiCanvas *c, float x, float y, float w, float h, float radius, uint32_t rgba);
void ui_fill_circle(UiCanvas *c, float cx, float cy, float r, uint32_t rgba);
/* Line segment with round caps, thickness in pixels. */
void ui_stroke_line(UiCanvas *c, float x0, float y0, float x1, float y1, float thickness, uint32_t rgba);
/* Filled triangle. */
void ui_fill_triangle(UiCanvas *c, float x0, float y0, float x1, float y1, float x2, float y2, uint32_t rgba);

/*
 * Draws src (RGBA straight alpha, sw x sh) scaled to cover the dw x dh box at
 * (dx, dy) (aspect kept, centre-cropped), bilinear with box prefiltering when
 * shrinking, clipped to a rounded rectangle of the given radius (h/2 = circle).
 */
void ui_blit_masked(UiCanvas *c, const uint8_t *src, int sw, int sh, float dx, float dy, float dw, float dh,
                    float radius);

#endif
