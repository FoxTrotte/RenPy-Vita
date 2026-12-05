/*
 * FreeType text for the launcher UI; see ui_font.h.
 */
#include "app/ui_font.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <ft2build.h>
#include FT_FREETYPE_H

/*
 * Glyph advances are cached per (face, size, glyph): measuring a string
 * (fitting, wrapping) then costs no FreeType call at all. Open addressing,
 * cleared when full.
 */
#define ADV_CACHE_SIZE 2048

typedef struct {
    uint32_t key; /* 0 = empty */
    float advance;
} AdvEntry;

struct UiFont {
    FT_Library lib;
    FT_Face face[2]; /* main, fallback (may be NULL) */
    unsigned char *data[2]; /* font files, kept in RAM for the faces */
    float sized_px[2];
    AdvEntry adv[ADV_CACHE_SIZE];
    int adv_used;
};

/*
 * Fonts are read into memory once. The Vita's FreeType reads font files
 * through stdio (fseek + fread for every glyph load), and each of those is
 * a memory-card access: measuring and drawing the picker's text that way
 * took seconds per screen update on hardware (TEST_REPORT 7at). The host
 * FreeType memory-maps files, which hid the cost.
 */
static int open_memory_face(UiFont *f, int which, const char *path)
{
    FILE *fp = fopen(path, "rb");
    long len;

    if (fp == NULL) {
        return -1;
    }
    if (fseek(fp, 0, SEEK_END) != 0 || (len = ftell(fp)) <= 0 || len > 32L * 1024 * 1024 ||
        fseek(fp, 0, SEEK_SET) != 0) {
        fclose(fp);
        return -1;
    }
    f->data[which] = (unsigned char *)malloc((size_t)len);
    if (f->data[which] == NULL || fread(f->data[which], 1, (size_t)len, fp) != (size_t)len) {
        fclose(fp);
        free(f->data[which]);
        f->data[which] = NULL;
        return -1;
    }
    fclose(fp);
    if (FT_New_Memory_Face(f->lib, f->data[which], (FT_Long)len, 0, &f->face[which]) != 0) {
        free(f->data[which]);
        f->data[which] = NULL;
        f->face[which] = NULL;
        return -1;
    }
    return 0;
}

UiFont *ui_font_open(const char *path, const char *fallback_path)
{
    UiFont *f = (UiFont *)calloc(1, sizeof(*f));

    if (f == NULL) {
        return NULL;
    }
    if (FT_Init_FreeType(&f->lib) != 0) {
        free(f);
        return NULL;
    }
    if (open_memory_face(f, 0, path) != 0) {
        FT_Done_FreeType(f->lib);
        free(f);
        return NULL;
    }
    if (fallback_path != NULL) {
        open_memory_face(f, 1, fallback_path); /* optional */
    }
    return f;
}

void ui_font_close(UiFont *f)
{
    int i;

    if (f == NULL) {
        return;
    }
    for (i = 0; i < 2; i++) {
        if (f->face[i] != NULL) {
            FT_Done_Face(f->face[i]);
        }
        free(f->data[i]);
    }
    FT_Done_FreeType(f->lib);
    free(f);
}

static uint32_t adv_key(int which, float px, FT_UInt glyph)
{
    uint32_t size = (uint32_t)lroundf(px * 4.0f) & 0x3FFF; /* quarter pixels */

    return 0x80000000u | ((uint32_t)which << 30) | (size << 16) | ((uint32_t)glyph & 0xFFFF);
}

static int adv_find(UiFont *f, uint32_t key, float *advance)
{
    uint32_t i = (key * 2654435761u) & (ADV_CACHE_SIZE - 1);

    while (f->adv[i].key != 0) {
        if (f->adv[i].key == key) {
            *advance = f->adv[i].advance;
            return 1;
        }
        i = (i + 1) & (ADV_CACHE_SIZE - 1);
    }
    return 0;
}

static void adv_store(UiFont *f, uint32_t key, float advance)
{
    uint32_t i;

    if (f->adv_used >= ADV_CACHE_SIZE * 3 / 4) {
        memset(f->adv, 0, sizeof(f->adv));
        f->adv_used = 0;
    }
    i = (key * 2654435761u) & (ADV_CACHE_SIZE - 1);
    while (f->adv[i].key != 0 && f->adv[i].key != key) {
        i = (i + 1) & (ADV_CACHE_SIZE - 1);
    }
    if (f->adv[i].key == 0) {
        f->adv_used++;
    }
    f->adv[i].key = key;
    f->adv[i].advance = advance;
}

