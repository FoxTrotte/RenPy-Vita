/*
 * CPU canvas for the launcher UI; see ui_canvas.h.
 *
 * Shapes are drawn from signed distance functions: coverage = clamp(0.5 -
 * distance), which gives one pixel of antialiasing on every edge at any
 * size. Only the shape's bounding box is visited.
 */
#include "app/ui_canvas.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

UiCanvas *ui_canvas_new(int w, int h)
{
    UiCanvas *c;

    if (w <= 0 || h <= 0 || w > 4096 || h > 4096) {
        return NULL;
    }
    c = (UiCanvas *)malloc(sizeof(*c));
    if (c == NULL) {
        return NULL;
    }
    c->px = (uint8_t *)calloc((size_t)w * (size_t)h, 4);
    if (c->px == NULL) {
        free(c);
        return NULL;
    }
    c->w = w;
    c->h = h;
    return c;
}

void ui_canvas_free(UiCanvas *c)
{
    if (c != NULL) {
        free(c->px);
        free(c);
    }
}

void ui_canvas_clear(UiCanvas *c, uint32_t rgba)
{
    size_t i, n = (size_t)c->w * (size_t)c->h;

    for (i = 0; i < n; i++) {
        c->px[i * 4 + 0] = (uint8_t)(rgba >> 24);
        c->px[i * 4 + 1] = (uint8_t)(rgba >> 16);
        c->px[i * 4 + 2] = (uint8_t)(rgba >> 8);
        c->px[i * 4 + 3] = (uint8_t)rgba;
    }
}

/* Source-over in straight alpha. */
static void blend_rgba(uint8_t *d, float sr, float sg, float sb, float sa)
{
    float da, oa;

    if (sa >= 0.999f || d[3] == 0) { /* opaque source, or empty destination */
        d[0] = (uint8_t)(sr + 0.5f);
        d[1] = (uint8_t)(sg + 0.5f);
        d[2] = (uint8_t)(sb + 0.5f);
        d[3] = (uint8_t)(sa * 255.0f + 0.5f);
        return;
    }
    da = d[3] / 255.0f;
    oa = sa + da * (1.0f - sa);

    if (oa <= 0.0f) {
        d[0] = d[1] = d[2] = d[3] = 0;
        return;
    }
    d[0] = (uint8_t)((sr * sa + d[0] * da * (1.0f - sa)) / oa + 0.5f);
    d[1] = (uint8_t)((sg * sa + d[1] * da * (1.0f - sa)) / oa + 0.5f);
    d[2] = (uint8_t)((sb * sa + d[2] * da * (1.0f - sa)) / oa + 0.5f);
    d[3] = (uint8_t)(oa * 255.0f + 0.5f);
}

void ui_canvas_blend(UiCanvas *c, int x, int y, uint32_t rgba, float coverage)
{
    float a;

    if (x < 0 || y < 0 || x >= c->w || y >= c->h || coverage <= 0.0f) {
        return;
    }
    if (coverage > 1.0f) {
        coverage = 1.0f;
    }
    a = (float)(rgba & 0xFFu) / 255.0f * coverage;
    if (a <= 0.0f) {
        return;
    }
    blend_rgba(&c->px[((size_t)y * (size_t)c->w + (size_t)x) * 4], (float)(rgba >> 24),
               (float)((rgba >> 16) & 0xFFu), (float)((rgba >> 8) & 0xFFu), a);
}

static float clamp01(float v)
{
    return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v);
}

static int imax(int a, int b)
{
    return a > b ? a : b;
}

static int imin(int a, int b)
{
    return a < b ? a : b;
}

/* Signed distance from (px,py) to a rounded rectangle centred at (cx,cy)
 * with half-extents (hx,hy) and corner radius r. */
static float sd_round_rect(float px, float py, float cx, float cy, float hx, float hy, float r)
{
    float qx = fabsf(px - cx) - (hx - r);
    float qy = fabsf(py - cy) - (hy - r);
    if (qx <= 0.0f || qy <= 0.0f) {
        /* Not in a corner region: the distance is axis-aligned, no sqrt. */
        return (qx > qy ? qx : qy) - r;
    }
    return sqrtf(qx * qx + qy * qy) - r;
}

