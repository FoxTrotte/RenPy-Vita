/*
 * Hardware H.264 decoding for Ren'Py's movies; see video_hw.h.
 */
#include "platform/vita/video_hw.h"

#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <libavcodec/avcodec.h>
#include <libavutil/dict.h>
#include <libavutil/error.h>
#include <libavutil/frame.h>
#include <libavutil/mem.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/sysmodule.h>
#include <psp2/videodec.h> /* imported weakly (CMakeLists.txt) */

#include "platform/platform.h"

#define SWITCHES "ux0:data/RenPy-Vita/"

int __real_avcodec_open2(AVCodecContext *avctx, const AVCodec *codec, AVDictionary **options);

enum { HW_UNKNOWN = -1, HW_OFF, HW_RGBA, HW_YUV };
static int g_mode = HW_UNKNOWN;
/* Two movies can open at once (a movie and its mask), each on its own
 * decode thread: the first decides, the other waits for the decision. */
static pthread_mutex_t g_mode_lock = PTHREAD_MUTEX_INITIALIZER;

static int file_exists(const char *path)
{
    SceIoStat st;

    return sceIoGetstat(path, &st) >= 0;
}

/* ---- YUV self-test (D-066) ------------------------------------------------
 *
 * The hardware's RGBA output costs the decode thread a 2 MB copy out of
 * uncached memory per 960x540 picture plus a full-frame RGBA copy in
 * ffmedia: ~36 ms of a 41.7 ms frame at 24 fps, so the device decoded ~17
 * frames a second and Ren'Py dropped most as late (TEST_REPORT 7cf, 7ch).
 * YUV 4:2:0 output is 0.78 MB to copy and ffmedia converts it to RGBA as it
 * converts the software decoder's frames (~8 ms on the device). Its memory
 * layout (Y, then U, then V, rows of the coded width) is what Vita3K emulates
 * and h264_vita reads, but it was never seen from the hardware itself.
 *
 * H.264 decoding is exact: for the same stream every conforming decoder
 * gives the same YUV bytes. Once per run, before the first movie, a short
 * clip encoded here (libx264, the movie converter's encoder: one I and
 * three P pictures) is decoded by the hardware with YUV output and by
 * FFmpeg's software decoder, and the first picture each one outputs is
 * compared; YUV output is used only if all three planes match byte for
 * byte, otherwise RGBA. Several pictures, so the first comes out of a
 * decode call as movie frames do, not out of the end-of-stream flush
 * (Vita3K's flush returns a picture it never wrote). The pictures are
 * 312x180 (coded 320x192): cropped on the right and at the bottom, as
 * 604x544 and 960x540 movies are, and every plane varies along both axes
 * in its own way, so a wrong pitch, plane offset or crop, or swapped U and
 * V, cannot match. */
#define SELFTEST_W 312
#define SELFTEST_H 180
#define SELFTEST_FRAMES 4
#define SELFTEST_MAX_PKTS 8

static unsigned elapsed_ms(uint64_t since)
{
    return (unsigned)((sceKernelGetProcessTimeWide() - since) / 1000u);
}

static void fill_test_picture(AVFrame *f, int k)
{
    int x, y;

    for (y = 0; y < SELFTEST_H; y++) {
        uint8_t *row = f->data[0] + (size_t)y * f->linesize[0];

        for (x = 0; x < SELFTEST_W; x++) {
            row[x] = (uint8_t)(16 + (x * 3 + y * 5 + ((x * y) >> 4) + 7 * k) % 220);
        }
    }
    for (y = 0; y < SELFTEST_H / 2; y++) {
        uint8_t *u = f->data[1] + (size_t)y * f->linesize[1];
        uint8_t *v = f->data[2] + (size_t)y * f->linesize[2];

        for (x = 0; x < SELFTEST_W / 2; x++) {
            u[x] = (uint8_t)(64 + (x * 7 + y * 3 + 5 * k) % 128);
            v[x] = (uint8_t)(64 + (x * 2 + y * 9 + 40 + 3 * k) % 128);
        }
    }
}

