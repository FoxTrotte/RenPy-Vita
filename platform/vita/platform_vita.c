#include "platform/platform.h"
#include "platform/vita/handoff.h"

#ifndef RENPYVITA_EXECUTABLE
#define RENPYVITA_EXECUTABLE "eboot.bin"
#endif

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <psp2/ctrl.h>
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/clib.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/sysmem.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2/power.h>
#include <psp2/rtc.h>
#include <psp2common/ctrl.h>

/* Weak: renpy7.bin's first build (D-068, R7-1) links neither. */
void ffmpeg_log_init(void) __attribute__((weak));

#define LOG_DIR "ux0:data/RenPy-Vita"
#define LOG_PATH "ux0:data/RenPy-Vita/log.txt"
/* The previous run's log (TEST_REPORT 7br): a game that exits relaunches the
 * app into the picker (D-051), which used to overwrite the game's log. */
#define LOG_PREVIOUS_PATH "ux0:data/RenPy-Vita/log-previous.txt"

static int g_log_fd = -1;
static int g_ctrl_ready = 0;
static double g_start_time = 0.0;
static uint64_t g_start_us = 0;

static const PlatformBuildInfo g_build_info = {
    .app_name = RENPYVITA_APP_NAME,
    .app_version = RENPYVITA_VERSION,
    .title_id = RENPYVITA_TITLEID,
#ifdef __VITA__
    .sdk_version = "VitaSDK 2026.08.1-1",
    .toolchain = "arm-vita-eabi-gcc " __VERSION__,
#else
    .sdk_version = "host",
    .toolchain = "host",
#endif
};

static uint64_t now_us(void) {
    return sceKernelGetProcessTimeWide();
}

void stall_diag_init(void) __attribute__((weak)); /* stall_diag.c: this is the main (GL) thread */

int platform_init(void) {
    if (stall_diag_init) {
        stall_diag_init();
    }
    if (ffmpeg_log_init) {
        ffmpeg_log_init(); /* platform/vita/ffmpeg_fixes.c */
    }
    g_start_us = now_us();
    g_start_time = (double)g_start_us / 1000000.0;

    sceIoMkdir("ux0:data", 0777);
    sceIoMkdir(LOG_DIR, 0777);

    /* One session, one log across the two executables (D-068): when the
     * other one handed over to this one, continue its log. */
    if (handoff_pending()) {
        g_log_fd = sceIoOpen(LOG_PATH, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_APPEND, 0666);
        platform_log("RenPy-Vita %s (%s) %s continues the session", RENPYVITA_VERSION, RENPYVITA_TITLEID,
                     RENPYVITA_EXECUTABLE);
    } else {
        sceIoRemove(LOG_PREVIOUS_PATH);
        int kept = sceIoRename(LOG_PATH, LOG_PREVIOUS_PATH) >= 0;
        g_log_fd = sceIoOpen(LOG_PATH, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0666);
        platform_log("RenPy-Vita %s (%s) starting", RENPYVITA_VERSION, RENPYVITA_TITLEID);
        platform_log("log file: %s (previous run: %s)", LOG_PATH, kept ? LOG_PREVIOUS_PATH : "none");
    }
    platform_log("build: %s | %s", g_build_info.sdk_version, g_build_info.toolchain);

    if (sceCtrlSetSamplingMode(SCE_CTRL_MODE_ANALOG_WIDE) < 0) {
        platform_log("warning: sceCtrlSetSamplingMode failed");
    } else {
        g_ctrl_ready = 1;
    }

    return 0;
}

void platform_shutdown(void) {
    platform_log("platform shutdown");
    platform_log_flush();
    if (g_log_fd >= 0) {
        sceIoClose(g_log_fd);
        g_log_fd = -1;
    }
}

double platform_time_seconds(void) {
    return (double)now_us() / 1000000.0;
}

static void log_write_raw(const char *text, size_t length) {
    if (g_log_fd >= 0) {
        sceIoWrite(g_log_fd, text, length);
    }
}

int __real_sceClibPrintf(const char *fmt, ...);