/* Next code point from UTF-8; malformed bytes decode as U+FFFD, one byte. */
static uint32_t utf8_next(const char **ps)
{
    const unsigned char *s = (const unsigned char *)*ps;
    uint32_t cp;
    int n, i;

    if (s[0] < 0x80) {
        *ps += 1;
        return s[0];
    }
    if ((s[0] & 0xE0) == 0xC0) {
        cp = s[0] & 0x1F;
        n = 1;
    } else if ((s[0] & 0xF0) == 0xE0) {
        cp = s[0] & 0x0F;
        n = 2;
    } else if ((s[0] & 0xF8) == 0xF0) {
        cp = s[0] & 0x07;
        n = 3;
    } else {
        *ps += 1;
        return 0xFFFD;
    }
    for (i = 1; i <= n; i++) {
        if ((s[i] & 0xC0) != 0x80) {
            *ps += 1;
            return 0xFFFD;
        }
        cp = (cp << 6) | (s[i] & 0x3F);
    }
    *ps += n + 1;
    return cp;
}

static uint32_t to_upper(uint32_t cp)
{
    if (cp >= 'a' && cp <= 'z') {
        return cp - 32;
    }
    if (cp >= 0xE0 && cp <= 0xFE && cp != 0xF7) {
        return cp - 32;
    }
    return cp;
}

static void set_size(UiFont *f, int which, float px)
{
    if (f->sized_px[which] != px) {
        FT_Set_Char_Size(f->face[which], 0, (FT_F26Dot6)lroundf(px * 64.0f), 72, 72);
        f->sized_px[which] = px;
    }
}

/* Face index and glyph index for a code point (0 = main, 1 = fallback). */
static int find_glyph(UiFont *f, uint32_t cp, FT_UInt *glyph)
{
    *glyph = FT_Get_Char_Index(f->face[0], cp);
    if (*glyph != 0 || f->face[1] == NULL) {
        return 0;
    }
    *glyph = FT_Get_Char_Index(f->face[1], cp);
    return *glyph != 0 ? 1 : 0;
}

/* Lays out one line: calls draw for each glyph (when c != NULL) and
 * returns the advance width. */
static int layout(UiFont *f, const UiTextStyle *st, const char *s, UiCanvas *c, float x, float baseline,
                  uint32_t rgba)
{
    float pen = 0.0f;
    FT_UInt prev = 0;
    int prev_face = -1;
    int first = 1;

    set_size(f, 0, st->px);
    if (f->face[1] != NULL) {
        set_size(f, 1, st->px);
    }
    while (*s) {
        uint32_t cp = utf8_next(&s);
        FT_UInt g;
        int which;
        FT_Face face;

        if (st->uppercase) {
            cp = to_upper(cp);
        }
        which = find_glyph(f, cp, &g);
        face = f->face[which];
        if (!first) {
            pen += st->tracking;
        }
        if (prev != 0 && prev_face == which && FT_HAS_KERNING(face)) {
            FT_Vector k;
            if (FT_Get_Kerning(face, prev, g, FT_KERNING_DEFAULT, &k) == 0) {
                pen += (float)k.x / 64.0f;
            }
        }
        {
            uint32_t key = adv_key(which, st->px, g);
            float advance = 0.0f;
            int cacheable = g <= 0xFFFF;
            int cached = cacheable && adv_find(f, key, &advance);

            if (c == NULL && cached) {
                pen += advance; /* measuring: no FreeType call */
                prev = g;
                prev_face = which;
                first = 0;
                continue;
            }
            if (FT_Load_Glyph(face, g, c != NULL ? FT_LOAD_RENDER : FT_LOAD_DEFAULT) != 0) {
                prev = 0;
                continue;
            }
            if (cacheable && !cached) {
                adv_store(f, key, (float)face->glyph->advance.x / 64.0f);
            }
        }
        if (c != NULL) {
            FT_GlyphSlot slot = face->glyph;
            FT_Bitmap *bm = &slot->bitmap;
            int gx = (int)lroundf(x + pen) + slot->bitmap_left;
            int gy = (int)lroundf(baseline) - slot->bitmap_top;
            unsigned row, col;

            if (bm->pixel_mode == FT_PIXEL_MODE_GRAY) {
                for (row = 0; row < bm->rows; row++) {
                    const unsigned char *line = bm->buffer + (long)row * bm->pitch;
                    for (col = 0; col < bm->width; col++) {
                        if (line[col]) {
                            ui_canvas_blend(c, gx + (int)col, gy + (int)row, rgba, line[col] / 255.0f);
                        }
                    }
                }
            }
        }
        pen += (float)face->glyph->advance.x / 64.0f;
        prev = g;
        prev_face = which;
        first = 0;
    }
    return (int)ceilf(pen);
}

