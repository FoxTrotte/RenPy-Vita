/*
 * Game picker screen (milestone 18, D-040): layout, drawing and input
 * handling, after the owner's mockup (docs/design/picker-mockup.jpg).
 *
 * Draws through a small backend interface (texture upload / draw / fill), so
 * the same code renders on the Vita (renderer.h) and into a CPU canvas for
 * the host preview and tests (tests/host/test_picker.py). Every text, shape
 * and icon is rasterised on the CPU (ui_canvas, ui_font) into textures that
 * are cached and drawn at integer positions.
 */
#ifndef RENPYVITA_PICKER_VIEW_H
#define RENPYVITA_PICKER_VIEW_H

#include <stdint.h>

#include "app/game_library.h"
#include "app/ui_canvas.h"

typedef struct UiBackend {
    void *ctx;
    void *(*upload)(void *ctx, const UiCanvas *canvas); /* NULL on failure */
    void (*release)(void *ctx, void *texture);
    void (*draw)(void *ctx, void *texture, int x, int y, int w, int h);
    void (*fill)(void *ctx, int x, int y, int w, int h, uint32_t rgba);
} UiBackend;

typedef struct PickerStatus {
    int hour, minute;   /* local time; hour < 0 hides the clock */
    int battery_percent; /* < 0 hides the battery */
    int charging;
} PickerStatus;

/* Buttons, as bit masks for picker_view_input. */
enum {
    PICKER_UP = 1 << 0,
    PICKER_DOWN = 1 << 1,
    PICKER_LEFT = 1 << 2,
    PICKER_RIGHT = 1 << 3,
    PICKER_CROSS = 1 << 4,
    PICKER_CIRCLE = 1 << 5,
    PICKER_TRIANGLE = 1 << 6,
    PICKER_SQUARE = 1 << 7,
    PICKER_L = 1 << 8,
    PICKER_R = 1 << 9,
    PICKER_START = 1 << 10,
    PICKER_SELECT = 1 << 11,
};

typedef enum {
    PICKER_ACTION_NONE = 0,
    PICKER_ACTION_PLAY,        /* picker_view_selected() is the game */
    PICKER_ACTION_RESCAN,
    PICKER_ACTION_DIAGNOSTICS, /* the self-test sequence */
    PICKER_ACTION_DIALOG,      /* a dialog option was chosen: picker_view_dialog_choice() */
    PICKER_ACTION_CANCEL,      /* Circle on the progress screen */
    PICKER_ACTION_CONVERT_MOVIES, /* Options > Convert movies, for the selected game */
    PICKER_ACTION_IMAGE_SIZE,  /* Options > Images: half/full size, for the selected game (D-064) */
    PICKER_ACTION_RENPY7_TEST, /* Options > Test the Ren'Py 7 engine (D-068, R7-1) */
} PickerAction;

/* Options > Images (D-064): the question before a game's images load at
 * full size (shared with tests/host/test_picker.py). */
#define PICKER_FULL_SIZE_TITLE "Load images at full size?"
#define PICKER_FULL_SIZE_BODY                                                                                         \
    "Games made for 1920x1080 or larger screens have their images loaded at half size: on the Vita's screen they "    \
    "look the same, and they need four times less memory.\n"                                                          \
    "At full size, images use four times as much memory and load more slowly. The game may stutter, stop showing "   \
    "images, or crash when memory runs out. Only images the game zooms into look sharper.\n"                          \
    "Games made for smaller screens always load images at full size."
#define PICKER_FULL_SIZE_YES "Load at full size"
#define PICKER_FULL_SIZE_NO "Keep half size"

typedef struct PickerView PickerView;

typedef struct PickerPaths {
    const char *font_heavy;    /* Montserrat ExtraBold */
    const char *font_bold;     /* Montserrat Bold */
    const char *font_fallback; /* for characters Montserrat lacks; may be NULL */
    const char *games_root;    /* shown on the empty screen */
} PickerPaths;

/* Returns NULL when a font cannot be opened. */
PickerView *picker_view_new(const UiBackend *backend, const PickerPaths *paths);
void picker_view_free(PickerView *view);

/* The view keeps pointers to games/playtime until the next call or free.
 * playtime may be NULL (all zero). Keeps the selection on the same folder
 * when it is still listed. */
void picker_view_set_games(PickerView *view, const GameEntry *games, int count, const uint64_t *playtime_seconds);

/* pressed: buttons that went down this frame; held: buttons down now.
 * now: seconds (monotonic), for held-direction repeat. */
PickerAction picker_view_input(PickerView *view, uint32_t pressed, uint32_t held, double now);

int picker_view_selected(const PickerView *view);

/* Selects entry i (clamped); for unattended runs. */
void picker_view_select(PickerView *view, int i);

void picker_view_draw(PickerView *view, const PickerStatus *status);

/* "Starting <game>" screen shown while Python and Ren'Py come up. */
void picker_view_draw_starting(PickerView *view);

/* The note under "Starting…" (default: the first start can take a minute
 * or more); renpy7.bin explains Ren'Py 7's one-time compile (R7-3). */
void picker_view_set_starting_note(PickerView *view, const char *note);
/* A warning under the note, up to three lines in the accent colour (script
 * paging, TEST_REPORT 7cw); NULL or "" for none. */
void picker_view_set_starting_warning(PickerView *view, const char *warning);

/* A question with up to 4 options over the list (movie conversion, D-059).
 * body: paragraphs separated by '\n'. picker_view_input returns
 * PICKER_ACTION_DIALOG when Cross picks an option or Circle picks the last
 * one; the dialog then stays open until replaced or closed. */
void picker_view_open_dialog(PickerView *view, const char *title, const char *body, const char *const *options,
                             int count);
int picker_view_dialog_choice(const PickerView *view);
/* A progress card (title, two lines, a bar at fraction 0..1); Circle makes
 * picker_view_input return PICKER_ACTION_CANCEL. Call again to update. */
void picker_view_show_progress(PickerView *view, const char *title, const char *line1, const char *line2,
                               double fraction);
void picker_view_close_modal(PickerView *view);

#endif
