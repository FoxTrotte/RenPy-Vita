/*
 * PlayStation Vita hardware H.264 decoder (SceAvcdec), for RenPy-Vita.
 *
 * Built inside FFmpeg 9.0.2 as libavcodec/vitaavcdec.c by
 * tests/device/renpy_native/build_ffmpeg.sh (registered as "h264_vita" by
 * third_party/patches/ffmpeg-9.0.2-vita-avcdec.patch). FFmpeg is LGPL-2.1+;
 * this file is under the same licence.
 *
 * Why (D-057, TEST_REPORT 7bw): no codec decodes 960x540 at 30 fps in
 * software on one 444 MHz core. The Vita's AVC decoder does, and can write
 * RGBA directly, which also saves the ~10 ms YUV->RGBA conversion.
 *
 * Shape:
 *   - packets arrive in Annex B form (the h264_mp4toannexb filter, declared
 *     in .bsfs, adds start codes and SPS/PPS);
 *   - each access unit is copied into physically contiguous memory and
 *     decoded with sceAvcdecDecode, which returns at most one picture, in
 *     display order;
 *   - the picture is written to physically contiguous, uncached memory
 *     (user mode cannot invalidate the data cache, so cached memory could
 *     return stale lines) and copied into a normal frame;
 *   - timestamps: a picture takes the smallest pending packet timestamp
 *     (display order is timestamp order), or the one the hardware returns
 *     when it matches one;
 *   - at the end of the stream sceAvcdecDecodeStop returns the pictures
 *     still held for reordering.
 * Streams the hardware cannot take (not 8-bit 4:2:0 progressive Baseline/
 * Main/High, larger than 1280x720 in area - the limit for game
 * applications - or without SPS in the extradata) fail init with ENOSYS;
 * the app then opens the software decoder (platform/vita/video_hw.c).
 *
 * Option "yuv": write YUV 4:2:0 instead of RGBA. Vita3K emulates only the
 * YUV output, so this is how the path is tested there.
 *
 * Cost (device, TEST_REPORT 7cf): a 960x540 picture took 25-30 ms of the
 * decode thread, hardware call and copy together. Each decoder now times
 * them separately, tries three ways of copying the picture out of uncached
 * memory on its first pictures (memcpy, sceClibMemcpy, a NEON loop of
 * 64-byte loads), keeps the fastest, and logs the numbers (D-065, 7cg).
 */

#include <string.h>

#include <psp2/kernel/clib.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/sysmem.h>
#include <psp2/videodec.h>

#include "libavutil/mem.h"
#include "libavutil/opt.h"
#include "libavutil/thread.h"
#include "avcodec.h"
#include "codec_internal.h"
#include "decode.h"
#include "h264_parse.h"
#include "h264_ps.h"

/* In vita-headers since PR #892 (2026-11-11), after the SDK snapshot this is
 * built with (packages-2026.08-snapshot-20261024). */
int sceAvcdecDecodeStop(const SceAvcdecCtrl *decoder, SceAvcdecArrayPicture *array_picture);

#define VITA_ALIGN(x, a) (((x) + ((a) - 1)) & ~((size_t)(a) - 1))
#define PHYCONT_ALIGN (1024 * 1024)
#define CDRAM_ALIGN (256 * 1024)
#define MAX_AREA (1280 * 720)
#define MAX_PENDING 64
#define MAX_BAD_AUS 30
/* One stream. Ren'Py plays a movie and its mask (a second movie giving the
 * alpha) together; with one stream the second gets
 * SCE_AVCDEC_ERROR_ALREADY_USED and decodes in software (7cf). Two streams
 * (D-065) made sceVideodecInitLibrary itself fail on the device with
 * SCE_VIDEODEC_ERROR_INVALID_PARAM (0x80620802) at 608x544 and 960x544, so
 * every movie went to software (7ch, D-066); Vita3K accepts it. */
#define LIB_STREAMS 1