/* SELFTEST_FRAMES pictures (I, then P) with SPS/PPS in the encoder's
 * extradata (h264_vita reads the SPS from there, as from a movie's header).
 * Returns the packet count, or a negative AVERROR with *why set. */
static int encode_test_picture(AVPacket **pkts, uint8_t **extra, int *extra_size, const char **why)
{
    const AVCodec *codec = avcodec_find_encoder_by_name("libx264");
    AVCodecContext *c = NULL;
    AVFrame *f = NULL;
    AVDictionary *opts = NULL;
    int n = 0, k, r;

    if (codec == NULL) {
        *why = "no libx264 encoder";
        return AVERROR_ENCODER_NOT_FOUND;
    }
    c = avcodec_alloc_context3(codec);
    f = av_frame_alloc();
    if (c == NULL || f == NULL) {
        *why = "out of memory";
        r = AVERROR(ENOMEM);
        goto done;
    }
    c->width = SELFTEST_W;
    c->height = SELFTEST_H;
    c->pix_fmt = AV_PIX_FMT_YUV420P;
    c->time_base = (AVRational){ 1, 24 };
    c->framerate = (AVRational){ 24, 1 };
    c->gop_size = 12;
    c->max_b_frames = 0;
    c->thread_count = 1;
    c->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    av_dict_set(&opts, "preset", "veryfast", 0);
    av_dict_set(&opts, "profile", "high", 0); /* as the converted movies (D-059) */
    av_dict_set(&opts, "tune", "zerolatency", 0);
    av_dict_set(&opts, "crf", "20", 0);
    r = __real_avcodec_open2(c, codec, &opts);
    av_dict_free(&opts);
    if (r < 0 || c->extradata_size <= 0) {
        *why = "libx264 did not open";
        r = r < 0 ? r : AVERROR_EXTERNAL;
        goto done;
    }
    f->format = c->pix_fmt;
    f->width = c->width;
    f->height = c->height;
    if ((r = av_frame_get_buffer(f, 0)) < 0) {
        *why = "out of memory";
        goto done;
    }
    /* Send each picture, then the end of the clip, collecting the packets
     * ready after each (the encoder refuses input until they are taken). */
    for (k = 0; k <= SELFTEST_FRAMES; k++) {
        if (k < SELFTEST_FRAMES) {
            if ((r = av_frame_make_writable(f)) < 0) {
                *why = "out of memory";
                goto done;
            }
            fill_test_picture(f, k);
            f->pts = k;
        }
        r = avcodec_send_frame(c, k < SELFTEST_FRAMES ? f : NULL);
        if (r < 0) {
            *why = "libx264 refused a picture";
            goto done;
        }
        for (;;) {
            AVPacket *p = av_packet_alloc();

            if (p == NULL) {
                *why = "out of memory";
                r = AVERROR(ENOMEM);
                goto done;
            }
            r = avcodec_receive_packet(c, p);
            if (r < 0 || n == SELFTEST_MAX_PKTS) {
                av_packet_free(&p);
                break;
            }
            pkts[n++] = p;
        }
        if (r != AVERROR(EAGAIN) && r != AVERROR_EOF && r < 0) {
            *why = "libx264 failed";
            goto done;
        }
    }
    r = 0;
    if (n == 0) {
        *why = "libx264 gave no packet";
        r = AVERROR_EXTERNAL;
        goto done;
    }
    *extra = av_mallocz((size_t)c->extradata_size + AV_INPUT_BUFFER_PADDING_SIZE);
    if (*extra == NULL) {
        *why = "out of memory";
        r = AVERROR(ENOMEM);
        goto done;
    }
    memcpy(*extra, c->extradata, (size_t)c->extradata_size);
    *extra_size = c->extradata_size;
    /* SPS and PPS also in band, in front of the first picture, as the
     * h264_mp4toannexb filter puts them in front of a movie's key frames:
     * these packets are Annex B already, which the filter passes through
     * unchanged, and the hardware reads only the bitstream (without them it
     * decoded nothing, Vita3K). */
    {
        AVPacket *p0 = av_packet_alloc();

        if (p0 == NULL || av_new_packet(p0, c->extradata_size + pkts[0]->size) < 0) {
            av_packet_free(&p0);
            *why = "out of memory";
            r = AVERROR(ENOMEM);
            goto done;
        }
        memcpy(p0->data, c->extradata, (size_t)c->extradata_size);
        memcpy(p0->data + c->extradata_size, pkts[0]->data, (size_t)pkts[0]->size);
        av_packet_copy_props(p0, pkts[0]);
        av_packet_free(&pkts[0]);
        pkts[0] = p0;
    }
    r = n;
done:
    if (r < 0) {
        while (n > 0) {
            av_packet_free(&pkts[--n]);
        }
    }
    av_frame_free(&f);
    avcodec_free_context(&c);
    return r;
}

