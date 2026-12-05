/*
 * A game's movies before it starts (milestone 23, D-059, TEST_REPORT 7bz).
 *
 * The Vita plays H.264 up to 1280x720 in hardware (D-058) and nothing else
 * smoothly. Before a game starts, the launcher lists its loose movie files
 * (under game/), and sorts them:
 *   hw    plays in hardware as it is;
 *   conv  converted (assets/movie_convert.c) into the game's cache;
 *   todo  needs converting, not converted yet;
 *   fail  conversion failed (the original plays, slowly).
 * The game's own files are never changed. Converted copies live in
 *   ux0:data/RenPy-Vita/cache/<game folder>/movies/<movie_cache_name(path)>
 * (flat: a hash of the path under game/, so the cache never nests deeper than
 * the Vita reads; until 7cb they kept the game's folders, and are renamed)
 * listed in ux0:data/RenPy-Vita/cache/<game folder>/movies.txt; Ren'Py
 * opens them instead of the originals (vita_launcher.py, through
 * config.file_open_callback). tools/convert_movies.py writes the same cache
 * on a PC.
 *
 * movies.txt, one movie per line, tab-separated (first line "# RenPy-Vita
 * movie cache 1"):
 *   path  size  mtime  fingerprint  verdict  codec  WxH  duration  settings  out_WxH  origin
 * fingerprint: FNV-1a 64 (hex) of the size as 8 little-endian bytes, the
 * first MiB and the last MiB of the file; it recognises a cache made on a
 * PC, where the copy's mtime differs. A line is reused while the file's size
 * and mtime (or fingerprint) and the settings are unchanged, so movies are
 * probed only once.
 */
#ifndef RENPYVITA_MOVIE_PREP_H
#define RENPYVITA_MOVIE_PREP_H

#include <stdint.h>

#include "app/game_library.h"
#include "assets/movie_convert.h" /* movie_fingerprint */

#define MOVIE_PREP_MAX 512
#define MOVIE_CACHE_ROOT "ux0:data/RenPy-Vita/cache"

typedef enum { MOVIE_HW = 0, MOVIE_CONV, MOVIE_TODO, MOVIE_FAIL } MovieVerdict;

typedef struct {
    char path[GAME_PATH_MAX]; /* under game/, '/' separators */
    uint64_t size;
    int64_t mtime;
    uint64_t fingerprint;     /* 0 = not computed */
    MovieVerdict verdict;
    char codec[32];
    int width, height;
    double duration;
    char settings[64];        /* converter settings of the cached copy */
    int out_w, out_h;
    char origin[8];           /* "vita" or "pc" */
} MovieEntry;

typedef struct {
    char game_dir[GAME_PATH_MAX];  /* <base>/game */
    char cache_dir[GAME_PATH_MAX]; /* MOVIE_CACHE_ROOT/<folder> */
    MovieEntry *movies;
    int count;
    int hw, conv, todo, fail;
    double todo_seconds;           /* movie time still to convert */
    int todo_max_w, todo_max_h;
    char todo_codecs[64];          /* "vp9, theora" */
    int declined;                  /* "play without converting" chosen for this set */
} MoviePlan;

/* Lists and sorts the game's movies, probing new or changed ones (and
 * writes movies.txt). Returns 0, or -1 when the plan cannot be made (then
 * the game simply starts). */
int movie_prep_plan(const GameEntry *game, MoviePlan *plan);
void movie_prep_free(MoviePlan *plan);

/* Remembers that the player chose to play without converting these movies;
 * the launcher asks again only when the set changes. */
void movie_prep_decline(const MoviePlan *plan);

typedef struct {
    volatile int cancel;    /* set by the UI */
    volatile int finished;  /* set by the worker */
    volatile int index;     /* movie being converted, among the todo ones (0-based) */
    volatile int total;     /* todo movies */
    volatile int converted, failed;
    volatile double done_seconds, total_seconds; /* movie time, all todo movies */
    volatile double file_done, file_total;
    volatile long frames;
    double started;         /* platform_time_seconds() */
    char current[128];      /* file name being converted */
    char last_error[200];
} MovieProgress;

/* Converts the todo movies on a worker thread (threads below the UI's).
 * plan must outlive it; poll progress->finished. Returns 0 or -1. */
int movie_prep_start(MoviePlan *plan, MovieProgress *progress);
/* Waits for the worker after it finished (or was cancelled). */
void movie_prep_join(void);

#endif
