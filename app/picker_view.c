/*
 * Game picker screen; see picker_view.h. Coordinates are the owner's mockup
 * (960x544) measured in pixels.
 */
#include "app/picker_view.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "app/exe_icon.h"
#include "app/playtime.h"
#include "app/ui_font.h"
#include "stb_image.h"

/* ---- palette and layout (mockup) ----------------------------------------- */

#define COL_BG UI_HEX(0x4F707F)
#define COL_WHITE UI_HEX(0xFFFFFF)
#define COL_INK UI_HEX(0x111111)
#define COL_PILL_ON UI_HEX(0xFAD11D)
#define COL_PILL_OFF UI_HEX(0xEFEFEF)
#define COL_PLACEHOLDER UI_HEX(0xEC7F7F)
#define COL_PLACEHOLDER_OFF UI_HEX(0xC9C9C9)
#define COL_BAR UI_HEX(0x1F1F1F)
#define COL_GLYPH_BG UI_HEX(0x646464)
#define COL_TRIANGLE UI_HEX(0x70E0B6)
#define COL_CROSS UI_HEX(0x8CEAEA)
#define COL_CIRCLE UI_HEX(0xF2716B)
#define COL_DIMMED UI_HEX(0x8A8A8A)
#define COL_OK UI_HEX(0x9BE7B4)
#define COL_BAD UI_HEX(0xFFA59C)
#define COL_WARN_TEXT UI_HEX(0xF7E3A1)
#define COL_BAD_TEXT UI_HEX(0xFFD0CA)
#define COL_HINT UI_HEX(0xD3E1E7) /* the background's hue, light: a hint, not a heading */

#define SCREEN_W 960
#define SCREEN_H 544
#define PANEL_X 66
#define PANEL_Y 77
#define PANEL_W 592
#define PANEL_H 397
#define PANEL_R 24
#define ROW_X 80
#define ROW_Y 92
#define ROW_W 565
#define ROW_H 68
#define ROW_PITCH 76
#define ROWS_VISIBLE 5
#define ROW_ICON_CX 126
#define ROW_ICON_R 27
#define ROW_TEXT_X 185
#define RIGHT_X 699
#define RIGHT_Y 78
#define BIG_ICON 214
#define BIG_ICON_R 40
#define RIGHT_W (SCREEN_W - RIGHT_X - 14)
#define BAR_Y 513
#define BAR_H (SCREEN_H - BAR_Y)
#define ICON_SOURCE_MAX 256
#define ICON_FILE_MAX (8u * 1024u * 1024u)

enum { MODE_LIST, MODE_OPTIONS, MODE_MESSAGE, MODE_DIALOG, MODE_PROGRESS };
#define DIALOG_OPTIONS_MAX 4
#define DIALOG_LINES_MAX 9
enum { OPT_RESCAN, OPT_CONVERT_MOVIES, OPT_IMAGE_SIZE, OPT_RENPY7_TEST, OPT_DIAGNOSTICS, OPT_CLOSE, OPT_COUNT };
/* OPT_IMAGE_SIZE's label shows the selected game's choice (option_label);
 * half size is the recommended one (owner, 2026-11-27). */
static const char *const k_option_labels[OPT_COUNT] = {"Rescan games", "Convert movies",
                                                       "Images: half size (Recommended)",
                                                       "Test the Ren'Py 7 engine", "Run diagnostics", "Close"};

typedef struct {
    void *tex;
    int w, h;
    int base; /* text: baseline offset from the top */
    int pad;  /* text: left padding inside the texture */
} Tex;

typedef struct {
    Tex name;
    Tex icon;
    uint8_t *src; /* decoded icon (<= ICON_SOURCE_MAX square-ish), NULL = none */
    int sw, sh;
    int see_through; /* icon has a transparent background: draw it on a tile */
    int icon_tried;
} RowCache;

struct PickerView {
    UiBackend be;
    UiFont *heavy, *bold;
    char games_root[256];

    const GameEntry *games;
    const uint64_t *playtime;
    int count;
    RowCache *rows;
    int sel, top;

    int mode, opt_sel;
    char msg_title[96], msg_body[256];
    /* MODE_DIALOG / MODE_PROGRESS (D-059) */
    char dlg_body[720];
    char dlg_opt[DIALOG_OPTIONS_MAX][56];
    int dlg_n, dlg_sel;
    char prog_line1[200], prog_line2[200];
    double prog_frac;
    int modal_rev;

    Tex title, panel, pill_on, pill_off, empty;
    Tex glyph_triangle, glyph_cross, glyph_circle;
    Tex lbl_options, lbl_play, lbl_back, lbl_select, lbl_ok, lbl_stop;
    Tex lbl_where; /* "Games should be unzipped into ..." under the list */

    Tex right;
    int right_for;
    Tex modal;
    int modal_key;
    Tex clock;
    int clock_key;
    Tex battery;
    int battery_key;
    Tex starting;
    char starting_note[320];
    char starting_warning[320];

    double repeat_at;
    float row_cap; /* cap height of the row names (fixed style) */

    /* Frame timing for the log (TEST_REPORT 7at). */
    double stat_start, stat_max, stat_sum;
    int stat_frames;
};

static void move_sel(PickerView *v, int delta);

/* ---- textures ------------------------------------------------------------ */

static void tex_release(PickerView *v, Tex *t)
{
    if (t->tex != NULL) {
        v->be.release(v->be.ctx, t->tex);
    }
    memset(t, 0, sizeof(*t));
}

/* Uploads and frees the canvas. */
static Tex tex_from_canvas(PickerView *v, UiCanvas *c)
{
    Tex t;

    memset(&t, 0, sizeof(t));
    if (c == NULL) {
        return t;
    }
    t.tex = v->be.upload(v->be.ctx, c);
    t.w = c->w;
    t.h = c->h;
    ui_canvas_free(c);
    return t;
}

static void tex_draw(PickerView *v, const Tex *t, int x, int y)
{
    if (t->tex != NULL) {
        v->be.draw(v->be.ctx, t->tex, x, y, t->w, t->h);
    }
}

/* Draws a text texture with its baseline at (x, baseline). */
static void text_draw(PickerView *v, const Tex *t, int x, int baseline)
{
    tex_draw(v, t, x - t->pad, baseline - t->base);
}

static UiTextStyle style(float px, float tracking, int upper)
{
    UiTextStyle s;

    s.px = px;
    s.tracking = tracking;
    s.uppercase = upper;
    return s;
}

