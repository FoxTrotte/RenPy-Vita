/*
 * Converting a game's movies to what the Vita plays in hardware; see
 * movie_convert.h.
 */
#include "assets/movie_convert.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/dict.h>
#include <libavutil/error.h>
#include <libavutil/opt.h>
#include <libswscale/swscale.h>

#define ALIGN16(x) (((x) + 15) & ~15)
#define FP_CHUNK (1024u * 1024u)
#define H264_CONSTRAINED (1 << 9)

static double mono_seconds(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void set_err(char *err, size_t len, const char *what, int code)
{
    char buf[96];

    if (err == NULL || len == 0) {
        return;
    }
    if (code < 0) {
        av_strerror(code, buf, sizeof(buf));
        snprintf(err, len, "%s: %s", what, buf);
    } else {
        snprintf(err, len, "%s", what);
    }
}

int movie_probe(const char *path, MovieInfo *info, char *err, size_t err_len)
{
    AVFormatContext *in = NULL;
    int r, i, v;

    memset(info, 0, sizeof(*info));
    info->profile = -99;
    info->pix_fmt = -1;
    r = avformat_open_input(&in, path, NULL, NULL);
    if (r < 0) {
        set_err(err, err_len, "cannot open", r);
        return r;
    }
    r = avformat_find_stream_info(in, NULL);
    if (r < 0) {
        set_err(err, err_len, "cannot read the stream headers", r);
        avformat_close_input(&in);
        return r;
    }
    v = av_find_best_stream(in, AVMEDIA_TYPE_VIDEO, -1, -1, NULL, 0);
    for (i = 0; i < (int)in->nb_streams; i++) {
        if (in->streams[i]->codecpar->codec_type == AVMEDIA_TYPE_AUDIO) {
            info->audio_streams++;
        }
    }
    if (v >= 0) {
        const AVCodecParameters *p = in->streams[v]->codecpar;

        info->has_video = 1;
        snprintf(info->codec, sizeof(info->codec), "%s", avcodec_get_name(p->codec_id));
        info->width = p->width;
        info->height = p->height;
        info->profile = p->profile;
        info->pix_fmt = p->format;
        info->interlaced = p->field_order != AV_FIELD_UNKNOWN && p->field_order != AV_FIELD_PROGRESSIVE;
    }
    if (in->duration > 0) {
        info->duration = (double)in->duration / AV_TIME_BASE;
    } else if (v >= 0 && in->streams[v]->duration > 0) {
        info->duration = in->streams[v]->duration * av_q2d(in->streams[v]->time_base);
    }
    avformat_close_input(&in);
    return 0;
}

int movie_plays_in_hardware(const MovieInfo *m)
{
    int base = m->profile & ~H264_CONSTRAINED;

    return m->has_video && strcmp(m->codec, "h264") == 0 && (base == 66 || base == 77 || base == 100) &&
           (m->pix_fmt == AV_PIX_FMT_YUV420P || m->pix_fmt == AV_PIX_FMT_YUVJ420P) && !m->interlaced &&
           m->width > 0 && m->height > 0 && ALIGN16(m->width) <= 1920 && ALIGN16(m->height) <= 1088 &&
           ALIGN16(m->width) * ALIGN16(m->height) <= 1280 * 720;
}

void movie_fit(int w, int h, int max_w, int max_h, int *out_w, int *out_h)
{
    double s = 1.0;

    if (w <= 0 || h <= 0) {
        *out_w = *out_h = 0;
        return;
    }
    if (w > max_w || h > max_h) {
        double sw = (double)max_w / w, sh = (double)max_h / h;

        s = sw < sh ? sw : sh;
    }
    *out_w = ((int)(w * s + 0.5)) & ~1;
    *out_h = ((int)(h * s + 0.5)) & ~1;
    if (*out_w < 2) {
        *out_w = 2;
    }
    if (*out_h < 2) {
        *out_h = 2;
    }
}

uint64_t movie_fingerprint(const char *path, uint64_t size)
{
    uint64_t h = 14695981039346656037ull;
    unsigned char *buf;
    uint64_t head, tail_start;
    FILE *f;
    size_t i, n;
    int part;

    buf = (unsigned char *)malloc(FP_CHUNK);
    f = fopen(path, "rb");
    if (buf == NULL || f == NULL) {
        free(buf);
        if (f != NULL) {
            fclose(f);
        }
        return 0;
    }
    for (i = 0; i < 8; i++) {
        h ^= (unsigned char)(size >> (8 * i));
        h *= 1099511628211ull;
    }
    head = size < FP_CHUNK ? size : FP_CHUNK;
    tail_start = size > FP_CHUNK && size - FP_CHUNK > head ? size - FP_CHUNK : head;
    for (part = 0; part < 2; part++) {
        uint64_t off = part == 0 ? 0 : tail_start, len = part == 0 ? head : size - tail_start;

        if (len == 0) {
            continue;
        }
        if (fseeko(f, (off_t)off, SEEK_SET) != 0 || (n = fread(buf, 1, (size_t)len, f)) != (size_t)len) {
            free(buf);
            fclose(f);
            return 0;
        }
        for (i = 0; i < n; i++) {
            h ^= buf[i];
            h *= 1099511628211ull;
        }
    }
    free(buf);
    fclose(f);
    return h == 0 ? 1 : h;
}

void movie_cache_name(const char *game_path, char out[21])
{
    uint64_t h = 14695981039346656037ull;
    const unsigned char *p;

    for (p = (const unsigned char *)game_path; *p; p++) {
        h = (h ^ *p) * 1099511628211ull;
    }
    snprintf(out, 21, "%016llx.mkv", (unsigned long long)h);
}

typedef struct {
    AVFormatContext *in, *out;
    AVCodecContext *dec, *enc;
    struct SwsContext *sws;
    AVFrame *frame, *scaled;
    AVPacket *pkt;
    AVStream *ivst, *ovst;
    int vindex;
    int *map;
    int64_t last_pts;
    int64_t start_pts;
    long frames;
    double total, last_progress;
    const MovieConvertOptions *o;
    MovieConvertResult *res;
} Conv;

static int write_encoded(Conv *c)
{
    int r;

    for (;;) {
        r = avcodec_receive_packet(c->enc, c->pkt);
        if (r == AVERROR(EAGAIN) || r == AVERROR_EOF) {
            return 0;
        }
        if (r < 0) {
            set_err(c->res->error, sizeof(c->res->error), "encoder", r);
            return r;
        }
        av_packet_rescale_ts(c->pkt, c->enc->time_base, c->ovst->time_base);
        c->pkt->stream_index = c->ovst->index;
        r = av_interleaved_write_frame(c->out, c->pkt);
        if (r < 0) {
            set_err(c->res->error, sizeof(c->res->error), "writing the video", r);
            return r;
        }
    }
}

static int encode_frame(Conv *c, AVFrame *f)
{
    int64_t pts;
    int r;

    if (f == NULL) {
        r = avcodec_send_frame(c->enc, NULL);
        return r < 0 && r != AVERROR_EOF ? r : write_encoded(c);
    }
    if (c->sws == NULL) {
        c->sws = sws_getContext(f->width, f->height, f->format, c->enc->width, c->enc->height, AV_PIX_FMT_YUV420P,
                                SWS_BICUBIC, NULL, NULL, NULL);
        if (c->sws == NULL) {
            set_err(c->res->error, sizeof(c->res->error), "no scaler for this picture format", 0);
            return AVERROR(EINVAL);
        }
    }
    r = av_frame_make_writable(c->scaled);
    if (r < 0) {
        return r;
    }
    sws_scale(c->sws, (const uint8_t *const *)f->data, f->linesize, 0, f->height, c->scaled->data,
              c->scaled->linesize);
    pts = f->best_effort_timestamp;
    if (pts == AV_NOPTS_VALUE) {
        pts = c->last_pts == AV_NOPTS_VALUE ? 0 : c->last_pts + 1;
    }
    if (c->last_pts != AV_NOPTS_VALUE && pts <= c->last_pts) {
        pts = c->last_pts + 1; /* x264 needs strictly increasing timestamps */
    }
    if (c->start_pts == AV_NOPTS_VALUE) {
        c->start_pts = pts;
    }
    c->last_pts = pts;
    c->scaled->pts = pts;
    c->scaled->pict_type = AV_PICTURE_TYPE_NONE;
    r = avcodec_send_frame(c->enc, c->scaled);
    if (r < 0) {
        set_err(c->res->error, sizeof(c->res->error), "encoder", r);
        return r;
    }
    c->frames++;
    if (c->o->progress != NULL) {
        double now = mono_seconds();

        if (now - c->last_progress >= 0.5) {
            c->last_progress = now;
            c->o->progress(c->o->progress_ctx, (pts - c->start_pts) * av_q2d(c->ivst->time_base), c->total, c->frames);
        }
    }
    return write_encoded(c);
}

static int decode_packet(Conv *c, const AVPacket *p)
{
    int r = avcodec_send_packet(c->dec, p);

    if (r < 0 && r != AVERROR_EOF) {
        /* A damaged packet: keep going, as a player would. */
        return 0;
    }
    for (;;) {
        r = avcodec_receive_frame(c->dec, c->frame);
        if (r == AVERROR(EAGAIN) || r == AVERROR_EOF) {
            return 0;
        }
        if (r < 0) {
            return 0;
        }
        r = encode_frame(c, c->frame);
        av_frame_unref(c->frame);
        if (r < 0) {
            return r;
        }
    }
}

static int open_all(Conv *c, const char *src, const char *dst)
{
    const MovieConvertOptions *o = c->o;
    const AVCodec *dc, *ec;
    AVDictionary *eo = NULL;
    char num[16];
    int r, i, ow, oh;

    r = avformat_open_input(&c->in, src, NULL, NULL);
    if (r < 0) {
        set_err(c->res->error, sizeof(c->res->error), "cannot open the movie", r);
        return r;
    }
    r = avformat_find_stream_info(c->in, NULL);
    if (r < 0) {
        set_err(c->res->error, sizeof(c->res->error), "cannot read the movie's headers", r);
        return r;
    }
    c->vindex = av_find_best_stream(c->in, AVMEDIA_TYPE_VIDEO, -1, -1, NULL, 0);
    if (c->vindex < 0) {
        set_err(c->res->error, sizeof(c->res->error), "no video stream", 0);
        return AVERROR_STREAM_NOT_FOUND;
    }
    c->ivst = c->in->streams[c->vindex];
    c->total = c->in->duration > 0 ? (double)c->in->duration / AV_TIME_BASE
                                    : (c->ivst->duration > 0 ? c->ivst->duration * av_q2d(c->ivst->time_base) : 0.0);

    dc = avcodec_find_decoder(c->ivst->codecpar->codec_id);
    if (dc == NULL) {
        set_err(c->res->error, sizeof(c->res->error), "no decoder for this movie's video", 0);
        return AVERROR_DECODER_NOT_FOUND;
    }
    c->dec = avcodec_alloc_context3(dc);
    avcodec_parameters_to_context(c->dec, c->ivst->codecpar);
    c->dec->pkt_timebase = c->ivst->time_base;
    c->dec->thread_count = o->threads;
    c->dec->thread_type = FF_THREAD_FRAME | FF_THREAD_SLICE;
    r = avcodec_open2(c->dec, dc, NULL);
    if (r < 0) {
        set_err(c->res->error, sizeof(c->res->error), "cannot open the video decoder", r);
        return r;
    }

    r = avformat_alloc_output_context2(&c->out, NULL, "matroska", dst);
    if (r < 0 || c->out == NULL) {
        set_err(c->res->error, sizeof(c->res->error), "no Matroska writer", r);
        return r < 0 ? r : AVERROR_MUXER_NOT_FOUND;
    }
    ec = avcodec_find_encoder_by_name("libx264");
    if (ec == NULL) {
        set_err(c->res->error, sizeof(c->res->error), "no H.264 encoder (libx264) in this build", 0);
        return AVERROR_ENCODER_NOT_FOUND;
    }
    movie_fit(c->dec->width, c->dec->height, o->max_width, o->max_height, &ow, &oh);
    c->enc = avcodec_alloc_context3(ec);
    c->enc->width = ow;
    c->enc->height = oh;
    c->enc->pix_fmt = AV_PIX_FMT_YUV420P;
    c->enc->time_base = c->ivst->time_base;
    c->enc->framerate = av_guess_frame_rate(c->in, c->ivst, NULL);
    c->enc->sample_aspect_ratio = c->dec->sample_aspect_ratio;
    c->enc->color_range = AVCOL_RANGE_MPEG;
    c->enc->colorspace = c->dec->colorspace;
    c->enc->color_primaries = c->dec->color_primaries;
    c->enc->color_trc = c->dec->color_trc;
    c->enc->thread_count = o->threads;
    if (c->out->oformat->flags & AVFMT_GLOBALHEADER) {
        c->enc->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    }
    snprintf(num, sizeof(num), "%d", o->crf);
    av_dict_set(&eo, "preset", o->preset, 0);
    av_dict_set(&eo, "crf", num, 0);
    av_dict_set(&eo, "profile", "high", 0);
    r = avcodec_open2(c->enc, ec, &eo);
    av_dict_free(&eo);
    if (r < 0) {
        set_err(c->res->error, sizeof(c->res->error), "cannot open the H.264 encoder", r);
        return r;
    }
    c->ovst = avformat_new_stream(c->out, NULL);
    if (c->ovst == NULL) {
        return AVERROR(ENOMEM);
    }
    avcodec_parameters_from_context(c->ovst->codecpar, c->enc);
    c->ovst->time_base = c->enc->time_base;

    c->map = calloc(c->in->nb_streams, sizeof(int));
    if (c->map == NULL) {
        return AVERROR(ENOMEM);
    }
    for (i = 0; i < (int)c->in->nb_streams; i++) {
        AVStream *ist = c->in->streams[i], *ost;

        c->map[i] = -1;
        if (ist->codecpar->codec_type != AVMEDIA_TYPE_AUDIO) {
            continue;
        }
        ost = avformat_new_stream(c->out, NULL);
        if (ost == NULL || avcodec_parameters_copy(ost->codecpar, ist->codecpar) < 0) {
            return AVERROR(ENOMEM);
        }
        ost->codecpar->codec_tag = 0;
        ost->time_base = ist->time_base;
        av_dict_copy(&ost->metadata, ist->metadata, 0);
        c->map[i] = ost->index;
    }
    r = avio_open(&c->out->pb, dst, AVIO_FLAG_WRITE);
    if (r < 0) {
        set_err(c->res->error, sizeof(c->res->error), "cannot create the converted file", r);
        return r;
    }
    r = avformat_write_header(c->out, NULL);
    if (r < 0) {
        set_err(c->res->error, sizeof(c->res->error), "cannot write the converted file", r);
        return r;
    }
    c->frame = av_frame_alloc();
    c->scaled = av_frame_alloc();
    c->pkt = av_packet_alloc();
    if (c->frame == NULL || c->scaled == NULL || c->pkt == NULL) {
        return AVERROR(ENOMEM);
    }
    c->scaled->format = AV_PIX_FMT_YUV420P;
    c->scaled->width = ow;
    c->scaled->height = oh;
    r = av_frame_get_buffer(c->scaled, 0);
    c->res->out_width = ow;
    c->res->out_height = oh;
    return r;
}

static void close_all(Conv *c)
{
    if (c->out != NULL) {
        if (c->out->pb != NULL) {
            avio_closep(&c->out->pb);
        }
        avformat_free_context(c->out);
    }
    avcodec_free_context(&c->enc);
    avcodec_free_context(&c->dec);
    avformat_close_input(&c->in);
    sws_freeContext(c->sws);
    av_frame_free(&c->frame);
    av_frame_free(&c->scaled);
    av_packet_free(&c->pkt);
    free(c->map);
}

int movie_convert(const char *src, const char *dst, const MovieConvertOptions *o, MovieConvertResult *res)
{
    Conv c;
    AVPacket *in_pkt = NULL;
    int r, cancelled = 0;

    memset(res, 0, sizeof(*res));
    memset(&c, 0, sizeof(c));
    c.o = o;
    c.res = res;
    c.last_pts = c.start_pts = AV_NOPTS_VALUE;
    r = open_all(&c, src, dst);
    in_pkt = av_packet_alloc();
    if (r >= 0 && in_pkt == NULL) {
        r = AVERROR(ENOMEM);
    }
    while (r >= 0) {
        if (o->cancel != NULL && *o->cancel) {
            cancelled = 1;
            break;
        }
        r = av_read_frame(c.in, in_pkt);
        if (r == AVERROR_EOF) {
            r = 0;
            break;
        }
        if (r < 0) {
            set_err(res->error, sizeof(res->error), "reading the movie", r);
            break;
        }
        if (in_pkt->stream_index == c.vindex) {
            r = decode_packet(&c, in_pkt);
        } else if (in_pkt->stream_index < (int)c.in->nb_streams && c.map[in_pkt->stream_index] >= 0) {
            AVStream *ist = c.in->streams[in_pkt->stream_index];
            AVStream *ost = c.out->streams[c.map[in_pkt->stream_index]];

            av_packet_rescale_ts(in_pkt, ist->time_base, ost->time_base);
            in_pkt->stream_index = ost->index;
            in_pkt->pos = -1;
            r = av_interleaved_write_frame(c.out, in_pkt);
            if (r < 0) {
                set_err(res->error, sizeof(res->error), "writing the audio", r);
            }
        }
        av_packet_unref(in_pkt);
    }
    if (r >= 0 && !cancelled) {
        r = decode_packet(&c, NULL); /* the decoder's last frames */
        if (r >= 0) {
            r = encode_frame(&c, NULL); /* the encoder's last packets */
        }
        if (r >= 0) {
            r = av_write_trailer(c.out);
            if (r < 0) {
                set_err(res->error, sizeof(res->error), "finishing the converted file", r);
            }
        }
    }
    res->frames = c.frames;
    if (c.last_pts != AV_NOPTS_VALUE && c.ivst != NULL) {
        res->duration = (c.last_pts - c.start_pts) * av_q2d(c.ivst->time_base);
    }
    av_packet_free(&in_pkt);
    close_all(&c);
    if (cancelled || r < 0) {
        /* FFmpeg URLs may carry "file:" (on the Vita, "ux0:..." would
         * otherwise read as a protocol name); remove() wants the path. */
        remove(strncmp(dst, "file:", 5) == 0 ? dst + 5 : dst);
        return cancelled ? MOVIE_CONVERT_CANCELLED : r;
    }
    return 0;
}
