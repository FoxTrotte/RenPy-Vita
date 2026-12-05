/*
 * Fixes for the SDK's FFmpeg build (vdpm ffmpeg, libavutil 61; TEST_REPORT 7bo).
 *
 * av_ts_make_time_string2 (libavutil/timestamp.c) formats a timestamp:
 *
 *     double val = av_q2d(tb) * ts;
 *     double log = (fpclassify(val) == FP_ZERO ? -INFINITY : floor(log10(fabs(val))));
 *     int precision = (isfinite(log) && log < 0) ? -log + 5 : 6;
 *     snprintf(buf, AV_TS_MAX_STRING_SIZE, "%.*f", precision, val);
 *
 * The SDK builds FFmpeg with -ffast-math, which lets the compiler assume no
 * infinities: the isfinite() test is gone from the binary. For a timestamp
 * of exactly 0 (every Ogg stream's start time) the precision becomes
 * +inf + 5, converted to INT_MAX, and newlib's printf then produces two
 * billion '0' digits into a 32-byte buffer: 25-42 s of CPU per call, on the
 * device and in Vita3K alike. avformat_find_stream_info formats each stream's
 * start time and duration for a debug log line (evaluated even though the
 * log level is ERROR), so every sound Ren'Py opened stalled its decoder for
 * that long; the decoders outranked the main thread, which froze the game.
 *
 * Linked with --wrap=av_ts_make_time_string2 (CMakeLists.txt): every caller
 * reaches this version, compiled without -ffast-math, with the precision
 * capped at what the 32-byte buffer can show anyway.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <stdarg.h>

#include <libavutil/avutil.h>
#include <libavutil/log.h>
#include <libavutil/rational.h>
#include <libavutil/timestamp.h>

char *__wrap_av_ts_make_time_string2(char *buf, int64_t ts, AVRational tb)
{
    double val;
    int precision = 6;
    int len;

    if (ts == AV_NOPTS_VALUE) {
        snprintf(buf, AV_TS_MAX_STRING_SIZE, "NOPTS");
        return buf;
    }
    val = tb.den != 0 ? (double)tb.num / (double)tb.den * (double)ts : 0.0;
    if (val != 0.0 && isfinite(val)) {
        double lg = floor(log10(fabs(val)));

        if (isfinite(lg) && lg < 0.0) {
            precision = (int)(-lg) + 5;
        }
    }
    if (precision > AV_TS_MAX_STRING_SIZE) {
        precision = AV_TS_MAX_STRING_SIZE;
    }
    len = snprintf(buf, AV_TS_MAX_STRING_SIZE, "%.*f", precision, val);
    if (len < 0) {
        buf[0] = '\0';
        return buf;
    }
    if (len > AV_TS_MAX_STRING_SIZE - 1) {
        len = AV_TS_MAX_STRING_SIZE - 1;
    }
    /* Upstream trims trailing zeros and a trailing point ("1.500000" -> "1.5"). */
    if (memchr(buf, '.', (size_t)len) != NULL) {
        while (len > 0 && buf[len - 1] == '0') {
            buf[--len] = '\0';
        }
        if (len > 0 && buf[len - 1] == '.') {
            buf[--len] = '\0';
        }
    }
    return buf;
}

/*
 * FFmpeg's own messages (D-058). Its default logger writes to stderr, which
 * goes nowhere on the Vita, so decoder errors were invisible. Forwarded to
 * the RenPy-Vita log: errors from anything (at most 20 lines per 10 s, a
 * damaged file can repeat one per frame), and the hardware H.264 decoder's
 * informational lines (which decoder, why it refused a stream). Ren'Py's
 * av_log_set_level() does not apply: a callback receives every level.
 */
#include "platform/platform.h"

#define AVLOG_WINDOW_S 10.0
#define AVLOG_MAX_LINES 20

static void renpyvita_av_log(void *avcl, int level, const char *fmt, va_list vl)
{
    static double window_start;
    static int lines, dropped;
    const AVClass *avc = avcl != NULL ? *(const AVClass **)avcl : NULL;
    const char *name = avc == NULL ? "ffmpeg" : (avc->item_name != NULL ? avc->item_name(avcl) : avc->class_name);
    int ours = name != NULL && strcmp(name, "h264_vita") == 0;
    char line[256];
    size_t n;
    double now;

    if (level > (ours ? AV_LOG_INFO : AV_LOG_ERROR)) {
        return;
    }
    if (!ours) {
        now = platform_time_seconds();
        if (now - window_start >= AVLOG_WINDOW_S) {
            if (dropped > 0) {
                platform_log("ffmpeg: %d more error lines in the last %.0f s not shown", dropped, AVLOG_WINDOW_S);
            }
            window_start = now;
            lines = dropped = 0;
        }
        if (lines >= AVLOG_MAX_LINES) {
            dropped++;
            return;
        }
        lines++;
    }
    vsnprintf(line, sizeof(line), fmt, vl);
    n = strlen(line);
    while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) {
        line[--n] = '\0';
    }
    platform_log("ffmpeg: [%s] %s", name != NULL ? name : "?", line);
}

void ffmpeg_log_init(void)
{
    av_log_set_callback(renpyvita_av_log);
}