/* Text width + room for overhangs; height covers accents and descenders. */
static void text_box(UiFont *f, const UiTextStyle *st, const char *s, int *w, int *h, int *base, int *pad)
{
    *pad = 2 + (int)ceilf(st->px * 0.1f);
    *w = ui_text_width(f, st, s) + 2 * *pad;
    *base = (int)ceilf(st->px * 1.1f);
    *h = *base + (int)ceilf(st->px * 0.4f);
    if (*w < 1) {
        *w = 1;
    }
}

static Tex text_tex(PickerView *v, UiFont *f, UiTextStyle st, const char *s, uint32_t rgba)
{
    int w, h, base, pad;
    UiCanvas *c;
    Tex t;

    text_box(f, &st, s, &w, &h, &base, &pad);
    c = ui_canvas_new(w, h);
    if (c != NULL) {
        ui_draw_text(c, f, &st, (float)pad, (float)base, s, rgba);
    }
    t = tex_from_canvas(v, c);
    t.base = base;
    t.pad = pad;
    return t;
}

/* Draws text into a canvas with its left edge at x (or centred on cx when
 * x < 0) and its baseline at y. */
static void canvas_text(UiCanvas *c, UiFont *f, UiTextStyle st, float x, float y, const char *s, uint32_t rgba,
                        float cx)
{
    if (x < 0.0f) {
        x = cx - (float)ui_text_width(f, &st, s) * 0.5f;
    }
    ui_draw_text(c, f, &st, x, y, s, rgba);
}

/* ---- icons --------------------------------------------------------------- */

static uint8_t *read_file_capped(const char *path, size_t cap, size_t *size)
{
    FILE *f = fopen(path, "rb");
    long len;
    uint8_t *buf;

    if (f == NULL) {
        return NULL;
    }
    if (fseek(f, 0, SEEK_END) != 0 || (len = ftell(f)) <= 0 || (unsigned long)len > cap ||
        fseek(f, 0, SEEK_SET) != 0) {
        fclose(f);
        return NULL;
    }
    buf = (uint8_t *)malloc((size_t)len);
    if (buf != NULL && fread(buf, 1, (size_t)len, f) != (size_t)len) {
        free(buf);
        buf = NULL;
    }
    fclose(f);
    *size = (size_t)len;
    return buf;
}

static int load_png_file(const char *path, uint8_t **rgba, int *w, int *h)
{
    size_t size = 0;
    uint8_t *data = read_file_capped(path, ICON_FILE_MAX, &size);
    int iw, ih, comp;
    stbi_uc *px;

    if (data == NULL) {
        return -1;
    }
    if (!stbi_info_from_memory(data, (int)size, &iw, &ih, &comp) || iw <= 0 || ih <= 0 || iw > 2048 ||
        ih > 2048) {
        free(data);
        return -1;
    }
    px = stbi_load_from_memory(data, (int)size, &iw, &ih, &comp, 4);
    free(data);
    if (px == NULL) {
        return -1;
    }
    *rgba = (uint8_t *)malloc((size_t)iw * (size_t)ih * 4);
    if (*rgba == NULL) {
        stbi_image_free(px);
        return -1;
    }
    memcpy(*rgba, px, (size_t)iw * (size_t)ih * 4);
    stbi_image_free(px);
    *w = iw;
    *h = ih;
    return 0;
}

/* The game's icon: launcher .exe first (owner's choice), then a loose
 * window icon. Downscaled to at most ICON_SOURCE_MAX. */
static void load_icon_source(RowCache *r, const GameEntry *g)
{
    uint8_t *px = NULL;
    int w = 0, h = 0;

    r->icon_tried = 1;
    if (g->exe[0] == '\0' || exe_icon_from_file(g->exe, &px, &w, &h) != 0) {
        px = NULL;
        if (g->icon[0] == '\0' || load_png_file(g->icon, &px, &w, &h) != 0) {
            px = NULL;
        }
    }
    if (px == NULL) {
        return;
    }
    if (w > ICON_SOURCE_MAX || h > ICON_SOURCE_MAX) {
        float s = (float)ICON_SOURCE_MAX / (float)(w > h ? w : h);
        int nw = (int)lroundf((float)w * s), nh = (int)lroundf((float)h * s);
        UiCanvas *c = ui_canvas_new(nw > 0 ? nw : 1, nh > 0 ? nh : 1);

        if (c == NULL) {
            free(px);
            return;
        }
        ui_blit_masked(c, px, w, h, 0, 0, (float)c->w, (float)c->h, 0);
        free(px);
        px = c->px;
        w = c->w;
        h = c->h;
        free(c); /* keep the pixels */
    }
    r->src = px;
    r->sw = w;
    r->sh = h;
    {
        size_t i, n = (size_t)w * (size_t)h, clear = 0;
        for (i = 0; i < n; i++) {
            clear += px[i * 4 + 3] < 128;
        }
        r->see_through = clear * 50 > n; /* more than 2% transparent */
    }
}

/* First character of a title, for the placeholder icon. */
static void first_char(const char *s, char *out)
{
    size_t n = 1;
    unsigned char c = (unsigned char)s[0];

    if (c >= 0xF0) {
        n = 4;
    } else if (c >= 0xE0) {
        n = 3;
    } else if (c >= 0xC0) {
        n = 2;
    }
    if (c == 0 || strlen(s) < n) {
        strcpy(out, "?");
        return;
    }
    memcpy(out, s, n);
    out[n] = '\0';
}

/* Icon (or placeholder) clipped to a rounded box of size x size. */
static void draw_icon(PickerView *v, UiCanvas *c, const RowCache *r, const GameEntry *g, float x, float y, float size,
                      float radius)
{
    if (r != NULL && r->src != NULL) {
        if (r->see_through) {
            /* Like an app icon: a light tile, the icon inset on it. */
            float inset = size * 0.12f;
            ui_fill_round_rect(c, x, y, size, size, radius, UI_HEX(0xF4F6F7));
            ui_blit_masked(c, r->src, r->sw, r->sh, x + inset, y + inset, size - 2 * inset, size - 2 * inset, 0);
        } else {
            ui_blit_masked(c, r->src, r->sw, r->sh, x, y, size, size, radius);
        }
        return;
    }
    {
        char letter[8];
        UiTextStyle st = style(size * 0.5f, 0, 1);
        float cap = ui_text_cap_height(v->heavy, &st);

        ui_fill_round_rect(c, x, y, size, size, radius,
                           g != NULL && g->status == GAME_PLAYABLE ? COL_PLACEHOLDER : COL_PLACEHOLDER_OFF);
        first_char(g != NULL && g->status != GAME_NOT_A_GAME ? g->title : "?", letter);
        canvas_text(c, v->heavy, st, -1.0f, y + size * 0.5f + cap * 0.5f, letter, COL_INK, x + size * 0.5f);
    }
}