void ui_fill_round_rect(UiCanvas *c, float x, float y, float w, float h, float radius, uint32_t rgba)
{
    float hx = w * 0.5f, hy = h * 0.5f;
    float cx = x + hx, cy = y + hy;
    int x0 = imax(0, (int)floorf(x) - 1), x1 = imin(c->w - 1, (int)ceilf(x + w) + 1);
    int y0 = imax(0, (int)floorf(y) - 1), y1 = imin(c->h - 1, (int)ceilf(y + h) + 1);
    int px, py;

    if (w <= 0.0f || h <= 0.0f) {
        return;
    }
    if (radius > hx) {
        radius = hx;
    }
    if (radius > hy) {
        radius = hy;
    }
    if (radius < 0.0f) {
        radius = 0.0f;
    }
    for (py = y0; py <= y1; py++) {
        for (px = x0; px <= x1; px++) {
            float d = sd_round_rect(px + 0.5f, py + 0.5f, cx, cy, hx, hy, radius);
            ui_canvas_blend(c, px, py, rgba, clamp01(0.5f - d));
        }
    }
}

void ui_fill_circle(UiCanvas *c, float cx, float cy, float r, uint32_t rgba)
{
    ui_fill_round_rect(c, cx - r, cy - r, 2.0f * r, 2.0f * r, r, rgba);
}

static float sd_segment(float px, float py, float ax, float ay, float bx, float by)
{
    float pax = px - ax, pay = py - ay, bax = bx - ax, bay = by - ay;
    float len2 = bax * bax + bay * bay;
    float t = len2 > 0.0f ? clamp01((pax * bax + pay * bay) / len2) : 0.0f;
    float dx = pax - bax * t, dy = pay - bay * t;

    return sqrtf(dx * dx + dy * dy);
}

void ui_stroke_line(UiCanvas *c, float x0, float y0, float x1, float y1, float thickness, uint32_t rgba)
{
    float r = thickness * 0.5f;
    int bx0 = imax(0, (int)floorf(fminf(x0, x1) - r) - 1), bx1 = imin(c->w - 1, (int)ceilf(fmaxf(x0, x1) + r) + 1);
    int by0 = imax(0, (int)floorf(fminf(y0, y1) - r) - 1), by1 = imin(c->h - 1, (int)ceilf(fmaxf(y0, y1) + r) + 1);
    int px, py;

    for (py = by0; py <= by1; py++) {
        for (px = bx0; px <= bx1; px++) {
            float d = sd_segment(px + 0.5f, py + 0.5f, x0, y0, x1, y1) - r;
            ui_canvas_blend(c, px, py, rgba, clamp01(0.5f - d));
        }
    }
}

void ui_fill_triangle(UiCanvas *c, float x0, float y0, float x1, float y1, float x2, float y2, uint32_t rgba)
{
    int bx0 = imax(0, (int)floorf(fminf(x0, fminf(x1, x2))) - 1);
    int bx1 = imin(c->w - 1, (int)ceilf(fmaxf(x0, fmaxf(x1, x2))) + 1);
    int by0 = imax(0, (int)floorf(fminf(y0, fminf(y1, y2))) - 1);
    int by1 = imin(c->h - 1, (int)ceilf(fmaxf(y0, fmaxf(y1, y2))) + 1);
    float area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    int px, py;

    if (fabsf(area) < 1e-6f) {
        return;
    }
    for (py = by0; py <= by1; py++) {
        for (px = bx0; px <= bx1; px++) {
            float sx = px + 0.5f, sy = py + 0.5f;
            /* Inside test by edge functions; distance to the nearest edge for AA. */
            float e0 = ((x1 - x0) * (sy - y0) - (y1 - y0) * (sx - x0)) * (area > 0 ? 1.0f : -1.0f);
            float e1 = ((x2 - x1) * (sy - y1) - (y2 - y1) * (sx - x1)) * (area > 0 ? 1.0f : -1.0f);
            float e2 = ((x0 - x2) * (sy - y2) - (y0 - y2) * (sx - x2)) * (area > 0 ? 1.0f : -1.0f);
            float d = fminf(sd_segment(sx, sy, x0, y0, x1, y1),
                            fminf(sd_segment(sx, sy, x1, y1, x2, y2), sd_segment(sx, sy, x2, y2, x0, y0)));
            float sd = (e0 >= 0 && e1 >= 0 && e2 >= 0) ? -d : d;
            ui_canvas_blend(c, px, py, rgba, clamp01(0.5f - sd));
        }
    }
}

/* Average of src over the source rectangle [fx0,fx1) x [fy0,fy1), in
 * premultiplied space so transparent pixels do not darken edges. */