/* The first picture `codec` (h264_vita with yuv=1, or the software h264)
 * outputs for pkts, into out: from a decode call while packets remain, from
 * the end-of-stream flush only if it gave none before. */
static int decode_test_picture(const AVCodec *codec, int yuv, const uint8_t *extra, int extra_size, AVPacket **pkts,
                               int n, AVFrame *out)
{
    AVCodecContext *c = avcodec_alloc_context3(codec);
    AVDictionary *opts = NULL;
    int i, r;

    if (c == NULL) {
        return AVERROR(ENOMEM);
    }
    c->extradata = av_mallocz((size_t)extra_size + AV_INPUT_BUFFER_PADDING_SIZE);
    if (c->extradata == NULL) {
        avcodec_free_context(&c);
        return AVERROR(ENOMEM);
    }
    memcpy(c->extradata, extra, (size_t)extra_size);
    c->extradata_size = extra_size;
    c->thread_count = 1;
    if (yuv) {
        av_dict_set(&opts, "yuv", "1", 0);
    }
    r = __real_avcodec_open2(c, codec, &opts);
    av_dict_free(&opts);
    for (i = 0; r >= 0 && i <= n; i++) {
        r = avcodec_send_packet(c, i < n ? pkts[i] : NULL); /* NULL: end of stream */
        if (r < 0 && r != AVERROR(EAGAIN)) {
            break;
        }
        r = avcodec_receive_frame(c, out);
        if (r == 0) {
            break;
        }
        if (r == AVERROR(EAGAIN)) {
            r = 0; /* more input needed */
        }
    }
    if (r == 0 && i > n) {
        r = AVERROR_EOF; /* no picture at all */
    }
    avcodec_free_context(&c);
    return r;
}

/* Byte differences between the two pictures' Y, U and V (displayed area),
 * the first one described in first; -1 if they are not comparable. */
static long compare_pictures(const AVFrame *hw, const AVFrame *sw, char *first, size_t first_size)
{
    long diff = 0;
    int p, x, y;

    first[0] = '\0';
    if (hw->width != sw->width || hw->height != sw->height || hw->format != AV_PIX_FMT_YUV420P ||
        (sw->format != AV_PIX_FMT_YUV420P && sw->format != AV_PIX_FMT_YUVJ420P)) {
        snprintf(first, first_size, "hardware %dx%d format %d, software %dx%d format %d", hw->width, hw->height,
                 hw->format, sw->width, sw->height, sw->format);
        return -1;
    }
    for (p = 0; p < 3; p++) {
        int w = p ? (hw->width + 1) / 2 : hw->width;
        int h = p ? (hw->height + 1) / 2 : hw->height;

        for (y = 0; y < h; y++) {
            const uint8_t *a = hw->data[p] + (size_t)y * hw->linesize[p];
            const uint8_t *b = sw->data[p] + (size_t)y * sw->linesize[p];

            for (x = 0; x < w; x++) {
                if (a[x] != b[x]) {
                    if (diff == 0) {
                        snprintf(first, first_size, "first at %c row %d column %d: hardware %u, software %u",
                                 "YUV"[p], y, x, a[x], b[x]);
                    }
                    diff++;
                }
            }
        }
    }
    return diff;
}