/* ---- per-row cache --------------------------------------------------------- */

static void row_release(PickerView *v, RowCache *r)
{
    tex_release(v, &r->name);
    tex_release(v, &r->icon);
    free(r->src);
    r->src = NULL;
    r->icon_tried = 0;
}

static void rows_free(PickerView *v)
{
    int i;

    for (i = 0; v->rows != NULL && i < v->count; i++) {
        row_release(v, &v->rows[i]);
    }
    free(v->rows);
    v->rows = NULL;
}

static void row_build_name(PickerView *v, int i)
{
    const GameEntry *g = &v->games[i];
    UiTextStyle st = style(20, 1.5f, 1);
    char fitted[GAME_TEXT_MAX + 8];

    ui_text_fit(v->heavy, &st, g->title, PANEL_X + PANEL_W - 30 - ROW_TEXT_X, fitted, sizeof(fitted));
    v->rows[i].name = text_tex(v, v->heavy, st, fitted, g->status == GAME_PLAYABLE ? COL_INK : COL_DIMMED);
}

static void row_build_icon(PickerView *v, int i)
{
    int d = 2 * ROW_ICON_R;
    UiCanvas *c = ui_canvas_new(d, d);

    if (c != NULL) {
        draw_icon(v, c, &v->rows[i], &v->games[i], 0, 0, (float)d, (float)ROW_ICON_R);
    }
    v->rows[i].icon = tex_from_canvas(v, c);
}

/* ---- right column ---------------------------------------------------------- */

static void format_size(uint64_t b, char *out, size_t cap)
{
    if (b < 1024) {
        snprintf(out, cap, "%u B", (unsigned)b);
    } else if (b < 1024 * 1024) {
        snprintf(out, cap, "%u KB", (unsigned)(b / 1024));
    } else if (b < 1024ull * 1024 * 1024) {
        double mb = (double)b / (1024.0 * 1024.0);
        snprintf(out, cap, mb < 10.0 ? "%.1f MB" : "%.0f MB", mb);
    } else {
        snprintf(out, cap, "%.1f GB", (double)b / (1024.0 * 1024.0 * 1024.0));
    }
}

/* "8.3.4" from "8.3.4.24120703". */
static void short_version(const char *v, char *out, size_t cap)
{
    int dots = 0;
    size_t i;

    for (i = 0; v[i] && i + 1 < cap; i++) {
        if (v[i] == '.' && ++dots == 3) {
            break;
        }
        out[i] = v[i];
    }
    out[i] = '\0';
}

static void build_right(PickerView *v)
{
    const GameEntry *g = &v->games[v->sel];
    RowCache *r = &v->rows[v->sel];
    UiCanvas *c = ui_canvas_new(RIGHT_W, BAR_Y - RIGHT_Y - 4);
    UiTextStyle name_st = style(28, 1.0f, 1), det_st = style(13, 0.6f, 1), why_st = style(12, 0.4f, 1);
    char lines[3 * 160];
    char buf[160], ver[32], played[48];
    int n, i;
    float y;

    tex_release(v, &v->right);
    v->right_for = v->sel;
    if (c == NULL) {
        return;
    }
    draw_icon(v, c, r, g, 0, 0, BIG_ICON, BIG_ICON_R);

    /* Name: up to two lines; first baseline at 333 on screen (mockup). */
    n = ui_text_wrap(v->heavy, &name_st, g->title, RIGHT_W - 6, 2, lines, 160);
    y = 333 - RIGHT_Y;
    for (i = 0; i < n; i++) {
        ui_draw_text(c, v->heavy, &name_st, 0, y, lines + i * 160, COL_WHITE);
        y += 31;
    }
    y += 24 - 31;

    if (g->status != GAME_NOT_A_GAME) {
        format_size(g->game_bytes, buf, sizeof(buf));
        ui_draw_text(c, v->heavy, &det_st, 0, y, buf, COL_WHITE);
        y += 16;
        playtime_format(v->playtime ? v->playtime[v->sel] : 0, played, sizeof(played));
        if (v->playtime != NULL && v->playtime[v->sel] > 0) {
            snprintf(buf, sizeof(buf), "Time played: %s", played);
        } else {
            snprintf(buf, sizeof(buf), "%s", played);
        }
        ui_draw_text(c, v->heavy, &det_st, 0, y, buf, COL_WHITE);
        y += 16;
        if (g->engine_version[0]) {
            short_version(g->engine_version, ver, sizeof(ver));
            snprintf(buf, sizeof(buf), "Ren'Py %s", ver);
        } else {
            snprintf(buf, sizeof(buf), "Ren'Py version unknown");
        }
        ui_draw_text(c, v->heavy, &det_st, 0, y, buf, COL_WHITE);
        y += 16;
    }
    ui_draw_text(c, v->heavy, &det_st, 0, y,
                 g->status == GAME_PLAYABLE ? "Playable" : g->status == GAME_UNSUPPORTED ? "Not playable" : "Not a game",
                 g->status == GAME_PLAYABLE ? COL_OK : COL_BAD);
    y += 16;
    if (g->reason[0]) {
        n = ui_text_wrap(v->bold, &why_st, g->reason, RIGHT_W - 6, 3, lines, 160);
        for (i = 0; i < n; i++) {
            ui_draw_text(c, v->bold, &why_st, 0, y, lines + i * 160,
                         g->status == GAME_PLAYABLE ? COL_WARN_TEXT : COL_BAD_TEXT);
            y += 15;
        }
    }
    v->right = tex_from_canvas(v, c);
}

/* ---- static parts ---------------------------------------------------------- */

static Tex glyph(PickerView *v, int kind)
{
    UiCanvas *c = ui_canvas_new(21, 21);

    if (c == NULL) {
        return tex_from_canvas(v, c);
    }
    ui_fill_circle(c, 10.5f, 10.5f, 9.5f, COL_GLYPH_BG);
    if (kind == 0) { /* triangle */
        ui_stroke_line(c, 10.5f, 5.6f, 5.6f, 14.0f, 1.7f, COL_TRIANGLE);
        ui_stroke_line(c, 5.6f, 14.0f, 15.4f, 14.0f, 1.7f, COL_TRIANGLE);
        ui_stroke_line(c, 15.4f, 14.0f, 10.5f, 5.6f, 1.7f, COL_TRIANGLE);
    } else if (kind == 1) { /* cross */
        ui_stroke_line(c, 6.6f, 6.6f, 14.4f, 14.4f, 1.8f, COL_CROSS);
        ui_stroke_line(c, 14.4f, 6.6f, 6.6f, 14.4f, 1.8f, COL_CROSS);
    } else { /* circle */
        ui_fill_circle(c, 10.5f, 10.5f, 5.4f, COL_CIRCLE);
        ui_fill_circle(c, 10.5f, 10.5f, 3.6f, COL_GLYPH_BG);
    }
    return tex_from_canvas(v, c);
}

