#ifndef RENPYVITA_PLATFORM_H
#define RENPYVITA_PLATFORM_H

#include <stddef.h>
#include <stdint.h>

/*
 * Small platform boundary for the Vita application shell.
 *
 * The Ren'Py-facing runtime must not include Sce* headers. Only this module
 * and renderer/vitagl may do so.
 */

typedef struct PlatformInput {
    int quit;
    int toggle_debug;
    int next_scene;
    int previous_scene;
    int reset_sprite;
    int toggle_animation;
    int toggle_texture;
    int toggle_large_texture;

    /* -1.0 .. 1.0, already dead-zoned. */
    float move_x;
    float move_y;

    /* -1.0 .. 1.0, from L/R and Square/Circle. */
    float scale_delta;
    float opacity_delta;

    /* Raw buttons (PLATFORM_BUTTON_*); the left stick also sets the
     * directions when pushed past half way. */
    uint32_t buttons;
} PlatformInput;

enum {
    PLATFORM_BUTTON_UP = 1 << 0,
    PLATFORM_BUTTON_DOWN = 1 << 1,
    PLATFORM_BUTTON_LEFT = 1 << 2,
    PLATFORM_BUTTON_RIGHT = 1 << 3,
    PLATFORM_BUTTON_CROSS = 1 << 4,
    PLATFORM_BUTTON_CIRCLE = 1 << 5,
    PLATFORM_BUTTON_TRIANGLE = 1 << 6,
    PLATFORM_BUTTON_SQUARE = 1 << 7,
    PLATFORM_BUTTON_L = 1 << 8,
    PLATFORM_BUTTON_R = 1 << 9,
    PLATFORM_BUTTON_START = 1 << 10,
    PLATFORM_BUTTON_SELECT = 1 << 11,
};

typedef struct PlatformMemoryInfo {
    int available;
    int size;
    uint32_t user_free;
    uint32_t cdram_free;
    uint32_t phycont_free;
} PlatformMemoryInfo;

typedef struct PlatformBuildInfo {
    const char *app_name;
    const char *app_version;
    const char *title_id;
    const char *sdk_version;
    const char *toolchain;
} PlatformBuildInfo;

int platform_init(void);
void platform_shutdown(void);

/* Monotonic seconds since process start. */
double platform_time_seconds(void);

void platform_log(const char *fmt, ...);
void platform_log_flush(void);

void platform_poll_input(PlatformInput *input);

int platform_read_file(const char *path, void **data, size_t *size);
void platform_free_file(void *data);
int platform_file_exists(const char *path);

void platform_get_memory_info(PlatformMemoryInfo *info);

/* Local wall-clock time; 0 on success. */
int platform_local_time(int *hour, int *minute);

/* Battery charge 0..100 and charging flag; 0 on success, -1 when unknown
 * (e.g. a PS TV without a battery). */
int platform_battery(int *percent, int *charging);
const PlatformBuildInfo *platform_build_info(void);

/* Returns the path of a usable libshacccg.suprx, or NULL. */
const char *platform_check_shader_compiler(void);

/* Last-resort software framebuffer diagnostic. Never requires VitaGL. */
void platform_show_error_screen(const char *title, const char *line1, const char *line2);

void platform_exit(int code) __attribute__((noreturn));

#endif