int ui_text_width(UiFont *f, const UiTextStyle *st, const char *utf8)
{
    return layout(f, st, utf8, NULL, 0.0f, 0.0f, 0);
}

float ui_text_cap_height(UiFont *f, const UiTextStyle *st)
{
    FT_UInt g;

    set_size(f, 0, st->px);
    g = FT_Get_Char_Index(f->face[0], 'H');
    if (g != 0 && FT_Load_Glyph(f->face[0], g, FT_LOAD_DEFAULT) == 0) {
        return (float)f->face[0]->glyph->metrics.horiBearingY / 64.0f;
    }
    return st->px * 0.7f;
}

int ui_draw_text(UiCanvas *c, UiFont *f, const UiTextStyle *st, float x, float baseline, const char *utf8,
                 uint32_t rgba)
{
    return layout(f, st, utf8, c, x, baseline, rgba);
}

/* Byte length of the first n code points of s. */
static size_t utf8_prefix_bytes(const char *s, int n)
{
    const char *p = s;

    while (n-- > 0 && *p) {
        utf8_next(&p);
    }
    return (size_t)(p - s);
}

static int utf8_count(const char *s)
{
    int n = 0;

    while (*s) {
        utf8_next(&s);
        n++;
    }
    return n;
}

static void copy_bytes(char *out, size_t cap, const char *src, size_t n)
{
    if (cap == 0) {
        return;
    }
    if (n >= cap) {
        n = cap - 1;
        while (n > 0 && ((unsigned char)src[n] & 0xC0) == 0x80) {
            n--;
        }
    }
    memcpy(out, src, n);
    out[n] = '\0';
}

void ui_text_fit(UiFont *f, const UiTextStyle *st, const char *utf8, int max_width, char *out, size_t cap)
{
    static const char ellipsis[] = "\xE2\x80\xA6"; /* U+2026 */
    char buf[512];
    int lo, hi, n;

    copy_bytes(out, cap, utf8, strlen(utf8));
    if (ui_text_width(f, st, out) <= max_width) {
        return;
    }
    /* Longest prefix (in code points) that fits with the ellipsis. */
    n = utf8_count(utf8);
    lo = 0;
    hi = n;
    while (lo < hi) {
        int mid = (lo + hi + 1) / 2;
        size_t b = utf8_prefix_bytes(utf8, mid);

        while (b > 0 && utf8[b - 1] == ' ') {
            b--;
        }
        copy_bytes(buf, sizeof(buf) - sizeof(ellipsis), utf8, b);
        strcat(buf, ellipsis);
        if (ui_text_width(f, st, buf) <= max_width) {
            lo = mid;
        } else {
            hi = mid - 1;
        }
    }
    {
        size_t b = utf8_prefix_bytes(utf8, lo);
        while (b > 0 && utf8[b - 1] == ' ') {
            b--;
        }
        copy_bytes(buf, sizeof(buf) - sizeof(ellipsis), utf8, b);
        strcat(buf, ellipsis);
        copy_bytes(out, cap, buf, strlen(buf));
    }
}

int ui_text_wrap(UiFont *f, const UiTextStyle *st, const char *utf8, int max_width, int max_lines, char *lines,
                 size_t line_cap)
{
    const char *p = utf8;
    int count = 0;
    char buf[512];

    while (*p == ' ') {
        p++;
    }
    while (*p && count < max_lines) {
        char *line = lines + (size_t)count * line_cap;
        size_t best = 0;
        const char *q = p;

        /* Grow word by word while the line fits. */
        for (;;) {
            const char *end = q;
            size_t len;

            while (*end == ' ') {
                end++;
            }
            while (*end && *end != ' ') {
                end++;
            }
            len = (size_t)(end - p);
            if (len >= sizeof(buf)) {
                break;
            }
            memcpy(buf, p, len);
            buf[len] = '\0';
            if (ui_text_width(f, st, buf) > max_width) {
                break;
            }
            best = len;
            q = end;
            if (*end == '\0') {
                break;
            }
        }
        if (best == 0) {
            /* A single word wider than the line: cut it with an ellipsis. */
            const char *end = p;
            while (*end && *end != ' ') {
                end++;
            }
            copy_bytes(buf, sizeof(buf), p, (size_t)(end - p));
            ui_text_fit(f, st, buf, max_width, line, line_cap);
            p = end;
        } else if (count == max_lines - 1 && p[best] != '\0') {
            ui_text_fit(f, st, p, max_width, line, line_cap);
            p += strlen(p);
        } else {
            copy_bytes(line, line_cap, p, best);
            p += best;
        }
        while (*p == ' ') {
            p++;
        }
        count++;
    }
    return count;
}