static Tex round_rect_tex(PickerView *v, int w, int h, float r, uint32_t rgba)
{
    UiCanvas *c = ui_canvas_new(w, h);

    if (c != NULL) {
        ui_fill_round_rect(c, 0, 0, (float)w, (float)h, r, rgba);
    }
    return tex_from_canvas(v, c);
}

static void build_empty(PickerView *v)
{
    UiCanvas *c = ui_canvas_new(PANEL_W - 40, 220);
    char path[300];
    float cx = (float)(PANEL_W - 40) * 0.5f;

    if (c == NULL) {
        return;
    }
    snprintf(path, sizeof(path), "%s/", v->games_root);
    canvas_text(c, v->heavy, style(22, 1.5f, 1), -1, 40, "No games found", COL_INK, cx);
    canvas_text(c, v->bold, style(15, 0, 0), -1, 86, "Copy each game's folder, as downloaded for PC, to:", UI_HEX(0x555555),
                cx);
    canvas_text(c, v->bold, style(16, 0, 0), -1, 116, path, COL_INK, cx);
    canvas_text(c, v->bold, style(15, 0, 0), -1, 160, "then open Options and choose Rescan games.", UI_HEX(0x555555),
                cx);
    v->empty = tex_from_canvas(v, c);
}

PickerView *picker_view_new(const UiBackend *backend, const PickerPaths *paths)
{
    PickerView *v = (PickerView *)calloc(1, sizeof(*v));

    if (v == NULL) {
        return NULL;
    }
    v->be = *backend;
    v->heavy = ui_font_open(paths->font_heavy, paths->font_fallback);
    v->bold = ui_font_open(paths->font_bold, paths->font_fallback);
    if (v->heavy == NULL || v->bold == NULL) {
        ui_font_close(v->heavy);
        ui_font_close(v->bold);
        free(v);
        return NULL;
    }
    snprintf(v->games_root, sizeof(v->games_root), "%s", paths->games_root ? paths->games_root : "");
    v->right_for = -1;
    v->modal_key = -1;
    v->clock_key = -1;
    v->battery_key = -1;

    v->title = text_tex(v, v->bold, style(27.5f, 0, 0), "RenPy-Vita", COL_WHITE);
    v->panel = round_rect_tex(v, PANEL_W, PANEL_H, PANEL_R, COL_WHITE);
    v->pill_on = round_rect_tex(v, ROW_W, ROW_H, ROW_H * 0.5f, COL_PILL_ON);
    v->pill_off = round_rect_tex(v, ROW_W, ROW_H, ROW_H * 0.5f, COL_PILL_OFF);
    v->glyph_triangle = glyph(v, 0);
    v->glyph_cross = glyph(v, 1);
    v->glyph_circle = glyph(v, 2);
    v->lbl_options = text_tex(v, v->bold, style(15, 0, 0), "Options", COL_WHITE);
    v->lbl_play = text_tex(v, v->bold, style(15, 0, 0), "Play", COL_WHITE);
    v->lbl_back = text_tex(v, v->bold, style(15, 0, 0), "Back", COL_WHITE);
    v->lbl_select = text_tex(v, v->bold, style(15, 0, 0), "Select", COL_WHITE);
    v->lbl_ok = text_tex(v, v->bold, style(15, 0, 0), "OK", COL_WHITE);
    v->lbl_stop = text_tex(v, v->bold, style(15, 0, 0), "Stop", COL_WHITE);
    {
        char where[320];

        snprintf(where, sizeof(where), "Games should be unzipped into %s.", v->games_root);
        v->lbl_where = text_tex(v, v->bold, style(14, 0, 0), where, COL_HINT);
    }
    build_empty(v);
    {
        UiTextStyle s = style(20, 1.5f, 1);
        v->row_cap = ui_text_cap_height(v->heavy, &s);
    }
    return v;
}

void picker_view_free(PickerView *v)
{
    if (v == NULL) {
        return;
    }
    rows_free(v);
    tex_release(v, &v->title);
    tex_release(v, &v->panel);
    tex_release(v, &v->pill_on);
    tex_release(v, &v->pill_off);
    tex_release(v, &v->empty);
    tex_release(v, &v->glyph_triangle);
    tex_release(v, &v->glyph_cross);
    tex_release(v, &v->glyph_circle);
    tex_release(v, &v->lbl_options);
    tex_release(v, &v->lbl_play);
    tex_release(v, &v->lbl_back);
    tex_release(v, &v->lbl_select);
    tex_release(v, &v->lbl_ok);
    tex_release(v, &v->lbl_stop);
    tex_release(v, &v->lbl_where);
    tex_release(v, &v->right);
    tex_release(v, &v->modal);
    tex_release(v, &v->clock);
    tex_release(v, &v->battery);
    tex_release(v, &v->starting);
    ui_font_close(v->heavy);
    ui_font_close(v->bold);
    free(v);
}

void picker_view_set_games(PickerView *v, const GameEntry *games, int count, const uint64_t *playtime)
{
    char keep[GAME_TEXT_MAX] = "";
    int i;

    if (v->games != NULL && v->count > 0) {
        snprintf(keep, sizeof(keep), "%s", v->games[v->sel].folder);
    }
    rows_free(v);
    tex_release(v, &v->right);
    tex_release(v, &v->modal);
    v->right_for = -1;
    v->modal_key = -1;
    v->games = games;
    v->count = count > 0 ? count : 0;
    v->playtime = playtime;
    v->rows = v->count ? (RowCache *)calloc((size_t)v->count, sizeof(RowCache)) : NULL;
    if (v->rows == NULL) {
        v->count = 0;
    }
    v->sel = 0;
    for (i = 0; i < v->count; i++) {
        if (keep[0] && strcmp(v->games[i].folder, keep) == 0) {
            v->sel = i;
        }
    }
    v->top = v->sel - ROWS_VISIBLE + 1 > 0 ? v->sel - ROWS_VISIBLE + 1 : 0;
    v->mode = MODE_LIST;
}

void picker_view_select(PickerView *v, int i)
{
    if (v->count > 0) {
        move_sel(v, i - v->sel);
    }
}

int picker_view_selected(const PickerView *v)
{
    return v->count > 0 ? v->sel : -1;
}