/* HW_YUV if the hardware's YUV output equals the software decoder's,
 * otherwise HW_RGBA (the output device run 26 showed working, 7cf). */
static int yuv_selftest(void)
{
    AVPacket *pkts[SELFTEST_MAX_PKTS] = { NULL };
    AVFrame *hw = av_frame_alloc(), *sw = av_frame_alloc();
    const AVCodec *hw_codec = avcodec_find_decoder_by_name("h264_vita");
    const AVCodec *sw_codec = avcodec_find_decoder_by_name("h264");
    uint8_t *extra = NULL;
    int extra_size = 0, n = 0, r, mode = HW_RGBA;
    const char *why = "";
    char err[64], first[96];
    unsigned enc_ms = 0, hw_ms = 0, sw_ms = 0;
    long diff;
    uint64_t t0 = sceKernelGetProcessTimeWide();

    if (hw == NULL || sw == NULL || hw_codec == NULL || sw_codec == NULL) {
        platform_log("video: YUV self-test not run (decoders or memory missing) -> RGBA output");
        goto done;
    }
    n = encode_test_picture(pkts, &extra, &extra_size, &why);
    if (n < 0) {
        av_strerror(n, err, sizeof(err));
        platform_log("video: YUV self-test not run (%s: %s) -> RGBA output", why, err);
        n = 0;
        goto done;
    }
    enc_ms = elapsed_ms(t0);
    t0 = sceKernelGetProcessTimeWide();
    r = decode_test_picture(hw_codec, 1, extra, extra_size, pkts, n, hw);
    hw_ms = elapsed_ms(t0);
    if (r < 0) {
        av_strerror(r, err, sizeof(err));
        platform_log("video: YUV self-test: the hardware decoder gave no picture (%s) -> RGBA output", err);
        goto done;
    }
    t0 = sceKernelGetProcessTimeWide();
    r = decode_test_picture(sw_codec, 0, extra, extra_size, pkts, n, sw);
    sw_ms = elapsed_ms(t0);
    if (r < 0) {
        av_strerror(r, err, sizeof(err));
        platform_log("video: YUV self-test: the software decoder gave no picture (%s) -> RGBA output", err);
        goto done;
    }
    diff = compare_pictures(hw, sw, first, sizeof(first));
    if (diff == 0) {
        mode = HW_YUV;
        platform_log("video: YUV self-test %dx%d: the hardware's YUV 4:2:0 equals the software decoder's byte for "
                     "byte (Y, U, V of the first picture, pts %lld/%lld; %d packets; encode %u ms, hardware %u ms, "
                     "software %u ms) -> YUV 4:2:0 output",
                     SELFTEST_W, SELFTEST_H, (long long)hw->pts, (long long)sw->pts, n, enc_ms, hw_ms, sw_ms);
    } else if (diff < 0) {
        platform_log("video: YUV self-test: pictures not comparable (%s) -> RGBA output", first);
    } else {
        platform_log("video: YUV self-test %dx%d: %ld bytes differ (%s; first picture pts %lld/%lld); hardware Y "
                     "row 0: %02x %02x %02x %02x, U row 0: %02x %02x, V row 0: %02x %02x -> RGBA output",
                     SELFTEST_W, SELFTEST_H, diff, first, (long long)hw->pts, (long long)sw->pts, hw->data[0][0],
                     hw->data[0][1], hw->data[0][2], hw->data[0][3], hw->data[1][0], hw->data[1][1], hw->data[2][0],
                     hw->data[2][1]);
    }
done:
    while (n > 0) {
        av_packet_free(&pkts[--n]);
    }
    av_free(extra);
    av_frame_free(&hw);
    av_frame_free(&sw);
    return mode;
}

