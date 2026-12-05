/*
 * Movie decoding cost on the device; see video_stats.h.
 */
#include "platform/vita/video_stats.h"

#include <stddef.h>

#include <libavcodec/avcodec.h>
#include <libavutil/time.h>
#include <libavutil/pixdesc.h>
#include <libswscale/swscale.h>
#include <psp2/kernel/processmgr.h>

#include "platform/platform.h"

#define REPORT_EVERY_S 10.0
#define ANNOUNCED_SLOTS 8

/* Window counters, updated by the movie decode threads, swapped to zero by
 * the report. 32-bit microseconds cover a 10 s window many times over. */
static uint32_t g_dec_us;
static uint32_t g_dec_frames;
static uint32_t g_conv_us;
static uint32_t g_conv_frames;

/* Totals since start (64-bit: ldrexd/strexd atomics on ARMv7-A). */
static VideoStatsTotals g_total;

/* Streams already described in the log (context address and size: a context
 * reused at the same address for another movie is described again when the
 * size differs). */
static struct {
    const void *ctx;
    int w, h;
} g_announced[ANNOUNCED_SLOTS];
static unsigned g_announce_next;

static uint64_t now_us(void)
{
    return sceKernelGetProcessTimeWide();
}

static void announce(const AVCodecContext *c)
{
    unsigned i;

    for (i = 0; i < ANNOUNCED_SLOTS; i++) {
        if (g_announced[i].ctx == c && g_announced[i].w == c->width && g_announced[i].h == c->height) {
            return;
        }
    }
    /* Rare and only from decode threads; a lost race only repeats a line. */
    i = __atomic_fetch_add(&g_announce_next, 1u, __ATOMIC_RELAXED) % ANNOUNCED_SLOTS;
    g_announced[i].ctx = c;
    g_announced[i].w = c->width;
    g_announced[i].h = c->height;
    {
        const char *pix = av_get_pix_fmt_name(c->pix_fmt);

        platform_log("video: decoding %s %dx%d %s with %d decoder thread%s",
                     c->codec != NULL ? c->codec->name : avcodec_get_name(c->codec_id),
                     c->width, c->height, pix ? pix : "?", c->thread_count, c->thread_count == 1 ? "" : "s");
    }
}

void video_stats_decode(const void *avctx, uint64_t us, int got_frame)
{
    const AVCodecContext *c = (const AVCodecContext *)avctx;

    if (c == NULL || c->codec_type != AVMEDIA_TYPE_VIDEO) {
        return;
    }
    __atomic_fetch_add(&g_dec_us, (uint32_t)us, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_total.decode_us, us, __ATOMIC_RELAXED);
    if (got_frame) {
        __atomic_fetch_add(&g_dec_frames, 1u, __ATOMIC_RELAXED);
        __atomic_fetch_add(&g_total.decoded, (uint64_t)1, __ATOMIC_RELAXED);
        announce(c);
    }
}

int __real_sws_scale(struct SwsContext *c, const uint8_t *const src[], const int src_stride[], int y, int h,
                     uint8_t *const dst[], const int dst_stride[]);

int __wrap_sws_scale(struct SwsContext *c, const uint8_t *const src[], const int src_stride[], int y, int h,
                     uint8_t *const dst[], const int dst_stride[])
{
    uint64_t t0 = now_us();
    int r = __real_sws_scale(c, src, src_stride, y, h, dst, dst_stride);
    uint64_t dt = now_us() - t0;

    __atomic_fetch_add(&g_conv_us, (uint32_t)dt, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_conv_frames, 1u, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_total.convert_us, dt, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_total.shown, (uint64_t)1, __ATOMIC_RELAXED);
    return r;
}

void video_stats_totals(VideoStatsTotals *out)
{
    out->decoded = __atomic_load_n(&g_total.decoded, __ATOMIC_RELAXED);
    out->decode_us = __atomic_load_n(&g_total.decode_us, __ATOMIC_RELAXED);
    out->shown = __atomic_load_n(&g_total.shown, __ATOMIC_RELAXED);
    out->convert_us = __atomic_load_n(&g_total.convert_us, __ATOMIC_RELAXED);
}

void video_stats_tick(void)
{
    static double window_start;
    static int64_t clock_start;
    double now = platform_time_seconds();
    int64_t clock_now = av_gettime();
    uint32_t dec_us, dec_n, conv_us, conv_n;
    double secs, clock_secs;

    if (window_start == 0.0) {
        window_start = now;
        clock_start = clock_now;
        return;
    }
    if (now - window_start < REPORT_EVERY_S) {
        return;
    }
    secs = now - window_start;
    /* Ren'Py's movie clock is av_gettime() (ffmedia media_advance_time):
     * frames are shown when it passes their time, so it must advance with
     * real time. */
    clock_secs = (double)(clock_now - clock_start) / 1e6;
    window_start = now;
    clock_start = clock_now;
    dec_us = __atomic_exchange_n(&g_dec_us, 0u, __ATOMIC_RELAXED);
    dec_n = __atomic_exchange_n(&g_dec_frames, 0u, __ATOMIC_RELAXED);
    conv_us = __atomic_exchange_n(&g_conv_us, 0u, __ATOMIC_RELAXED);
    conv_n = __atomic_exchange_n(&g_conv_frames, 0u, __ATOMIC_RELAXED);
    if (dec_n == 0 && conv_n == 0 && dec_us == 0) {
        return;
    }
    platform_log("video: last %.1f s: decoded %u frames (%.1f/s, %.1f ms each), shown %u (RGBA conversion %.1f ms "
                 "each), dropped late %d; movie clock advanced %.2f s",
                 secs, (unsigned)dec_n, dec_n / secs, dec_n ? dec_us / 1000.0 / dec_n : 0.0, (unsigned)conv_n,
                 conv_n ? conv_us / 1000.0 / conv_n : 0.0, (int)dec_n - (int)conv_n, clock_secs);
}