/* ---- input ------------------------------------------------------------------ */

static void move_sel(PickerView *v, int delta)
{
    int s = v->sel + delta;

    if (v->count == 0) {
        return;
    }
    if (s < 0) {
        s = 0;
    }
    if (s >= v->count) {
        s = v->count - 1;
    }
    v->sel = s;
    if (v->sel < v->top) {
        v->top = v->sel;
    }
    if (v->sel >= v->top + ROWS_VISIBLE) {
        v->top = v->sel - ROWS_VISIBLE + 1;
    }
}

/* Direction for this frame: pressed now, or held long enough to repeat. */
static uint32_t repeat_dirs(PickerView *v, uint32_t pressed, uint32_t held, double now)
{
    const uint32_t dirs = PICKER_UP | PICKER_DOWN | PICKER_L | PICKER_R;

    if (pressed & dirs) {
        v->repeat_at = now + 0.38;
        return pressed & dirs;
    }
    if ((held & dirs) && now >= v->repeat_at) {
        v->repeat_at = now + ((held & (PICKER_L | PICKER_R)) ? 0.18 : 0.075);
        return held & dirs;
    }
    return 0;
}

static void open_message(PickerView *v, const char *title, const char *body)
{
    snprintf(v->msg_title, sizeof(v->msg_title), "%s", title);
    snprintf(v->msg_body, sizeof(v->msg_body), "%s", body);
    if (v->msg_body[0] >= 'a' && v->msg_body[0] <= 'z') {
        v->msg_body[0] = (char)(v->msg_body[0] - 32); /* sentence case */
    }
    v->mode = MODE_MESSAGE;
    v->modal_key = -1;
}

PickerAction picker_view_input(PickerView *v, uint32_t pressed, uint32_t held, double now)
{
    uint32_t dir = repeat_dirs(v, pressed, held, now);

    if (v->mode == MODE_PROGRESS) {
        return (pressed & PICKER_CIRCLE) ? PICKER_ACTION_CANCEL : PICKER_ACTION_NONE;
    }
    if (v->mode == MODE_DIALOG) {
        if (dir & PICKER_UP) {
            v->dlg_sel = v->dlg_sel > 0 ? v->dlg_sel - 1 : 0;
        } else if (dir & PICKER_DOWN) {
            v->dlg_sel = v->dlg_sel < v->dlg_n - 1 ? v->dlg_sel + 1 : v->dlg_n - 1;
        }
        if (pressed & PICKER_CIRCLE) {
            v->dlg_sel = v->dlg_n - 1;
            return PICKER_ACTION_DIALOG;
        }
        return (pressed & PICKER_CROSS) ? PICKER_ACTION_DIALOG : PICKER_ACTION_NONE;
    }

    if (v->mode == MODE_MESSAGE) {
        if (pressed & (PICKER_CROSS | PICKER_CIRCLE)) {
            v->mode = MODE_LIST;
        }
        return PICKER_ACTION_NONE;
    }
    if (v->mode == MODE_OPTIONS) {
        if (dir & PICKER_UP) {
            v->opt_sel = v->opt_sel > 0 ? v->opt_sel - 1 : 0;
        } else if (dir & PICKER_DOWN) {
            v->opt_sel = v->opt_sel < OPT_COUNT - 1 ? v->opt_sel + 1 : OPT_COUNT - 1;
        }
        if (pressed & (PICKER_CIRCLE | PICKER_TRIANGLE)) {
            v->mode = MODE_LIST;
        } else if (pressed & PICKER_CROSS) {
            v->mode = MODE_LIST;
            if (v->opt_sel == OPT_RESCAN) {
                return PICKER_ACTION_RESCAN;
            }
            if (v->opt_sel == OPT_CONVERT_MOVIES && v->count > 0) {
                return PICKER_ACTION_CONVERT_MOVIES;
            }
            if (v->opt_sel == OPT_IMAGE_SIZE && v->count > 0) {
                return PICKER_ACTION_IMAGE_SIZE;
            }
            if (v->opt_sel == OPT_RENPY7_TEST) {
                return PICKER_ACTION_RENPY7_TEST;
            }
            if (v->opt_sel == OPT_DIAGNOSTICS) {
                return PICKER_ACTION_DIAGNOSTICS;
            }
        }
        return PICKER_ACTION_NONE;
    }

    if (dir & PICKER_UP) {
        move_sel(v, -1);
    } else if (dir & PICKER_DOWN) {
        move_sel(v, 1);
    } else if (dir & PICKER_L) {
        move_sel(v, -ROWS_VISIBLE);
    } else if (dir & PICKER_R) {
        move_sel(v, ROWS_VISIBLE);
    }
    if (pressed & PICKER_TRIANGLE) {
        v->mode = MODE_OPTIONS;
        v->opt_sel = 0;
        v->modal_key = -1;
    } else if ((pressed & PICKER_CROSS) && v->count > 0) {
        const GameEntry *g = &v->games[v->sel];

        if (g->status == GAME_PLAYABLE) {
            return PICKER_ACTION_PLAY;
        }
        open_message(v, g->status == GAME_UNSUPPORTED ? "Can't play this game" : "Not a game",
                     g->reason[0] ? g->reason : "This folder cannot be started.");
    }
    return PICKER_ACTION_NONE;
}

/* ---- modal ------------------------------------------------------------------ */

static const char *option_label(const PickerView *v, int i)
{
    if (i == OPT_IMAGE_SIZE && v->count > 0 && v->games[v->sel].full_size_images) {
        return "Images: full size";
    }
    return k_option_labels[i];
}

