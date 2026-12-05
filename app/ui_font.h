/*
 * Text for the launcher UI (D-040): FreeType rasterisation of UTF-8 strings
 * into a UiCanvas, with a fallback face for characters the main face lacks,
 * letter-spacing ("tracking"), optional upper-casing (the picker's style),
 * width measurement, ellipsis fitting and word wrapping.
 *
 * No shaping: the launcher shows titles, numbers and labels. Scripts that
 * need shaping (Arabic, Indic) or CJK glyphs absent from both faces render
 * as boxes or gaps; Ren'Py itself still renders the game's own text.
 */
#ifndef RENPYVITA_UI_FONT_H
#define RENPYVITA_UI_FONT_H

#include <stddef.h>
#include <stdint.h>

#include "app/ui_canvas.h"

typedef struct UiFont UiFont;

typedef struct UiTextStyle {
    float px;       /* pixel size (em) */
    float tracking; /* extra pixels after each character */
    int uppercase;  /* upper-case ASCII and Latin-1 letters */
} UiTextStyle;

/* fallback_path may be NULL. Returns NULL if the main face cannot be opened. */
UiFont *ui_font_open(const char *path, const char *fallback_path);
void ui_font_close(UiFont *font);

/* Advance width of a single line, in pixels. */
int ui_text_width(UiFont *font, const UiTextStyle *style, const char *utf8);

/* Cap height (height of "H") in pixels, for vertical centring. */
float ui_text_cap_height(UiFont *font, const UiTextStyle *style);

/* Draws one line with its baseline at y; returns the advance width. */
int ui_draw_text(UiCanvas *c, UiFont *font, const UiTextStyle *style, float x, float baseline, const char *utf8,
                 uint32_t rgba);

/* Copies utf8 into out, shortened with an ellipsis so it fits max_width. */
void ui_text_fit(UiFont *font, const UiTextStyle *style, const char *utf8, int max_width, char *out, size_t cap);

/*
 * Word-wraps utf8 into at most max_lines lines of at most max_width pixels
 * (the last line is ellipsised if text remains). Lines are written to
 * lines[i] (each line_cap bytes). Returns the number of lines.
 */
int ui_text_wrap(UiFont *font, const UiTextStyle *style, const char *utf8, int max_width, int max_lines,
                 char *lines, size_t line_cap);

#endif
