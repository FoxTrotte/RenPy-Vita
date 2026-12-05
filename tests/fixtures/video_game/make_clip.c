/*
 * Synthetic movie clip for the RenPy-Vita video fixture (TEST_REPORT 7bv).
 *
 *   make_clip OUT ENCODER WIDTH HEIGHT SECONDS FPS KBPS [audio]
 *
 * OUT's extension picks the container (.webm, .ogv, .mp4); ENCODER is an
 * FFmpeg encoder name (libvpx-vp9, libvpx, libtheora, libx264). Built and run
 * on the PC by make_fixture.sh against the system FFmpeg; never part of the
 * Vita app.
 *
 * Every frame is computed from its index only (no randomness, no input
 * files): a detailed texture panning sideways (motion the encoder can
 * predict, like a camera pan in an animated scene), a slowly changing colour
 * plasma, and two moving boxes with hard edges. It is busy enough that the
 * encoder needs about the bitrate a game's animation would, so the decode
 * cost is meaningful, and it contains nothing from any game.
 *
 * "audio" adds a stereo 48 kHz Opus track: a 440 Hz tone that steps up a
 * semitone each second (tests/host/test_movie_convert.py checks that the
 * converter copies it).
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/opt.h>

static uint32_t hash2(uint32_t x, uint32_t y)
{
    uint32_t h = x * 374761393u + y * 668265263u;

    h = (h ^ (h >> 13)) * 1274126177u;
    return h ^ (h >> 16);
}

/* Smooth value noise on a 16-pixel lattice plus a little per-pixel grain. */
static int texture(int x, int y)
{
    int cx = x >> 4, cy = y >> 4;
    int fx = x & 15, fy = y & 15;
    int a = (int)(hash2((uint32_t)cx, (uint32_t)cy) & 255);
    int b = (int)(hash2((uint32_t)cx + 1, (uint32_t)cy) & 255);
    int c = (int)(hash2((uint32_t)cx, (uint32_t)cy + 1) & 255);
    int d = (int)(hash2((uint32_t)cx + 1, (uint32_t)cy + 1) & 255);
    int top = a * (16 - fx) + b * fx;
    int bot = c * (16 - fx) + d * fx;
    int v = (top * (16 - fy) + bot * fy) >> 8;

    return v + (int)(hash2((uint32_t)x, (uint32_t)y) & 15) - 8;
}

static uint8_t clamp8(int v)
{
    return (uint8_t)(v < 16 ? 16 : (v > 235 ? 235 : v));
}

static void fill_frame(AVFrame *f, int index, int fps)
{
    double t = (double)index / fps;
    int w = f->width, h = f->height;
    int pan = (int)(t * w * 0.08); /* 8% of the width per second */
    int bx1 = (int)((0.5 + 0.4 * sin(t * 1.3)) * w), by1 = (int)((0.5 + 0.35 * cos(t * 0.9)) * h);
    int bx2 = (int)((0.5 + 0.4 * cos(t * 0.7)) * w), by2 = (int)((0.5 + 0.35 * sin(t * 1.7)) * h);
    int bs = h / 6;
    int x, y;

    for (y = 0; y < h; y++) {
        uint8_t *row = f->data[0] + (size_t)y * f->linesize[0];

        for (x = 0; x < w; x++) {
            double p = sin(x * 6.0 / w + t) + cos(y * 5.0 / h - t * 0.8);
            int v = 60 + (int)(p * 30.0) + texture(x + pan, y) / 2;

            if ((abs(x - bx1) < bs && abs(y - by1) < bs) || (abs(x - bx2) < bs / 2 && abs(y - by2) < bs / 2)) {
                v = (x + y + index * 4) & 32 ? 220 : 40;
            }
            row[x] = clamp8(v);
        }
    }
    for (y = 0; y < h / 2; y++) {
        uint8_t *u = f->data[1] + (size_t)y * f->linesize[1];
        uint8_t *v = f->data[2] + (size_t)y * f->linesize[2];

        for (x = 0; x < w / 2; x++) {
            u[x] = clamp8(128 + (int)(50.0 * sin(x * 4.0 / w + t * 0.5)));
            v[x] = clamp8(128 + (int)(50.0 * cos(y * 4.0 / h - t * 0.3)));
        }
    }
}

#define SAMPLE_RATE 48000

static int write_packets(AVCodecContext *c, AVStream *st, AVFormatContext *oc, AVFrame *frame);

/* Audio up to the end of video frame `upto` (exclusive), in the encoder's
 * frame size. */
static int write_audio(AVCodecContext *ac, AVStream *ast, AVFormatContext *oc, AVFrame *af, int64_t *next,
                       int64_t upto_samples)
{
    while (*next < upto_samples) {
        float *lr;
        int i;

        av_frame_make_writable(af);
        lr = (float *)af->data[0]; /* interleaved stereo */
        for (i = 0; i < af->nb_samples; i++) {
            double t = (double)(*next + i) / SAMPLE_RATE;
            double f = 440.0 * pow(2.0, floor(t) / 12.0);
            float v = (float)(0.2 * sin(2.0 * M_PI * f * t));

            lr[2 * i] = v;
            lr[2 * i + 1] = v;
        }
        af->pts = *next;
        *next += af->nb_samples;
        if (write_packets(ac, ast, oc, af) < 0) {
            return -1;
        }
    }
    return 0;
}

static int write_packets(AVCodecContext *c, AVStream *st, AVFormatContext *oc, AVFrame *frame)
{
    AVPacket *pkt = av_packet_alloc();
    int r = avcodec_send_frame(c, frame);

    while (r >= 0) {
        r = avcodec_receive_packet(c, pkt);
        if (r == AVERROR(EAGAIN) || r == AVERROR_EOF) {
            r = 0;
            break;
        }
        if (r < 0) {
            break;
        }
        av_packet_rescale_ts(pkt, c->time_base, st->time_base);
        pkt->stream_index = st->index;
        r = av_interleaved_write_frame(oc, pkt);
    }
    av_packet_free(&pkt);
    return r;
}