/* Copying a picture out of uncached memory (see the top of the file). */
enum { COPY_MEMCPY, COPY_CLIB, COPY_NEON, COPY_METHODS };
static const char *const copy_names[COPY_METHODS] = { "memcpy", "sceClibMemcpy", "NEON" };
#define COPY_TRIALS 3 /* pictures per method, from the second picture on */

typedef struct VitaAvcdecContext {
    const AVClass *class;
    int yuv;

    SceAvcdecCtrl ctrl;
    SceAvcdecQueryDecoderInfo query;
    int created;
    int lib_held;
    SceUID frame_uid, out_uid, es_uid;
    uint8_t *out, *es;
    size_t out_size, es_size;

    int coded_w, coded_h;
    int crop_left, crop_top;

    AVPacket *pkt;
    int draining, eof, stops;
    int bad_aus;
    int64_t pending[MAX_PENDING];
    int npending;
    int64_t last_pts;
    int alpha_checked, force_alpha;
    unsigned frames;

    /* Timing (microseconds): hardware calls, copies, the copy trials. */
    int copy_method, copy_tried;
    int copy_bad[COPY_METHODS]; /* a trial copy differed from the source */
    uint64_t trial_us[COPY_METHODS];
    uint64_t hw_us, copy_us;
    unsigned hw_calls, copies;
} VitaAvcdecContext;

static uint64_t now_us(void)
{
    return sceKernelGetProcessTimeWide();
}

/* n bytes from uncached memory. The NEON loop loads 64 bytes per pair of
 * instructions, so the bus reads in bursts rather than word by word. */