static void sample_box(const uint8_t *src, int sw, int sh, float fx0, float fy0, float fx1, float fy1, float out[4])
{
    int x0 = (int)floorf(fx0), y0 = (int)floorf(fy0);
    int x1 = (int)ceilf(fx1), y1 = (int)ceilf(fy1);
    float acc[4] = {0, 0, 0, 0};
    float wsum = 0.0f;
    int x, y;

    x0 = imax(0, x0);
    y0 = imax(0, y0);
    x1 = imin(sw, imax(x1, x0 + 1));
    y1 = imin(sh, imax(y1, y0 + 1));
    for (y = y0; y < y1; y++) {
        float wy = fminf((float)y + 1.0f, fy1) - fmaxf((float)y, fy0);
        if (wy <= 0.0f) {
            wy = 1e-3f;
        }
        for (x = x0; x < x1; x++) {
            const uint8_t *p = &src[((size_t)y * (size_t)sw + (size_t)x) * 4];
            float wx = fminf((float)x + 1.0f, fx1) - fmaxf((float)x, fx0);
            float wgt, a;

            if (wx <= 0.0f) {
                wx = 1e-3f;
            }
            wgt = wx * wy;
            a = p[3] / 255.0f;
            acc[0] += p[0] * a * wgt;
            acc[1] += p[1] * a * wgt;
            acc[2] += p[2] * a * wgt;
            acc[3] += a * wgt;
            wsum += wgt;
        }
    }
    if (wsum <= 0.0f || acc[3] <= 0.0f) {
        out[0] = out[1] = out[2] = out[3] = 0.0f;
        return;
    }
    out[0] = acc[0] / acc[3];
    out[1] = acc[1] / acc[3];
    out[2] = acc[2] / acc[3];
    out[3] = acc[3] / wsum;
}

/* Bilinear sample at source coordinates (sx, sy), premultiplied. */
static void sample_bilinear(const uint8_t *src, int sw, int sh, float sx, float sy, float out[4])
{
    float fx = sx - 0.5f, fy = sy - 0.5f;
    int x0 = (int)floorf(fx), y0 = (int)floorf(fy);
    float tx = fx - (float)x0, ty = fy - (float)y0;
    float acc[4] = {0, 0, 0, 0};
    int i;

    for (i = 0; i < 4; i++) {
        int xi = imin(sw - 1, imax(0, x0 + (i & 1)));
        int yi = imin(sh - 1, imax(0, y0 + (i >> 1)));
        float w = ((i & 1) ? tx : 1.0f - tx) * ((i >> 1) ? ty : 1.0f - ty);
        const uint8_t *p = &src[((size_t)yi * (size_t)sw + (size_t)xi) * 4];
        float a = p[3] / 255.0f;

        acc[0] += p[0] * a * w;
        acc[1] += p[1] * a * w;
        acc[2] += p[2] * a * w;
        acc[3] += a * w;
    }
    if (acc[3] <= 0.0f) {
        out[0] = out[1] = out[2] = out[3] = 0.0f;
        return;
    }
    out[0] = acc[0] / acc[3];
    out[1] = acc[1] / acc[3];
    out[2] = acc[2] / acc[3];
    out[3] = acc[3];
}

void ui_blit_masked(UiCanvas *c, const uint8_t *src, int sw, int sh, float dx, float dy, float dw, float dh,
                    float radius)
{
    float scale, cw, ch, ox, oy;
    float hx = dw * 0.5f, hy = dh * 0.5f;
    int x0 = imax(0, (int)floorf(dx)), x1 = imin(c->w - 1, (int)ceilf(dx + dw));
    int y0 = imax(0, (int)floorf(dy)), y1 = imin(c->h - 1, (int)ceilf(dy + dh));
    int px, py;

    if (src == NULL || sw <= 0 || sh <= 0 || dw <= 0.0f || dh <= 0.0f) {
        return;
    }
    if (radius > hx) {
        radius = hx;
    }
    if (radius > hy) {
        radius = hy;
    }
    /* Cover: the source region that maps onto the box, centre-cropped. */
    scale = fmaxf(dw / (float)sw, dh / (float)sh);
    cw = dw / scale;
    ch = dh / scale;
    ox = ((float)sw - cw) * 0.5f;
    oy = ((float)sh - ch) * 0.5f;

    for (py = y0; py <= y1; py++) {
        for (px = x0; px <= x1; px++) {
            float cov = clamp01(0.5f - sd_round_rect(px + 0.5f, py + 0.5f, dx + hx, dy + hy, hx, hy, radius));
            float s[4];
            float u0 = ox + ((float)px - dx) / scale, v0 = oy + ((float)py - dy) / scale;

            if (cov <= 0.0f) {
                continue;
            }
            if (scale < 1.0f) {
                sample_box(src, sw, sh, u0, v0, u0 + 1.0f / scale, v0 + 1.0f / scale, s);
            } else {
                sample_bilinear(src, sw, sh, u0 + 0.5f / scale, v0 + 0.5f / scale, s);
            }
            if (s[3] > 0.0f) {
                blend_rgba(&c->px[((size_t)py * (size_t)c->w + (size_t)px) * 4], s[0], s[1], s[2], s[3] * cov);
            }
        }
    }
}