static void build_modal(PickerView *v)
{
    UiTextStyle title_st = style(22, 1.5f, 1), info_st = style(14, 0, 0), item_st = style(16, 1.0f, 1);
    char lines[DIALOG_LINES_MAX * 200];
    char buf[200];
    const int big = v->mode == MODE_DIALOG || v->mode == MODE_PROGRESS;
    /* Options: five pills, a little lower, so the card fits above the hints. */
    const int w = big ? 700 : 560, pad = 32, pill_h = big ? 46 : (v->mode == MODE_OPTIONS ? 44 : 50),
              pill_gap = v->mode == MODE_OPTIONS ? 8 : 10;
    int h, n, i;
    int items = v->mode == MODE_OPTIONS ? OPT_COUNT : (v->mode == MODE_DIALOG ? v->dlg_n : (v->mode == MODE_PROGRESS ? 0 : 1));
    float y = 0;
    UiCanvas *c;
    const GameEntry *g = v->count > 0 ? &v->games[v->sel] : NULL;

    /* Measure the text block first (two passes keep the layout in one place). */
    for (int pass = 0; pass < 2; pass++) {
        c = NULL;
        if (pass == 1) {
            h = (int)y + items * (pill_h + pill_gap) + 18;
            c = ui_canvas_new(w, h);
            if (c == NULL) {
                return;
            }
            ui_fill_round_rect(c, 0, 0, (float)w, (float)h, 24, COL_WHITE);
        }
        y = 50;
        if (c) {
            ui_draw_text(c, v->heavy, &title_st, pad, y, v->mode == MODE_OPTIONS ? "Options" : v->msg_title, COL_INK);
        }
        y += 34;
        if (v->mode == MODE_DIALOG) {
            /* Paragraphs separated by '\n', a small gap between them. */
            const char *para = v->dlg_body;
            int left = DIALOG_LINES_MAX;

            while (*para && left > 0) {
                size_t len = strcspn(para, "\n");

                snprintf(buf, sizeof(buf), "%.*s", (int)(len < sizeof(buf) - 1 ? len : sizeof(buf) - 1), para);
                n = ui_text_wrap(v->bold, &info_st, buf, w - 2 * pad, left, lines, 200);
                for (i = 0; i < n; i++, y += 21) {
                    if (c) {
                        ui_draw_text(c, v->bold, &info_st, pad, y, lines + i * 200, UI_HEX(0x333333));
                    }
                }
                left -= n;
                y += 14; /* a paragraph gap */
                para += len;
                if (*para == '\n') {
                    para++;
                }
            }
        } else if (v->mode == MODE_PROGRESS) {
            const float bar_w = (float)(w - 2 * pad), bar_h = 14;
            double f = v->prog_frac < 0 ? 0 : (v->prog_frac > 1 ? 1 : v->prog_frac);

            if (c) {
                ui_draw_text(c, v->bold, &info_st, pad, y, v->prog_line1, UI_HEX(0x333333));
            }
            y += 16;
            if (c) {
                ui_fill_round_rect(c, pad, y, bar_w, bar_h, bar_h * 0.5f, COL_PILL_OFF);
                if (f > 0) {
                    float fw = (float)(bar_w * f) < bar_h ? bar_h : (float)(bar_w * f);
                    ui_fill_round_rect(c, pad, y, fw, bar_h, bar_h * 0.5f, COL_PILL_ON);
                }
            }
            y += bar_h + 26;
            if (c) {
                ui_draw_text(c, v->bold, &info_st, pad, y, v->prog_line2, UI_HEX(0x555555));
            }
            y += 14;
        } else if (v->mode == MODE_MESSAGE) {
            n = ui_text_wrap(v->bold, &info_st, v->msg_body, w - 2 * pad, 2, lines, 200);
            for (i = 0; i < n; i++, y += 22) {
                if (c) {
                    ui_draw_text(c, v->bold, &info_st, pad, y, lines + i * 200, UI_HEX(0x333333));
                }
            }
        } else if (g != NULL) {
            char ver[32];
            char fitted[200];

            ui_text_fit(v->heavy, &item_st, g->title, w - 2 * pad, fitted, sizeof(fitted));
            if (c) {
                ui_draw_text(c, v->heavy, &item_st, pad, y, fitted, COL_INK);
            }
            y += 24;
            snprintf(buf, sizeof(buf), "Folder: games/%s%s", g->folder, g->nested ? "/..." : "");
            ui_text_fit(v->bold, &info_st, buf, w - 2 * pad, fitted, sizeof(fitted));
            if (c) {
                ui_draw_text(c, v->bold, &info_st, pad, y, fitted, UI_HEX(0x444444));
            }
            y += 21;
            short_version(g->engine_version, ver, sizeof(ver));
            snprintf(buf, sizeof(buf), "Ren'Py %s%s", ver[0] ? ver : "version unknown",
                     g->python_major ? (g->python_major == 3 ? " \xC2\xB7 Python 3" : " \xC2\xB7 Python 2") : "");
            if (c) {
                ui_draw_text(c, v->bold, &info_st, pad, y, buf, UI_HEX(0x444444));
            }
            y += 21;
            snprintf(buf, sizeof(buf), "%d scripts \xC2\xB7 %d archives \xC2\xB7 %d images \xC2\xB7 %d audio \xC2\xB7 %d movies",
                     g->rpyc_files + g->rpy_files, g->rpa_files, g->image_files, g->audio_files, g->video_files);
            ui_text_fit(v->bold, &info_st, buf, w - 2 * pad, fitted, sizeof(fitted));
            if (c) {
                ui_draw_text(c, v->bold, &info_st, pad, y, fitted, UI_HEX(0x444444));
            }
            y += 21;
            if (g->reason[0]) {
                snprintf(buf, sizeof(buf), "%s", g->reason);
                if (buf[0] >= 'a' && buf[0] <= 'z') {
                    buf[0] = (char)(buf[0] - 32);
                }
                n = ui_text_wrap(v->bold, &info_st, buf, w - 2 * pad, 2, lines, 200);
                for (i = 0; i < n; i++, y += 21) {
                    if (c) {
                        ui_draw_text(c, v->bold, &info_st, pad, y, lines + i * 200,
                                     g->status == GAME_PLAYABLE ? UI_HEX(0x8A5A00) : UI_HEX(0xB3261E));
                    }
                }
            }
        }
        y += 10;
        if (c) {
            for (i = 0; i < items; i++) {
                float py = y + (float)i * (pill_h + pill_gap);
                const char *label = v->mode == MODE_OPTIONS ? option_label(v, i)
                                    : (v->mode == MODE_DIALOG ? v->dlg_opt[i] : "OK");
                int on = v->mode == MODE_OPTIONS ? i == v->opt_sel : (v->mode == MODE_DIALOG ? i == v->dlg_sel : 1);
                float cap = ui_text_cap_height(v->heavy, &item_st);

                ui_fill_round_rect(c, pad, py, (float)(w - 2 * pad), pill_h, pill_h * 0.5f,
                                   on ? COL_PILL_ON : COL_PILL_OFF);
                ui_draw_text(c, v->heavy, &item_st, pad + 28, py + pill_h * 0.5f + cap * 0.5f, label, COL_INK);
            }
        }
    }
    tex_release(v, &v->modal);
    v->modal = tex_from_canvas(v, c);
}