/* Decided once, at the first H.264 movie, from the switches and the YUV
 * self-test.
 *
 * The decoder library (SceVideodecUser, in SceAvcodecUser) is loaded in
 * every process, so its imports are resolved when the app starts; FFmpeg-vita
 * calls it without loading anything. On firmware 3.73 loading it as
 * SCE_SYSMODULE_AVCDEC (0x54) fails with 0x805a1000 (invalid value; device,
 * TEST_REPORT 7cd), which until D-062 turned hardware decoding off. The load is
 * still tried (harmless where the ID exists) and only logged; whether the
 * decoder works is decided by h264_vita's own setup, which needs exact 0 from
 * the library and otherwise hands the movie to the software decoder. */
static int hw_mode_decide(void)
{
    int r;
    const char *why;

    if (file_exists(SWITCHES "video-hw-off.txt")) {
        platform_log("video: hardware H.264 decoding off (video-hw-off.txt)");
        return HW_OFF;
    }
    r = sceSysmoduleLoadModule(SCE_SYSMODULE_AVCDEC);
    platform_log("video: SCE_SYSMODULE_AVCDEC load 0x%08x (not needed: the decoder library is in every process); "
                 "import stub word 0x%08x", (unsigned)r, *(const volatile unsigned *)(const void *)sceVideodecInitLibrary);
    if (file_exists(SWITCHES "video-hw-rgba.txt")) {
        r = HW_RGBA;
        why = ", video-hw-rgba.txt";
    } else if (file_exists(SWITCHES "video-hw-yuv.txt")) {
        r = HW_YUV;
        why = ", video-hw-yuv.txt";
    } else {
        r = yuv_selftest();
        why = ", from the self-test";
    }
    platform_log("video: hardware H.264 decoder tried first (%s output%s)", r == HW_YUV ? "YUV 4:2:0" : "RGBA", why);
    return r;
}

static int hw_mode(void)
{
    int mode;

    pthread_mutex_lock(&g_mode_lock);
    if (g_mode == HW_UNKNOWN) {
        g_mode = hw_mode_decide();
    }
    mode = g_mode;
    pthread_mutex_unlock(&g_mode_lock);
    return mode;
}

int video_hw_open2(void *avctx_v, const void *codec_v, void **options_v, int probing)
{
    AVCodecContext *avctx = (AVCodecContext *)avctx_v;
    const AVCodec *codec = (const AVCodec *)codec_v;
    AVDictionary **options = (AVDictionary **)options_v;
    const AVCodec *hw;
    AVDictionary *opts = NULL;
    char err[64];
    int r;

    if (probing || codec == NULL || codec->id != AV_CODEC_ID_H264 || !av_codec_is_decoder(codec) ||
        strcmp(codec->name, "h264_vita") == 0 || hw_mode() == HW_OFF ||
        (hw = avcodec_find_decoder_by_name("h264_vita")) == NULL) {
        return __real_avcodec_open2(avctx, codec, options);
    }
    if (options != NULL && *options != NULL) {
        av_dict_copy(&opts, *options, 0);
    }
    if (g_mode == HW_YUV) {
        av_dict_set(&opts, "yuv", "1", 0);
    }
    r = __real_avcodec_open2(avctx, hw, &opts);
    av_dict_free(&opts);
    if (r == 0) {
        platform_log("video: H.264 %dx%d on the hardware decoder", avctx->width, avctx->height);
        return 0;
    }
    /* A failed avcodec_open2 closes the context (ff_codec_close: codec
     * reset to NULL), so it can be opened again with the software decoder.
     * The reason is in the "ffmpeg: [h264_vita]" line just before. */
    av_strerror(r, err, sizeof(err));
    platform_log("video: H.264 %dx%d: software decoding (hardware decoder: %s)", avctx->width, avctx->height, err);
    return __real_avcodec_open2(avctx, codec, options);
}
