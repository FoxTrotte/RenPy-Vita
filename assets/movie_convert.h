/*
 * Converting a game's movies to what the Vita plays in hardware (D-059,
 * TEST_REPORT 7bz).
 *
 * The Vita decodes H.264 in hardware (h264_vita, D-058) and nothing else
 * fast enough (TEST_REPORT 7bw). movie_convert() turns one movie into
 * H.264 (x264, 8-bit 4:2:0, High profile) at most MOVIE_MAX_W x MOVIE_MAX_H,
 * aspect kept, never enlarged, in a Matroska file; audio streams are copied
 * unchanged (Matroska takes any codec, so WebM's Vorbis/Opus and MP4's AAC
 * stay as they are). Timestamps are kept, so the movie runs exactly as long
 * as the original. The cache file keeps the original's name: FFmpeg probes
 * the content, not the extension.
 *
 * Portable C on FFmpeg's public API only, so tests/host/test_movie_convert.py
 * runs it on the PC; the caller (app/movie_prep.c) chooses threads, files
 * and the cache.
 */
#ifndef RENPYVITA_MOVIE_CONVERT_H
#define RENPYVITA_MOVIE_CONVERT_H

#include <stddef.h>
#include <stdint.h>

#define MOVIE_MAX_W 960
#define MOVIE_MAX_H 544
#define MOVIE_CRF 21
#define MOVIE_PRESET "veryfast"
/* Everything that changes the output; part of the cache key. */
#define MOVIE_SETTINGS_ID "h264-high-960x544-crf21-veryfast-mkv-v1"

typedef struct {
    int has_video;
    char codec[32];   /* FFmpeg codec name, e.g. "vp9", "h264" */
    int width, height;
    int profile;      /* FFmpeg profile value, or -99 when unknown */
    int pix_fmt;      /* AVPixelFormat, or -1 */
    int interlaced;
    double duration;  /* seconds; 0 when unknown */
    int audio_streams;
} MovieInfo;

/* 0, or < 0 with a message in err. */
int movie_probe(const char *path, MovieInfo *info, char *err, size_t err_len);

/* 1 when the Vita's hardware decoder plays the movie as it is (the rules of
 * platform/vita/ffmpeg/vitaavcdec.c): H.264 Baseline/Main/High, 8-bit 4:2:0,
 * progressive, at most 1920x1088 and 1280x720 in (16-aligned) area. */
int movie_plays_in_hardware(const MovieInfo *info);

/* The output size: fits in max_w x max_h with the aspect kept, never larger
 * than w x h, even numbers. */
void movie_fit(int w, int h, int max_w, int max_h, int *out_w, int *out_h);

typedef void (*MovieProgressFn)(void *ctx, double done_seconds, double total_seconds, long frames);

typedef struct {
    int max_width, max_height;
    int threads;               /* decoder and encoder threads; 0 = FFmpeg's choice */
    int crf;
    const char *preset;        /* x264 preset */
    volatile int *cancel;      /* stop when it becomes non-zero; may be NULL */
    MovieProgressFn progress;  /* about twice a second; may be NULL */
    void *progress_ctx;
} MovieConvertOptions;

typedef struct {
    int out_width, out_height;
    long frames;
    double duration;           /* seconds of movie converted */
    char error[200];
} MovieConvertResult;

/* Recognises a movie file without reading all of it: FNV-1a 64 of the size
 * (8 bytes, little-endian), the first MiB and the last MiB (no byte twice).
 * tools/convert_movies.py computes the same. 0 on a read error. */
uint64_t movie_fingerprint(const char *path, uint64_t size);

/* The converted copy's file name in the cache's movies/ folder: FNV-1a 64 of
 * the movie's path under game/ (UTF-8), 16 hex digits, ".mkv". Flat, so the
 * cache never nests deeper than the Vita reads (TEST_REPORT 7cb). out needs
 * 21 bytes. tools/convert_movies.py and vita_launcher.py name them alike. */
void movie_cache_name(const char *game_path, char out[21]);

#define MOVIE_CONVERT_CANCELLED 1

/* Converts src into dst (created or replaced; removed on failure or cancel).
 * Returns 0, MOVIE_CONVERT_CANCELLED, or < 0 with result->error set. */
int movie_convert(const char *src, const char *dst, const MovieConvertOptions *options, MovieConvertResult *result);

#endif