int main(int argc, char **argv)
{
    AVFormatContext *oc = NULL;
    const AVCodec *codec;
    AVCodecContext *c;
    AVDictionary *opts = NULL;
    AVStream *st;
    AVFrame *frame, *af = NULL;
    AVCodecContext *ac = NULL;
    AVStream *ast = NULL;
    int64_t next_sample = 0;
    int w, h, secs, fps, kbps, i, n;

    if (argc != 8 && !(argc == 9 && strcmp(argv[8], "audio") == 0)) {
        fprintf(stderr, "usage: %s OUT ENCODER WIDTH HEIGHT SECONDS FPS KBPS [audio]\n", argv[0]);
        return 2;
    }
    w = atoi(argv[3]);
    h = atoi(argv[4]);
    secs = atoi(argv[5]);
    fps = atoi(argv[6]);
    kbps = atoi(argv[7]);
    codec = avcodec_find_encoder_by_name(argv[2]);
    if (codec == NULL || w <= 0 || h <= 0 || (w | h) & 1 || secs <= 0 || fps <= 0 || kbps <= 0) {
        fprintf(stderr, "make_clip: bad arguments or no encoder %s\n", argv[2]);
        return 2;
    }
    if (avformat_alloc_output_context2(&oc, NULL, NULL, argv[1]) < 0 || oc == NULL) {
        fprintf(stderr, "make_clip: no container for %s\n", argv[1]);
        return 1;
    }
    st = avformat_new_stream(oc, NULL);
    c = avcodec_alloc_context3(codec);
    c->width = w;
    c->height = h;
    c->time_base = (AVRational){1, fps};
    c->framerate = (AVRational){fps, 1};
    c->pix_fmt = AV_PIX_FMT_YUV420P;
    c->bit_rate = (int64_t)kbps * 1000;
    c->gop_size = fps * 2;
    c->thread_count = 0;
    if (oc->oformat->flags & AVFMT_GLOBALHEADER) {
        c->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    }
    if (strcmp(argv[2], "libvpx-vp9") == 0 || strcmp(argv[2], "libvpx") == 0) {
        av_dict_set(&opts, "deadline", "good", 0);
        av_dict_set(&opts, "cpu-used", "4", 0);
    } else if (strcmp(argv[2], "libx264") == 0) {
        av_dict_set(&opts, "preset", "medium", 0);
        av_dict_set(&opts, "profile", "high", 0);
    }
    if (avcodec_open2(c, codec, &opts) < 0) {
        fprintf(stderr, "make_clip: cannot open encoder %s\n", argv[2]);
        return 1;
    }
    av_dict_free(&opts);
    avcodec_parameters_from_context(st->codecpar, c);
    st->time_base = c->time_base;
    if (argc == 9) {
        const AVCodec *acodec = avcodec_find_encoder_by_name("libopus");

        if (acodec == NULL) {
            fprintf(stderr, "make_clip: no libopus encoder\n");
            return 1;
        }
        ac = avcodec_alloc_context3(acodec);
        ac->sample_rate = SAMPLE_RATE;
        ac->sample_fmt = AV_SAMPLE_FMT_FLT;
        ac->bit_rate = 96000;
        ac->time_base = (AVRational){1, SAMPLE_RATE};
        av_channel_layout_default(&ac->ch_layout, 2);
        if (oc->oformat->flags & AVFMT_GLOBALHEADER) {
            ac->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
        }
        if (avcodec_open2(ac, acodec, NULL) < 0) {
            fprintf(stderr, "make_clip: cannot open libopus\n");
            return 1;
        }
        ast = avformat_new_stream(oc, NULL);
        avcodec_parameters_from_context(ast->codecpar, ac);
        ast->time_base = ac->time_base;
        af = av_frame_alloc();
        af->format = ac->sample_fmt;
        af->nb_samples = ac->frame_size;
        af->sample_rate = SAMPLE_RATE;
        av_channel_layout_copy(&af->ch_layout, &ac->ch_layout);
        av_frame_get_buffer(af, 0);
    }
    if (avio_open(&oc->pb, argv[1], AVIO_FLAG_WRITE) < 0 || avformat_write_header(oc, NULL) < 0) {
        fprintf(stderr, "make_clip: cannot write %s\n", argv[1]);
        return 1;
    }
    frame = av_frame_alloc();
    frame->format = c->pix_fmt;
    frame->width = w;
    frame->height = h;
    av_frame_get_buffer(frame, 0);
    n = secs * fps;
    for (i = 0; i < n; i++) {
        av_frame_make_writable(frame);
        fill_frame(frame, i, fps);
        frame->pts = i;
        if (write_packets(c, st, oc, frame) < 0) {
            fprintf(stderr, "make_clip: encoding failed at frame %d\n", i);
            return 1;
        }
        if (ac != NULL && write_audio(ac, ast, oc, af, &next_sample, (int64_t)(i + 1) * SAMPLE_RATE / fps) < 0) {
            fprintf(stderr, "make_clip: audio encoding failed\n");
            return 1;
        }
    }
    write_packets(c, st, oc, NULL);
    if (ac != NULL) {
        write_packets(ac, ast, oc, NULL);
        avcodec_free_context(&ac);
        av_frame_free(&af);
    }
    av_write_trailer(oc);
    avio_closep(&oc->pb);
    av_frame_free(&frame);
    avcodec_free_context(&c);
    avformat_free_context(oc);
    return 0;
}
