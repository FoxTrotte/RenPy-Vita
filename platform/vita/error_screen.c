/*
 * Last-resort diagnostic screen.
 *
 * This deliberately uses only the SceDisplay framebuffer and no VitaGL calls,
 * so it can report a missing libshacccg.suprx (or a failed GL init) without
 * depending on the shader compiler or the GPU driver.
 */

#include "platform/platform.h"

#include <malloc.h>
#include <stdint.h>
#include <string.h>

#include <psp2/ctrl.h>
#include <psp2/display.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2common/ctrl.h>

// stb_easy_font is vendored third-party code. Keep its warnings local so the
// project's own -Wall -Wextra output stays meaningful.
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmissing-braces"
#pragma GCC diagnostic ignored "-Wunused-function"
#include "stb_easy_font.h"
#pragma GCC diagnostic pop

#define FB_WIDTH 960
#define FB_HEIGHT 544
#define FB_PITCH 960
#define FB_BYTES (FB_WIDTH * FB_HEIGHT * 4)

static uint32_t g_fb[FB_WIDTH * FB_HEIGHT] __attribute__((aligned(256)));

static uint32_t rgb(uint8_t r, uint8_t g, uint8_t b) {
    return 0xFF000000u | ((uint32_t)b << 16) | ((uint32_t)g << 8) | (uint32_t)r;
}

static void fill_rect(int x0, int y0, int x1, int y1, uint32_t color) {
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > FB_WIDTH) x1 = FB_WIDTH;
    if (y1 > FB_HEIGHT) y1 = FB_HEIGHT;
    if (x0 >= x1 || y0 >= y1) return;
    for (int y = y0; y < y1; ++y) {
        uint32_t *row = &g_fb[y * FB_WIDTH];
        for (int x = x0; x < x1; ++x) {
            row[x] = color;
        }
    }
}

static void draw_text_scaled(int x, int y, float scale, const char *text, uint32_t color) {
    static char vertex_buffer[16384];
    int quads = stb_easy_font_print(0.0f, 0.0f, (char *)text, NULL, vertex_buffer, sizeof(vertex_buffer));
    const float *v = (const float *)vertex_buffer;

    for (int q = 0; q < quads; ++q) {
        float min_x = 1e9f, min_y = 1e9f, max_x = -1e9f, max_y = -1e9f;
        for (int i = 0; i < 4; ++i) {
            const float *p = v + (q * 4 + i) * 4;
            if (p[0] < min_x) min_x = p[0];
            if (p[1] < min_y) min_y = p[1];
            if (p[0] > max_x) max_x = p[0];
            if (p[1] > max_y) max_y = p[1];
        }
        int x0 = x + (int)(min_x * scale);
        int y0 = y + (int)(min_y * scale);
        int x1 = x + (int)(max_x * scale + 0.999f);
        int y1 = y + (int)(max_y * scale + 0.999f);
        fill_rect(x0, y0, x1, y1, color);
    }
}

static void present(void) {
    SceDisplayFrameBuf fb;
    memset(&fb, 0, sizeof(fb));
    fb.size = sizeof(fb);
    fb.base = g_fb;
    fb.pitch = FB_PITCH;
    fb.pixelformat = SCE_DISPLAY_PIXELFORMAT_A8B8G8R8;
    fb.width = FB_WIDTH;
    fb.height = FB_HEIGHT;
    sceDisplaySetFrameBuf(&fb, SCE_DISPLAY_SETBUF_NEXTFRAME);
}

void platform_show_error_screen(const char *title, const char *line1, const char *line2) {
    uint32_t bg = rgb(18, 22, 38);
    uint32_t panel = rgb(42, 48, 70);
    uint32_t white = rgb(235, 240, 255);
    uint32_t yellow = rgb(255, 210, 90);
    uint32_t grey = rgb(170, 180, 205);

    for (int i = 0; i < FB_WIDTH * FB_HEIGHT; ++i) {
        g_fb[i] = bg;
    }
    fill_rect(40, 40, FB_WIDTH - 40, FB_HEIGHT - 40, panel);
    fill_rect(40, 40, FB_WIDTH - 40, 46, yellow);

    draw_text_scaled(70, 80, 3.0f, title ? title : "RenPy-Vita error", white);
    draw_text_scaled(70, 170, 2.0f, line1 ? line1 : "", yellow);
    draw_text_scaled(70, 220, 2.0f, line2 ? line2 : "", white);

    draw_text_scaled(70, 340, 2.0f, "This screen does not require VitaGL.", grey);
    draw_text_scaled(70, 380, 2.0f, "Press START or CROSS to exit.", white);
    draw_text_scaled(70, 460, 1.5f, "See ux0:data/RenPy-Vita/log.txt for details.", grey);

    present();

    /* Keep the diagnostic visible until the user dismisses it. */
    for (;;) {
        SceCtrlData pad;
        memset(&pad, 0, sizeof(pad));
        if (sceCtrlPeekBufferPositive(0, &pad, 1) >= 0) {
            if (pad.buttons & (SCE_CTRL_START | SCE_CTRL_CROSS)) {
                break;
            }
        }
        sceKernelDelayThread(100000);
    }
}