static void copy_bytes(int method, uint8_t *dst, const uint8_t *src, size_t n)
{
    if (method == COPY_CLIB) {
        sceClibMemcpy(dst, src, n);
        return;
    }
#if defined(__ARM_NEON)
    if (method == COPY_NEON && n >= 64) {
        size_t blocks = n & ~(size_t)63;

        __asm__ volatile("1:\n\t"
                         "vld1.8 {d0-d3}, [%[s]]!\n\t"
                         "vld1.8 {d4-d7}, [%[s]]!\n\t"
                         "subs %[n], %[n], #64\n\t"
                         "vst1.8 {d0-d3}, [%[d]]!\n\t"
                         "vst1.8 {d4-d7}, [%[d]]!\n\t"
                         "bgt 1b\n\t"
                         : [s] "+r"(src), [d] "+r"(dst), [n] "+r"(blocks)
                         :
                         : "d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "cc", "memory");
        n &= 63;
    }
#endif
    if (n) {
        memcpy(dst, src, n);
    }
}

/* rows of row bytes; one copy when both sides are contiguous. */
static void copy_rows(int method, uint8_t *dst, size_t dst_stride, const uint8_t *src, size_t src_stride, size_t row,
                      int rows)
{
    int y;

    if (dst_stride == row && src_stride == row) {
        copy_bytes(method, dst, src, row * (size_t)rows);
        return;
    }
    for (y = 0; y < rows; y++) {
        copy_bytes(method, dst + (size_t)y * dst_stride, src + (size_t)y * src_stride, row);
    }
}

/* 1 when the copied rows equal the source (trials only: it reads the
 * uncached source again). */
static int rows_equal(const uint8_t *dst, size_t dst_stride, const uint8_t *src, size_t src_stride, size_t row,
                      int rows)
{
    int y;

    for (y = 0; y < rows; y++) {
        if (memcmp(dst + (size_t)y * dst_stride, src + (size_t)y * src_stride, row) != 0) {
            return 0;
        }
    }
    return 1;
}

/* During the trials, a method other than memcpy is checked against the
 * source; one that differs is never chosen, and the rows are copied again
 * with memcpy. */
static void copy_check(AVCodecContext *avctx, int method, uint8_t *dst, size_t dst_stride, const uint8_t *src,
                       size_t src_stride, size_t row, int rows)
{
    VitaAvcdecContext *s = avctx->priv_data;

    if (method == COPY_MEMCPY || s->frames < 1 || s->copy_tried >= COPY_TRIALS * COPY_METHODS ||
        rows_equal(dst, dst_stride, src, src_stride, row, rows)) {
        return;
    }
    if (!s->copy_bad[method]) {
        av_log(avctx, AV_LOG_ERROR, "SceAvcdec: %s copied a picture wrongly; not used\n", copy_names[method]);
    }
    s->copy_bad[method] = 1;
    copy_rows(COPY_MEMCPY, dst, dst_stride, src, src_stride, row, rows);
}

/* The method for this picture: each in turn during the trials, then the
 * fastest. */
static int copy_method_now(const VitaAvcdecContext *s)
{
    if (s->frames >= 1 && s->copy_tried < COPY_TRIALS * COPY_METHODS) {
        return s->copy_tried % COPY_METHODS;
    }
    return s->copy_method;
}

static void copy_done(AVCodecContext *avctx, int method, uint64_t us)
{
    VitaAvcdecContext *s = avctx->priv_data;
    int m;

    s->copy_us += us;
    s->copies++;
    if (s->frames < 1 || s->copy_tried >= COPY_TRIALS * COPY_METHODS) {
        return;
    }
    s->trial_us[method] += us;
    if (++s->copy_tried < COPY_TRIALS * COPY_METHODS) {
        return;
    }
    for (m = 1; m < COPY_METHODS; m++) {
        if (!s->copy_bad[m] && s->trial_us[m] < s->trial_us[s->copy_method]) {
            s->copy_method = m;
        }
    }
    av_log(avctx, AV_LOG_INFO,
           "SceAvcdec: copying a %dx%d picture out: %s %.1f ms, %s %.1f ms, %s %.1f ms; using %s\n", avctx->width,
           avctx->height, copy_names[0], s->trial_us[0] / 1000.0 / COPY_TRIALS, copy_names[1],
           s->trial_us[1] / 1000.0 / COPY_TRIALS, copy_names[2], s->trial_us[2] / 1000.0 / COPY_TRIALS,
           copy_names[s->copy_method]);
}

static AVMutex lib_lock = AV_MUTEX_INITIALIZER;
static int lib_users;
static int lib_w, lib_h, lib_refs;

static void *block_alloc(AVCodecContext *avctx, const char *name, size_t size, SceUID *uid)
{
    void *base = NULL;

    *uid = sceKernelAllocMemBlock(name, SCE_KERNEL_MEMBLOCK_TYPE_USER_MAIN_PHYCONT_NC_RW,
                                  VITA_ALIGN(size, PHYCONT_ALIGN), NULL);
    if (*uid < 0) {
        /* CDRAM is physically contiguous too. */
        *uid = sceKernelAllocMemBlock(name, SCE_KERNEL_MEMBLOCK_TYPE_USER_CDRAM_RW, VITA_ALIGN(size, CDRAM_ALIGN),
                                      NULL);
    }
    if (*uid < 0) {
        av_log(avctx, AV_LOG_ERROR, "SceAvcdec: no physically contiguous memory for %s (%zu KiB): 0x%08x\n", name,
               size >> 10, (unsigned)*uid);
        return NULL;
    }
    if (sceKernelGetMemBlockBase(*uid, &base) < 0) {
        sceKernelFreeMemBlock(*uid);
        *uid = -1;
        return NULL;
    }
    return base;
}

static void block_free(SceUID *uid)
{
    if (*uid >= 0) {
        sceKernelFreeMemBlock(*uid);
    }
    *uid = -1;
}

static void ts_set(SceVideodecTimeStamp *ts, int64_t v)
{
    if (v == AV_NOPTS_VALUE) {
        ts->upper = ts->lower = 0xFFFFFFFFu;
    } else {
        ts->upper = (uint32_t)((uint64_t)v >> 32);
        ts->lower = (uint32_t)v;
    }
}

static int64_t ts_get(const SceVideodecTimeStamp *ts)
{
    if (ts->upper == 0xFFFFFFFFu && ts->lower == 0xFFFFFFFFu) {
        return AV_NOPTS_VALUE;
    }
    return (int64_t)(((uint64_t)ts->upper << 32) | ts->lower);
}

static void pending_add(VitaAvcdecContext *s, int64_t pts)
{
    if (pts == AV_NOPTS_VALUE) {
        return;
    }
    if (s->npending == MAX_PENDING) {
        memmove(s->pending, s->pending + 1, (MAX_PENDING - 1) * sizeof(*s->pending));
        s->npending--;
    }
    s->pending[s->npending++] = pts;
}

/* The picture's timestamp: the hardware's when it is one we sent, otherwise
 * the smallest pending one. Removes it from the pending list. */
static int64_t pending_take(VitaAvcdecContext *s, int64_t hw_pts)
{
    int i, best = -1;
    int64_t v;

    for (i = 0; i < s->npending; i++) {
        if (hw_pts != AV_NOPTS_VALUE && s->pending[i] == hw_pts) {
            best = i;
            break;
        }
        if (best < 0 || s->pending[i] < s->pending[best]) {
            best = i;
        }
    }
    if (best < 0) {
        return hw_pts;
    }
    v = s->pending[best];
    memmove(s->pending + best, s->pending + best + 1, (s->npending - best - 1) * sizeof(*s->pending));
    s->npending--;
    return v;
}

static int create_decoder(AVCodecContext *avctx)
{
    VitaAvcdecContext *s = avctx->priv_data;
    int r = sceAvcdecCreateDecoder(SCE_VIDEODEC_TYPE_HW_AVCDEC, &s->ctrl, &s->query);

    /* Exactly 0: the app imports the library weakly, and a stub left
     * unresolved does not return a negative error (D-062). */
    if (r != 0) {
        av_log(avctx, AV_LOG_ERROR, "SceAvcdec: sceAvcdecCreateDecoder %ux%u, %u reference frames: 0x%08x\n",
               s->query.horizontal, s->query.vertical, s->query.numOfRefFrames, (unsigned)r);
        return AVERROR_EXTERNAL;
    }
    s->created = 1;
    return 0;
}

static void delete_decoder(VitaAvcdecContext *s)
{
    if (s->created) {
        sceAvcdecDeleteDecoder(&s->ctrl);
        s->created = 0;
    }
}

static av_cold int vita_close(AVCodecContext *avctx)
{
    VitaAvcdecContext *s = avctx->priv_data;

    if (s->copies > 0) {
        av_log(avctx, AV_LOG_INFO,
               "SceAvcdec: %u pictures %dx%d: hardware decode %.1f ms per call (%u calls), copy out %.1f ms per "
               "picture (%s)\n", s->copies, avctx->width, avctx->height,
               s->hw_calls ? s->hw_us / 1000.0 / s->hw_calls : 0.0, s->hw_calls, s->copy_us / 1000.0 / s->copies,
               copy_names[s->copy_method]);
    }
    delete_decoder(s);
    block_free(&s->frame_uid);
    block_free(&s->out_uid);
    block_free(&s->es_uid);
    av_packet_free(&s->pkt);
    if (s->lib_held) {
        ff_mutex_lock(&lib_lock);
        if (--lib_users == 0) {
            sceVideodecTermLibrary(SCE_VIDEODEC_TYPE_HW_AVCDEC);
        }
        ff_mutex_unlock(&lib_lock);
        s->lib_held = 0;
    }
    return 0;
}

static av_cold int vita_init(AVCodecContext *avctx)
{
    VitaAvcdecContext *s = avctx->priv_data;
    H264ParamSets ps = { 0 };
    const SPS *sps = NULL;
    SceAvcdecDecoderInfo info = { 0 };
    int is_avc = 0, nal_length_size = 0;
    int refs, width, height, r, i;

    s->frame_uid = s->out_uid = s->es_uid = -1;
    s->last_pts = AV_NOPTS_VALUE;

    if (avctx->extradata_size <= 0) {
        av_log(avctx, AV_LOG_INFO, "SceAvcdec: no SPS in the stream header; software decoding\n");
        return AVERROR(ENOSYS);
    }
    r = ff_h264_decode_extradata(avctx->extradata, avctx->extradata_size, &ps, &is_avc, &nal_length_size,
                                 avctx->err_recognition, avctx);
    for (i = 0; r >= 0 && i < MAX_SPS_COUNT && sps == NULL; i++) {
        sps = ps.sps_list[i];
    }
    if (sps == NULL) {
        ff_h264_ps_uninit(&ps);
        av_log(avctx, AV_LOG_INFO, "SceAvcdec: the stream header has no usable SPS; software decoding\n");
        return AVERROR(ENOSYS);
    }
    s->coded_w = sps->mb_width * 16;
    s->coded_h = sps->mb_height * 16;
    s->crop_left = sps->crop_left;
    s->crop_top = sps->crop_top;
    width = s->coded_w - sps->crop_left - sps->crop_right;
    height = s->coded_h - sps->crop_top - sps->crop_bottom;
    refs = FFMAX(sps->ref_frame_count, sps->bitstream_restriction_flag ? sps->num_reorder_frames : 0) + 1;
    refs = av_clip(refs, 2, 16);
    if (sps->bit_depth_luma != 8 || sps->chroma_format_idc != 1 || !sps->frame_mbs_only_flag ||
        (sps->profile_idc != 66 && sps->profile_idc != 77 && sps->profile_idc != 100) || s->coded_w > 1920 ||
        s->coded_h > 1088 || s->coded_w * s->coded_h > MAX_AREA) {
        av_log(avctx, AV_LOG_INFO,
               "SceAvcdec: %dx%d, profile %d, %d-bit, chroma %d, %s: not for the hardware (8-bit 4:2:0 "
               "progressive Baseline/Main/High up to 1280x720 in area); software decoding\n",
               width, height, sps->profile_idc, sps->bit_depth_luma, sps->chroma_format_idc,
               sps->frame_mbs_only_flag ? "progressive" : "interlaced");
        ff_h264_ps_uninit(&ps);
        return AVERROR(ENOSYS);
    }
    ff_h264_ps_uninit(&ps);

    /* The library is set up once for all decoders, sized by the first. */
    ff_mutex_lock(&lib_lock);
    if (lib_users == 0) {
        SceVideodecQueryInitInfoHwAvcdec init = { 0 };

        init.size = sizeof(init);
        init.horizontal = s->coded_w;
        init.vertical = s->coded_h;
        init.numOfRefFrames = refs;
        init.numOfStreams = LIB_STREAMS;
        r = sceVideodecInitLibrary(SCE_VIDEODEC_TYPE_HW_AVCDEC, &init);
        if (r != 0) { /* exactly 0, as in create_decoder() */
            ff_mutex_unlock(&lib_lock);
            av_log(avctx, AV_LOG_ERROR, "SceAvcdec: sceVideodecInitLibrary %dx%d: 0x%08x\n", s->coded_w, s->coded_h,
                   (unsigned)r);
            return AVERROR_EXTERNAL;
        }
        lib_w = s->coded_w;
        lib_h = s->coded_h;
        lib_refs = refs;
    } else if (s->coded_w > lib_w || s->coded_h > lib_h || refs > lib_refs) {
        ff_mutex_unlock(&lib_lock);
        av_log(avctx, AV_LOG_INFO, "SceAvcdec: in use for %dx%d; %dx%d gets software decoding\n", lib_w, lib_h,
               s->coded_w, s->coded_h);
        return AVERROR(ENOSYS);
    }
    lib_users++;
    s->lib_held = 1;
    ff_mutex_unlock(&lib_lock);

    s->query.horizontal = s->coded_w;
    s->query.vertical = s->coded_h;
    s->query.numOfRefFrames = refs;
    r = sceAvcdecQueryDecoderMemSize(SCE_VIDEODEC_TYPE_HW_AVCDEC, &s->query, &info);
    if (r != 0 || info.frameMemSize == 0) { /* exactly 0, as in create_decoder() */
        av_log(avctx, AV_LOG_ERROR, "SceAvcdec: sceAvcdecQueryDecoderMemSize: 0x%08x\n", (unsigned)r);
        return AVERROR_EXTERNAL;
    }
    s->ctrl.frameBuf.pBuf = block_alloc(avctx, "avcdec_frames", info.frameMemSize, &s->frame_uid);
    s->ctrl.frameBuf.size = info.frameMemSize;
    s->out_size = s->yuv ? (size_t)s->coded_w * s->coded_h * 3 / 2 : (size_t)s->coded_w * s->coded_h * 4;
    s->out = block_alloc(avctx, "avcdec_picture", s->out_size, &s->out_uid);
    s->es_size = PHYCONT_ALIGN;
    s->es = block_alloc(avctx, "avcdec_es", s->es_size, &s->es_uid);
    s->pkt = av_packet_alloc();
    if (s->ctrl.frameBuf.pBuf == NULL || s->out == NULL || s->es == NULL || s->pkt == NULL) {
        return AVERROR(ENOMEM);
    }
    r = create_decoder(avctx);
    if (r < 0) {
        return r;
    }

    avctx->pix_fmt = s->yuv ? AV_PIX_FMT_YUV420P : AV_PIX_FMT_RGBA;
    avctx->coded_width = s->coded_w;
    avctx->coded_height = s->coded_h;
    r = ff_set_dimensions(avctx, width, height);
    if (r < 0) {
        return r;
    }
    av_log(avctx, AV_LOG_INFO, "SceAvcdec: %dx%d (coded %dx%d), %d reference frames, %u KiB frame memory, %s output\n",
           width, height, s->coded_w, s->coded_h, refs, info.frameMemSize >> 10, s->yuv ? "YUV 4:2:0" : "RGBA");
    return 0;
}

static void setup_picture(VitaAvcdecContext *s, SceAvcdecPicture *pic)
{
    memset(pic, 0, sizeof(*pic));
    pic->size = sizeof(*pic);
    pic->frame.pixelType = s->yuv ? SCE_AVCDEC_PIXELFORMAT_YUV420_RASTER : SCE_AVCDEC_PIXELFORMAT_RGBA8888;
    pic->frame.framePitch = s->coded_w;
    pic->frame.frameWidth = s->coded_w;
    pic->frame.frameHeight = s->coded_h;
    pic->frame.pPicture[0] = s->out;
    if (!s->yuv) {
        pic->frame.opt.rgba.alpha = 0xFF;
    }
}

static int grow_es(AVCodecContext *avctx, size_t need)
{
    VitaAvcdecContext *s = avctx->priv_data;

    block_free(&s->es_uid);
    s->es_size = VITA_ALIGN(need, PHYCONT_ALIGN);
    s->es = block_alloc(avctx, "avcdec_es", s->es_size, &s->es_uid);
    return s->es ? 0 : AVERROR(ENOMEM);
}

static int output_picture(AVCodecContext *avctx, AVFrame *frame, const SceAvcdecPicture *pic)
{
    VitaAvcdecContext *s = avctx->priv_data;
    int y, r = ff_get_buffer(avctx, frame, 0);
    int method = copy_method_now(s);
    uint64_t t0 = now_us();

    if (r < 0) {
        return r;
    }
    if (!s->yuv) {
        const uint8_t *src = s->out + ((size_t)s->crop_top * s->coded_w + s->crop_left) * 4;
        size_t row = (size_t)avctx->width * 4;
        uint64_t t_copy;

        copy_rows(method, frame->data[0], frame->linesize[0], src, (size_t)s->coded_w * 4, row, avctx->height);
        t_copy = now_us() - t0; /* the check below is not part of the copy's time */
        copy_check(avctx, method, frame->data[0], frame->linesize[0], src, (size_t)s->coded_w * 4, row,
                   avctx->height);
        copy_done(avctx, method, t_copy);
        if (!s->alpha_checked) {
            s->alpha_checked = 1;
            s->force_alpha = frame->data[0][3] != 0xFF;
            if (s->force_alpha) {
                av_log(avctx, AV_LOG_INFO, "SceAvcdec: RGBA alpha is %d, forcing 255\n", frame->data[0][3]);
            }
        }
        if (s->force_alpha) {
            for (y = 0; y < avctx->height; y++) {
                uint8_t *p = frame->data[0] + (size_t)y * frame->linesize[0];
                int x;

                for (x = 3; x < avctx->width * 4; x += 4) {
                    p[x] = 0xFF;
                }
            }
        }
    } else {
        const uint8_t *py = s->out;
        const uint8_t *pu = py + (size_t)s->coded_w * s->coded_h;
        const uint8_t *pv = pu + (size_t)(s->coded_w / 2) * (s->coded_h / 2);
        uint64_t t_copy;
        int p;

        for (p = 0; p < 3; p++) {
            const uint8_t *src = p == 0 ? py : (p == 1 ? pu : pv);
            int sub = p ? 1 : 0;
            int pitch = s->coded_w >> sub;
            int w = (avctx->width + sub) >> sub, h = (avctx->height + sub) >> sub;

            src += (size_t)(s->crop_top >> sub) * pitch + (s->crop_left >> sub);
            copy_rows(method, frame->data[p], frame->linesize[p], src, pitch, w, h);
        }
        t_copy = now_us() - t0;
        for (p = 0; p < 3; p++) {
            const uint8_t *src = p == 0 ? py : (p == 1 ? pu : pv);
            int sub = p ? 1 : 0;
            int pitch = s->coded_w >> sub;
            int w = (avctx->width + sub) >> sub, h = (avctx->height + sub) >> sub;

            src += (size_t)(s->crop_top >> sub) * pitch + (s->crop_left >> sub);
            copy_check(avctx, method, frame->data[p], frame->linesize[p], src, pitch, w, h);
        }
        copy_done(avctx, method, t_copy);
    }
    frame->pts = pending_take(s, ts_get(&pic->info.pts));
    frame->pkt_dts = AV_NOPTS_VALUE;
    frame->duration = 0;
    s->last_pts = frame->pts;
    if (s->frames < 3) {
        av_log(avctx, AV_LOG_INFO, "SceAvcdec: picture %u: hardware pts %lld, given pts %lld\n", s->frames,
               (long long)ts_get(&pic->info.pts), (long long)frame->pts);
    }
    s->frames++;
    return 0;
}

static int vita_receive_frame(AVCodecContext *avctx, AVFrame *frame)
{
    VitaAvcdecContext *s = avctx->priv_data;
    SceAvcdecPicture pic, *pics[1] = { &pic };
    SceAvcdecArrayPicture arr;
    SceAvcdecAu au;
    int r;

    for (;;) {
        if (s->eof) {
            return AVERROR_EOF;
        }
        if (!s->draining) {
            r = ff_decode_get_packet(avctx, s->pkt);
            if (r == AVERROR_EOF) {
                s->draining = 1;
            } else if (r < 0) {
                return r;
            }
        }
        memset(&arr, 0, sizeof(arr));
        arr.numOfElm = 1;
        arr.pPicture = pics;
        setup_picture(s, &pic);
        if (s->draining) {
            /* Pictures held for reordering. Vita3K returns the last picture
             * again; a repeated timestamp ends the stream too. */
            r = s->stops++ < 18 ? sceAvcdecDecodeStop(&s->ctrl, &arr) : 0;
            if (r < 0 || arr.numOfOutput == 0 || (s->npending == 0 && ts_get(&pic.info.pts) == s->last_pts)) {
                s->eof = 1;
                return AVERROR_EOF;
            }
            return output_picture(avctx, frame, &pic);
        }
        if ((size_t)s->pkt->size > s->es_size && (r = grow_es(avctx, s->pkt->size)) < 0) {
            av_packet_unref(s->pkt);
            return r;
        }
        memcpy(s->es, s->pkt->data, s->pkt->size);
        memset(&au, 0, sizeof(au));
        au.es.pBuf = s->es;
        au.es.size = s->pkt->size;
        ts_set(&au.pts, s->pkt->pts);
        ts_set(&au.dts, AV_NOPTS_VALUE);
        pending_add(s, s->pkt->pts);
        av_packet_unref(s->pkt);
        {
            uint64_t t0 = now_us();

            r = sceAvcdecDecode(&s->ctrl, &au, &arr);
            s->hw_us += now_us() - t0;
            s->hw_calls++;
        }
        if (r < 0) {
            /* A damaged access unit: skip it, unless the stream keeps failing. */
            if (s->bad_aus++ < 3) {
                av_log(avctx, AV_LOG_ERROR, "SceAvcdec: sceAvcdecDecode: 0x%08x\n", (unsigned)r);
            }
            if (s->bad_aus > MAX_BAD_AUS) {
                return AVERROR_EXTERNAL;
            }
            continue;
        }
        if (arr.numOfOutput > 0) {
            return output_picture(avctx, frame, &pic);
        }
    }
}

static av_cold void vita_flush(AVCodecContext *avctx)
{
    VitaAvcdecContext *s = avctx->priv_data;

    /* No documented flush call: a fresh decoder in the same memory. */
    delete_decoder(s);
    create_decoder(avctx);
    s->npending = 0;
    s->draining = s->eof = s->stops = 0;
    s->last_pts = AV_NOPTS_VALUE;
    av_packet_unref(s->pkt);
}

#define OFFSET(x) offsetof(VitaAvcdecContext, x)
static const AVOption options[] = {
    { "yuv", "write YUV 4:2:0 instead of RGBA (Vita3K emulates only that)", OFFSET(yuv), AV_OPT_TYPE_BOOL,
      { .i64 = 0 }, 0, 1, AV_OPT_FLAG_DECODING_PARAM | AV_OPT_FLAG_VIDEO_PARAM },
    { NULL },
};

static const AVClass vita_avcdec_class = {
    .class_name = "h264_vita",
    .item_name = av_default_item_name,
    .option = options,
    .version = LIBAVUTIL_VERSION_INT,
};

const FFCodec ff_h264_vita_decoder = {
    .p.name = "h264_vita",
    CODEC_LONG_NAME("PlayStation Vita SceAvcdec H.264 decoder"),
    .p.type = AVMEDIA_TYPE_VIDEO,
    .p.id = AV_CODEC_ID_H264,
    .priv_data_size = sizeof(VitaAvcdecContext),
    .p.priv_class = &vita_avcdec_class,
    .init = vita_init,
    .close = vita_close,
    FF_CODEC_RECEIVE_FRAME_CB(vita_receive_frame),
    .flush = vita_flush,
    .bsfs = "h264_mp4toannexb",
    .p.capabilities = AV_CODEC_CAP_DELAY | AV_CODEC_CAP_AVOID_PROBING | AV_CODEC_CAP_HARDWARE,
    .caps_internal = FF_CODEC_CAP_NOT_INIT_THREADSAFE | FF_CODEC_CAP_SETS_FRAME_PROPS | FF_CODEC_CAP_INIT_CLEANUP,
    .p.wrapper_name = "vita",
};