void platform_log(const char *fmt, ...) {
    char line[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    if (n < 0) {
        return;
    }
    if ((size_t)n >= sizeof(line)) {
        n = (int)sizeof(line) - 1;
    }

    double elapsed = platform_time_seconds() - g_start_time;
    char stamped[1200];
    int m = snprintf(stamped, sizeof(stamped), "[%9.3f] %s\n", elapsed, line);
    if (m < 0) {
        return;
    }
    if ((size_t)m >= sizeof(stamped)) {
        m = (int)sizeof(stamped) - 1;
    }
    log_write_raw(stamped, (size_t)m);
    /* The unwrapped printf: stall_diag.c routes sceClibPrintf into this log. */
    __real_sceClibPrintf("%s", stamped);
}

void platform_log_flush(void) {
    /* sceIoWrite is synchronous for this use; retained as an explicit hook. */
}

static float axis_float(unsigned char value) {
    /* SCE_CTRL_MODE_ANALOG_WIDE reports 0..255 with 128 as centre. */
    float v = ((float)value - 128.0f) / 127.0f;
    if (v > -0.18f && v < 0.18f) {
        return 0.0f;
    }
    if (v > 1.0f) {
        v = 1.0f;
    }
    if (v < -1.0f) {
        v = -1.0f;
    }
    return v;
}

void platform_poll_input(PlatformInput *input) {
    memset(input, 0, sizeof(*input));
    if (!g_ctrl_ready) {
        return;
    }

    SceCtrlData pad;
    memset(&pad, 0, sizeof(pad));
    if (sceCtrlPeekBufferPositive(0, &pad, 1) < 0) {
        return;
    }

    unsigned int b = pad.buttons;
    input->quit = (b & SCE_CTRL_START) != 0;
    input->toggle_debug = (b & SCE_CTRL_TRIANGLE) != 0;
    input->next_scene = (b & SCE_CTRL_SELECT) != 0;
    input->previous_scene = (b & SCE_CTRL_L3) != 0;
    input->reset_sprite = (b & SCE_CTRL_CROSS) != 0;
    input->toggle_animation = (b & SCE_CTRL_R3) != 0;
    input->toggle_texture = (b & SCE_CTRL_R1) != 0;
    input->toggle_large_texture = (b & SCE_CTRL_L1) != 0;

    float x = axis_float(pad.lx);
    float y = axis_float(pad.ly);
    if (b & SCE_CTRL_LEFT) x = -1.0f;
    if (b & SCE_CTRL_RIGHT) x = 1.0f;
    if (b & SCE_CTRL_UP) y = -1.0f;
    if (b & SCE_CTRL_DOWN) y = 1.0f;
    input->move_x = x;
    input->move_y = y;

    if (b & SCE_CTRL_LTRIGGER) input->scale_delta -= 1.0f;
    if (b & SCE_CTRL_RTRIGGER) input->scale_delta += 1.0f;
    if (b & SCE_CTRL_SQUARE) input->opacity_delta -= 1.0f;
    if (b & SCE_CTRL_CIRCLE) input->opacity_delta += 1.0f;

    {
        static const struct {
            unsigned sce;
            uint32_t ours;
        } map[] = {
            {SCE_CTRL_UP, PLATFORM_BUTTON_UP},         {SCE_CTRL_DOWN, PLATFORM_BUTTON_DOWN},
            {SCE_CTRL_LEFT, PLATFORM_BUTTON_LEFT},     {SCE_CTRL_RIGHT, PLATFORM_BUTTON_RIGHT},
            {SCE_CTRL_CROSS, PLATFORM_BUTTON_CROSS},   {SCE_CTRL_CIRCLE, PLATFORM_BUTTON_CIRCLE},
            {SCE_CTRL_TRIANGLE, PLATFORM_BUTTON_TRIANGLE}, {SCE_CTRL_SQUARE, PLATFORM_BUTTON_SQUARE},
            {SCE_CTRL_LTRIGGER, PLATFORM_BUTTON_L},    {SCE_CTRL_RTRIGGER, PLATFORM_BUTTON_R},
            {SCE_CTRL_START, PLATFORM_BUTTON_START},   {SCE_CTRL_SELECT, PLATFORM_BUTTON_SELECT},
        };
        size_t i;

        for (i = 0; i < sizeof(map) / sizeof(map[0]); i++) {
            if (b & map[i].sce) {
                input->buttons |= map[i].ours;
            }
        }
        if (axis_float(pad.ly) < -0.5f) input->buttons |= PLATFORM_BUTTON_UP;
        if (axis_float(pad.ly) > 0.5f) input->buttons |= PLATFORM_BUTTON_DOWN;
        if (axis_float(pad.lx) < -0.5f) input->buttons |= PLATFORM_BUTTON_LEFT;
        if (axis_float(pad.lx) > 0.5f) input->buttons |= PLATFORM_BUTTON_RIGHT;
    }
}

int platform_local_time(int *hour, int *minute) {
    SceDateTime t;

    if (sceRtcGetCurrentClockLocalTime(&t) < 0) {
        return -1;
    }
    *hour = t.hour;
    *minute = t.minute;
    return 0;
}

int platform_battery(int *percent, int *charging) {
    int p = scePowerGetBatteryLifePercent();

    if (p < 0 || p > 100) {
        return -1;
    }
    *percent = p;
    *charging = scePowerIsBatteryCharging() ? 1 : 0;
    return 0;
}

int platform_read_file(const char *path, void **data, size_t *size) {
    *data = NULL;
    *size = 0;

    SceUID fd = sceIoOpen(path, SCE_O_RDONLY, 0);
    if (fd < 0) {
        platform_log("open failed: %s (0x%08X)", path, (unsigned)fd);
        return -1;
    }

    SceOff end = sceIoLseek(fd, 0, SCE_SEEK_END);
    if (end < 0 || end > (SceOff)(64 * 1024 * 1024)) {
        platform_log("reject file size: %s (%lld)", path, (long long)end);
        sceIoClose(fd);
        return -1;
    }
    if (sceIoLseek(fd, 0, SCE_SEEK_SET) < 0) {
        sceIoClose(fd);
        return -1;
    }

    size_t length = (size_t)end;
    void *buffer = malloc(length ? length : 1);
    if (!buffer) {
        platform_log("out of memory reading %s (%u bytes)", path, (unsigned)length);
        sceIoClose(fd);
        return -1;
    }

    size_t done = 0;
    while (done < length) {
        int n = sceIoRead(fd, (uint8_t *)buffer + done, (unsigned)(length - done));
        if (n <= 0) {
            platform_log("short read: %s (%u/%u)", path, (unsigned)done, (unsigned)length);
            free(buffer);
            sceIoClose(fd);
            return -1;
        }
        done += (size_t)n;
    }
    sceIoClose(fd);

    *data = buffer;
    *size = length;
    return 0;
}

void platform_free_file(void *data) {
    free(data);
}

int platform_file_exists(const char *path) {
    SceUID fd = sceIoOpen(path, SCE_O_RDONLY, 0);
    if (fd >= 0) {
        sceIoClose(fd);
        return 1;
    }
    return 0;
}

void platform_get_memory_info(PlatformMemoryInfo *info) {
    memset(info, 0, sizeof(*info));
    SceKernelFreeMemorySizeInfo mem;
    memset(&mem, 0, sizeof(mem));
    mem.size = sizeof(mem);
    if (sceKernelGetFreeMemorySize(&mem) == 0) {
        info->available = 1;
        info->size = mem.size;
        info->user_free = (uint32_t)mem.size_user;
        info->cdram_free = (uint32_t)mem.size_cdram;
        info->phycont_free = (uint32_t)mem.size_phycont;
    }
}

const PlatformBuildInfo *platform_build_info(void) {
    return &g_build_info;
}

const char *platform_check_shader_compiler(void) {
    static const char *candidates[] = {
        "ur0:data/libshacccg.suprx",
        "ux0:data/libshacccg.suprx",
        "ur0:/data/libshacccg.suprx",
        "ux0:/data/libshacccg.suprx",
    };
    for (size_t i = 0; i < sizeof(candidates) / sizeof(candidates[0]); ++i) {
        if (platform_file_exists(candidates[i])) {
            return candidates[i];
        }
    }
    return NULL;
}

void platform_exit(int code) {
    platform_shutdown();
    sceKernelExitProcess(code);
    for (;;) {
        /* unreachable */
    }
}