void picker_view_open_dialog(PickerView *v, const char *title, const char *body, const char *const *options, int n)
{
    int i;

    if (n > DIALOG_OPTIONS_MAX) {
        n = DIALOG_OPTIONS_MAX;
    }
    snprintf(v->msg_title, sizeof(v->msg_title), "%s", title);
    snprintf(v->dlg_body, sizeof(v->dlg_body), "%s", body);
    for (i = 0; i < n; i++) {
        snprintf(v->dlg_opt[i], sizeof(v->dlg_opt[i]), "%s", options[i]);
    }
    v->dlg_n = n;
    v->dlg_sel = 0;
    v->mode = MODE_DIALOG;
    v->modal_key = -1;
}

int picker_view_dialog_choice(const PickerView *v)
{
    return v->dlg_sel;
}

void picker_view_show_progress(PickerView *v, const char *title, const char *line1, const char *line2, double fraction)
{
    snprintf(v->msg_title, sizeof(v->msg_title), "%s", title);
    snprintf(v->prog_line1, sizeof(v->prog_line1), "%s", line1);
    snprintf(v->prog_line2, sizeof(v->prog_line2), "%s", line2);
    v->prog_frac = fraction;
    v->mode = MODE_PROGRESS;
    v->modal_rev++;
}

void picker_view_close_modal(PickerView *v)
{
    v->mode = MODE_LIST;
    v->modal_key = -1;
}

/* ---- status bar --------------------------------------------------------------- */

static void draw_status(PickerView *v, const PickerStatus *st)
{
    int key;
    const int right = 939;

    if (st == NULL) {
        return;
    }
    key = st->hour < 0 ? -1 : st->hour * 60 + st->minute;
    if (key != v->clock_key) {
        char t[16];
        tex_release(v, &v->clock);
        if (key >= 0) {
            snprintf(t, sizeof(t), "%02d:%02d", st->hour, st->minute);
            v->clock = text_tex(v, v->bold, style(15, 0, 0), t, COL_WHITE);
        }
        v->clock_key = key;
    }
    key = st->battery_percent < 0 ? -1 : st->battery_percent * 2 + (st->charging ? 1 : 0);
    if (key != v->battery_key) {
        tex_release(v, &v->battery);
        if (key >= 0) {
            char t[16];
            int tw, th, base, pad, bw = 30;
            UiTextStyle s = style(15, 0, 0);
            UiCanvas *c;
            int pct = st->battery_percent > 100 ? 100 : st->battery_percent;
            float level;

            snprintf(t, sizeof(t), "%d%%", pct);
            text_box(v->bold, &s, t, &tw, &th, &base, &pad);
            c = ui_canvas_new(tw + 6 + bw, th);
            if (c != NULL) {
                float by = (float)base - 13.0f;
                ui_draw_text(c, v->bold, &s, (float)pad, (float)base, t, COL_WHITE);
                ui_fill_round_rect(c, (float)tw + 6, by, 26, 15, 3, UI_HEX(0x2B2B2B));
                ui_fill_round_rect(c, (float)tw + 6 + 26, by + 4.5f, 3, 6, 1, UI_HEX(0x2B2B2B));
                ui_fill_round_rect(c, (float)tw + 8, by + 2, 22, 11, 1.5f, UI_HEX(0xD8D8D8));
                level = 22.0f * (float)pct / 100.0f;
                if (level > 0.0f) {
                    /* Owner's spec: green from 50 %, orange 25-50 %, red below. */
                    ui_fill_round_rect(c, (float)tw + 8, by + 2, level, 11, 1.5f,
                                       pct >= 50 ? UI_HEX(0x4CD964) : pct >= 25 ? UI_HEX(0xF0A020) : UI_HEX(0xE5534B));
                }
                if (st->charging) {
                    float cx = (float)tw + 6 + 13;
                    ui_fill_triangle(c, cx + 1.5f, by + 1.5f, cx - 4.0f, by + 8.5f, cx + 0.5f, by + 8.5f, COL_WHITE);
                    ui_fill_triangle(c, cx - 1.5f, by + 13.5f, cx + 4.0f, by + 6.5f, cx - 0.5f, by + 6.5f, COL_WHITE);
                }
            }
            v->battery = tex_from_canvas(v, c);
            v->battery.base = base;
            v->battery.pad = pad;
        }
        v->battery_key = key;
    }
    if (v->battery.tex != NULL) {
        text_draw(v, &v->battery, right - v->battery.w + v->battery.pad, 31);
    }
    if (v->clock.tex != NULL) {
        int x = right - (v->battery.tex ? v->battery.w + 14 : 0) - (v->clock.w - 2 * v->clock.pad);
        text_draw(v, &v->clock, x, 31);
    }
}

/* Bottom bar hints, right-aligned like the mockup (last one ends at 904). */
static void draw_hints(PickerView *v)
{
    const Tex *glyphs[3];
    const Tex *labels[3];
    int n = 0, i, x = 904;

    v->be.fill(v->be.ctx, 0, BAR_Y, SCREEN_W, BAR_H, COL_BAR);
    if (v->mode == MODE_LIST) {
        glyphs[n] = &v->glyph_triangle;
        labels[n++] = &v->lbl_options;
        if (v->count > 0) {
            glyphs[n] = &v->glyph_cross;
            labels[n++] = &v->lbl_play;
        }
    } else if (v->mode == MODE_OPTIONS || v->mode == MODE_DIALOG) {
        glyphs[n] = &v->glyph_circle;
        labels[n++] = &v->lbl_back;
        glyphs[n] = &v->glyph_cross;
        labels[n++] = &v->lbl_select;
    } else if (v->mode == MODE_PROGRESS) {
        glyphs[n] = &v->glyph_circle;
        labels[n++] = &v->lbl_stop;
    } else {
        glyphs[n] = &v->glyph_cross;
        labels[n++] = &v->lbl_ok;
    }
    for (i = n - 1; i >= 0; i--) {
        int lw = labels[i]->w - 2 * labels[i]->pad;
        x -= lw;
        text_draw(v, labels[i], x, 533);
        x -= 24;
        tex_draw(v, glyphs[i], x, 518);
        x -= 21;
    }
}

/* ---- frame ---------------------------------------------------------------------- */

void picker_view_draw(PickerView *v, const PickerStatus *st)
{
    int i, loaded = 0;

    v->be.fill(v->be.ctx, 0, 0, SCREEN_W, SCREEN_H, COL_BG);
    text_draw(v, &v->title, 45, 44);
    draw_status(v, st);
    tex_draw(v, &v->panel, PANEL_X, PANEL_Y);

    /* Where games go, centred in the band between the panel and the bar. */
    text_draw(v, &v->lbl_where, PANEL_X + (PANEL_W - (v->lbl_where.w - 2 * v->lbl_where.pad)) / 2,
              PANEL_Y + PANEL_H + (BAR_Y - PANEL_Y - PANEL_H) / 2 + 5);

    if (v->count == 0) {
        tex_draw(v, &v->empty, PANEL_X + 20, PANEL_Y + 90);
    } else {
        /* Free caches far from the view; load the selected icon now and at
         * most one more per frame, so scrolling never stalls on many. */
        for (i = 0; i < v->count; i++) {
            if ((i < v->top - ROWS_VISIBLE || i >= v->top + 2 * ROWS_VISIBLE) && i != v->sel &&
                (v->rows[i].name.tex || v->rows[i].icon_tried)) {
                row_release(v, &v->rows[i]);
            }
        }
        if (!v->rows[v->sel].icon_tried) {
            load_icon_source(&v->rows[v->sel], &v->games[v->sel]);
            tex_release(v, &v->rows[v->sel].icon);
        }
        for (i = v->top; i < v->count && i < v->top + ROWS_VISIBLE; i++) {
            RowCache *r = &v->rows[i];
            int y = ROW_Y + (i - v->top) * ROW_PITCH;
            int cy = y + ROW_H / 2;

            if (!r->icon_tried && !loaded) {
                load_icon_source(r, &v->games[i]);
                tex_release(v, &r->icon);
                loaded = 1;
            }
            if (r->name.tex == NULL) {
                row_build_name(v, i);
            }
            if (r->icon.tex == NULL) {
                row_build_icon(v, i);
            }
            tex_draw(v, i == v->sel ? &v->pill_on : &v->pill_off, ROW_X, y);
            tex_draw(v, &r->icon, ROW_ICON_CX - ROW_ICON_R, cy - ROW_ICON_R);
            text_draw(v, &r->name, ROW_TEXT_X, cy + (int)lroundf(v->row_cap * 0.5f));
        }
        if (v->count > ROWS_VISIBLE) {
            int track_y = ROW_Y, track_h = ROWS_VISIBLE * ROW_PITCH - (ROW_PITCH - ROW_H);
            int thumb_h = track_h * ROWS_VISIBLE / v->count;
            int thumb_y = track_y + (track_h - thumb_h) * v->top / (v->count - ROWS_VISIBLE);

            if (thumb_h < 24) {
                thumb_h = 24;
                thumb_y = track_y + (track_h - thumb_h) * v->top / (v->count - ROWS_VISIBLE);
            }
            v->be.fill(v->be.ctx, PANEL_X + PANEL_W - 9, track_y, 4, track_h, UI_HEX(0xE4E4E4));
            v->be.fill(v->be.ctx, PANEL_X + PANEL_W - 9, thumb_y, 4, thumb_h, UI_HEX(0x9AA9B0));
        }
        if (v->right_for != v->sel) {
            build_right(v);
        }
        tex_draw(v, &v->right, RIGHT_X, RIGHT_Y);
    }

    if (v->mode != MODE_LIST) {
        int sub = v->mode == MODE_OPTIONS ? v->opt_sel
                  : (v->mode == MODE_DIALOG ? v->dlg_sel : (v->mode == MODE_PROGRESS ? v->modal_rev % 100000 : 0));
        int key = v->mode * 100000 + sub;
        v->be.fill(v->be.ctx, 0, 0, SCREEN_W, SCREEN_H, UI_RGBA(0, 0, 0, 120));
        if (key != v->modal_key || v->modal.tex == NULL) {
            build_modal(v);
            v->modal_key = key;
        }
        tex_draw(v, &v->modal, (SCREEN_W - v->modal.w) / 2, (BAR_Y - v->modal.h) / 2 + 6);
    }
    draw_hints(v);
}

void picker_view_set_starting_note(PickerView *v, const char *note)
{
    snprintf(v->starting_note, sizeof(v->starting_note), "%s", note ? note : "");
    tex_release(v, &v->starting);
}

void picker_view_set_starting_warning(PickerView *v, const char *warning)
{
    snprintf(v->starting_warning, sizeof(v->starting_warning), "%s", warning ? warning : "");
    tex_release(v, &v->starting);
}

void picker_view_draw_starting(PickerView *v)
{
    const GameEntry *g;
    RowCache *r;
    UiCanvas *c;
    char lines[2 * 160];
    int n, i;
    float y, cx = 300;
    UiTextStyle name_st = style(28, 1.0f, 1), st = style(16, 1.2f, 1), note = style(14, 0, 0);

    v->be.fill(v->be.ctx, 0, 0, SCREEN_W, SCREEN_H, COL_BG);
    if (v->count == 0) {
        return;
    }
    g = &v->games[v->sel];
    r = &v->rows[v->sel];
    if (v->starting.tex == NULL) {
        /* Taller, and higher on the screen, with a warning (7cw). */
        c = ui_canvas_new(600, v->starting_warning[0] ? 480 : 420);
        if (c != NULL) {
            if (!r->icon_tried) {
                load_icon_source(r, g);
            }
            draw_icon(v, c, r, g, cx - BIG_ICON / 2.0f, 0, BIG_ICON, BIG_ICON_R);
            n = ui_text_wrap(v->heavy, &name_st, g->title, 580, 2, lines, 160);
            y = BIG_ICON + 48;
            for (i = 0; i < n; i++, y += 32) {
                canvas_text(c, v->heavy, name_st, -1, y, lines + i * 160, COL_WHITE, cx);
            }
            canvas_text(c, v->heavy, st, -1, y + 14, "Starting\xE2\x80\xA6", COL_PILL_ON, cx);
            {
                /* Up to three lines of note (R7-3: Ren'Py 7's first start). */
                char nlines[3 * 160];
                int nn = ui_text_wrap(v->bold, &note, v->starting_note[0] ? v->starting_note
                                      : "The first start of a game can take a minute or more.", 560, 3, nlines, 160);

                for (i = 0; i < nn; i++) {
                    canvas_text(c, v->bold, note, -1, y + 44 + i * 20, nlines + i * 160, UI_HEX(0xDCE6EA), cx);
                }
                if (v->starting_warning[0]) {
                    /* Script paging's warning (TEST_REPORT 7cw), under the note. */
                    char wlines[3 * 160];
                    int nw = ui_text_wrap(v->bold, &note, v->starting_warning, 560, 3, wlines, 160);
                    float wy = y + 44 + nn * 20 + 16;

                    for (i = 0; i < nw; i++) {
                        canvas_text(c, v->bold, note, -1, wy + i * 20, wlines + i * 160, COL_PILL_ON, cx);
                    }
                }
            }
        }
        v->starting = tex_from_canvas(v, c);
    }
    tex_draw(v, &v->starting, (SCREEN_W - v->starting.w) / 2, v->starting_warning[0] ? 34 : 60);
}
