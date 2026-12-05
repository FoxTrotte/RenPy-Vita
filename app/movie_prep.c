/*
 * A game's movies before it starts; see movie_prep.h.
 */
#include "app/movie_prep.h"

#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>

#include <psp2/io/stat.h>
#include <psp2/kernel/threadmgr.h>

#include "assets/movie_convert.h"
#include "platform/platform.h"

#define MANIFEST_HEADER "# RenPy-Vita movie cache 1"
#define MANIFEST_NAME "movies.txt"
#define DECLINED_NAME "movies-declined.txt"
#define WALK_DEPTH 12

void stall_diag_force_new_thread_priority(int prio); /* platform/vita/stall_diag.c */
int stall_diag_main_priority(void);

static const char *const k_ext[] = {"webm", "mp4", "mkv", "ogv", "avi", "mpg", "mpeg", "m4v", NULL};
static const char *const k_verdict[] = {"hw", "conv", "todo", "fail"};

static int join(char *out, size_t cap, const char *a, const char *b)
{
    int n = snprintf(out, cap, "%s/%s", a, b);

    return n < 0 || (size_t)n >= cap ? -1 : 0;
}

static int is_movie(const char *name)
{
    const char *dot = strrchr(name, '.');
    int i;

    if (dot == NULL) {
        return 0;
    }
    for (i = 0; k_ext[i] != NULL; i++) {
        if (strcasecmp(dot + 1, k_ext[i]) == 0) {
            return 1;
        }
    }
    return 0;
}

/* mkdir -p for the directories of path (not the last component). */
static void make_parents(const char *path)
{
    char buf[GAME_PATH_MAX];
    char *p;

    snprintf(buf, sizeof(buf), "%s", path);
    for (p = buf + 1; *p; p++) {
        if (*p == '/') {
            *p = '\0';
            if (buf[strlen(buf) - 1] != ':') { /* not a device root such as "ux0:" */
                mkdir(buf, 0777);
            }
            *p = '/';
        }
    }
}

/* ---- listing ------------------------------------------------------------------ */

static void walk(MoviePlan *plan, const char *dir, const char *rel, int depth)
{
    DIR *d;
    struct dirent *de;

    if (depth > WALK_DEPTH || (d = opendir(dir)) == NULL) {
        return;
    }
    while ((de = readdir(d)) != NULL && plan->count < MOVIE_PREP_MAX) {
        char path[GAME_PATH_MAX], sub[GAME_PATH_MAX];
        struct stat st;

        if (de->d_name[0] == '.' || strchr(de->d_name, '\t') != NULL || strchr(de->d_name, '\n') != NULL) {
            continue;
        }
        /* Ren'Py's own folders under game/: not game content. */
        if (depth == 0 && (strcmp(de->d_name, "cache") == 0 || strcmp(de->d_name, "saves") == 0)) {
            continue;
        }
        if (join(path, sizeof(path), dir, de->d_name) != 0 ||
            (rel[0] ? join(sub, sizeof(sub), rel, de->d_name) : snprintf(sub, sizeof(sub), "%s", de->d_name)) < 0) {
            continue;
        }
        if (stat(path, &st) != 0) {
            /* Listed but not readable by name (TEST_REPORT 7ca): the raw code
             * says why; the movie, if it is one, is left out. */
            static int reported;
            SceIoStat raw;

            if (reported++ < 10) {
                platform_log("files: cannot read %s: sceIoGetstat 0x%08x", path, (unsigned)sceIoGetstat(path, &raw));
            }
            continue;
        }
        if (S_ISDIR(st.st_mode)) {
            walk(plan, path, sub, depth + 1);
        } else if (S_ISREG(st.st_mode) && is_movie(de->d_name)) {
            MovieEntry *m = &plan->movies[plan->count++];

            memset(m, 0, sizeof(*m));
            snprintf(m->path, sizeof(m->path), "%s", sub);
            m->size = (uint64_t)st.st_size;
            m->mtime = (int64_t)st.st_mtime;
            m->verdict = MOVIE_TODO;
        }
    }
    closedir(d);
}

/* ---- movies.txt ---------------------------------------------------------------- */

static int parse_line(char *line, MovieEntry *m)
{
    char *f[11];
    int n = 0, v;
    char *p = line;

    line[strcspn(line, "\r\n")] = '\0';
    if (line[0] == '#' || line[0] == '\0') {
        return -1;
    }
    while (n < 11) {
        f[n++] = p;
        p = strchr(p, '\t');
        if (p == NULL) {
            break;
        }
        *p++ = '\0';
    }
    if (n != 11) {
        return -1;
    }
    memset(m, 0, sizeof(*m));
    snprintf(m->path, sizeof(m->path), "%s", f[0]);
    m->size = strtoull(f[1], NULL, 10);
    m->mtime = strtoll(f[2], NULL, 10);
    m->fingerprint = strtoull(f[3], NULL, 16);
    for (v = 0; v < 4 && strcmp(f[4], k_verdict[v]) != 0; v++) {
    }
    if (v == 4) {
        return -1;
    }
    m->verdict = (MovieVerdict)v;
    snprintf(m->codec, sizeof(m->codec), "%s", f[5]);
    sscanf(f[6], "%dx%d", &m->width, &m->height);
    m->duration = strtod(f[7], NULL);
    snprintf(m->settings, sizeof(m->settings), "%s", strcmp(f[8], "-") == 0 ? "" : f[8]);
    sscanf(f[9], "%dx%d", &m->out_w, &m->out_h);
    snprintf(m->origin, sizeof(m->origin), "%s", strcmp(f[10], "-") == 0 ? "" : f[10]);
    return 0;
}

static int read_manifest(const char *cache_dir, MovieEntry **out)
{
    char path[GAME_PATH_MAX], line[GAME_PATH_MAX + 256];
    MovieEntry *list;
    FILE *f;
    int n = 0;

    *out = NULL;
    if (join(path, sizeof(path), cache_dir, MANIFEST_NAME) != 0 || (f = fopen(path, "r")) == NULL) {
        return 0;
    }
    list = (MovieEntry *)calloc(MOVIE_PREP_MAX, sizeof(MovieEntry));
    while (list != NULL && n < MOVIE_PREP_MAX && fgets(line, sizeof(line), f) != NULL) {
        if (parse_line(line, &list[n]) == 0) {
            n++;
        }
    }
    fclose(f);
    *out = list;
    return list ? n : 0;
}

static int write_manifest(const MoviePlan *plan)
{
    char path[GAME_PATH_MAX], tmp[GAME_PATH_MAX + 8];
    FILE *f;
    int i;

    if (join(path, sizeof(path), plan->cache_dir, MANIFEST_NAME) != 0) {
        return -1;
    }
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    make_parents(path);
    f = fopen(tmp, "w");
    if (f == NULL) {
        platform_log("movies: cannot write %s", tmp);
        return -1;
    }
    fprintf(f, "%s\n", MANIFEST_HEADER);
    fprintf(f, "# path\tsize\tmtime\tfingerprint\tverdict\tcodec\tWxH\tduration\tsettings\tout_WxH\torigin\n");
    for (i = 0; i < plan->count; i++) {
        const MovieEntry *m = &plan->movies[i];

        fprintf(f, "%s\t%llu\t%lld\t%016llx\t%s\t%s\t%dx%d\t%.3f\t%s\t%dx%d\t%s\n", m->path,
                (unsigned long long)m->size, (long long)m->mtime, (unsigned long long)m->fingerprint,
                k_verdict[m->verdict], m->codec[0] ? m->codec : "-", m->width, m->height, m->duration,
                m->settings[0] ? m->settings : "-", m->out_w, m->out_h, m->origin[0] ? m->origin : "-");
    }
    if (fclose(f) != 0) {
        remove(tmp);
        return -1;
    }
    remove(path);
    return rename(tmp, path);
}

static int cached_path(const MoviePlan *plan, const MovieEntry *m, char *out, size_t cap)
{
    char name[21];

    movie_cache_name(m->path, name);
    return snprintf(out, cap, "%s/movies/%s", plan->cache_dir, name) < (int)cap ? 0 : -1;
}

static int cached_copy_exists(const MoviePlan *plan, const MovieEntry *m)
{
    char path[GAME_PATH_MAX], old[GAME_PATH_MAX];
    struct stat st;

    if (cached_path(plan, m, path, sizeof(path)) != 0) {
        return 0;
    }
    if (stat(path, &st) == 0 && st.st_size > 0) {
        return 1;
    }
    /* Caches from before 7cb kept the game's folders (movies/<path>): moved
     * to the flat name, so nothing is converted twice. */
    if (snprintf(old, sizeof(old), "%s/movies/%s", plan->cache_dir, m->path) < (int)sizeof(old) &&
        stat(old, &st) == 0 && st.st_size > 0 && rename(old, path) == 0) {
        platform_log("movies: cache entry for %s renamed to the flat layout", m->path);
        return 1;
    }
    return 0;
}

/* The old line for m, if it still describes the same file. */
static const MovieEntry *still_valid(const MovieEntry *old, int n_old, MovieEntry *m, const char *game_dir)
{
    int i;

    for (i = 0; i < n_old; i++) {
        const MovieEntry *o = &old[i];
        char path[GAME_PATH_MAX];

        if (strcmp(o->path, m->path) != 0 || o->size != m->size) {
            continue;
        }
        if (o->mtime == m->mtime) {
            return o;
        }
        /* A cache made on a PC: the copy on the Vita has another mtime. */
        if (o->fingerprint != 0 && join(path, sizeof(path), game_dir, m->path) == 0) {
            m->fingerprint = movie_fingerprint(path, m->size);
            if (m->fingerprint == o->fingerprint) {
                return o;
            }
        }
        return NULL;
    }
    return NULL;
}

static uint64_t todo_signature(const MoviePlan *plan)
{
    uint64_t h = 14695981039346656037ull;
    int i;

    for (i = 0; i < plan->count; i++) {
        const MovieEntry *m = &plan->movies[i];
        const char *p;

        if (m->verdict != MOVIE_TODO) {
            continue;
        }
        for (p = m->path; *p; p++) {
            h = (h ^ (unsigned char)*p) * 1099511628211ull;
        }
        h = (h ^ m->size) * 1099511628211ull;
    }
    return h;
}

int movie_prep_plan(const GameEntry *g, MoviePlan *plan)
{
    MovieEntry *old = NULL;
    double t0 = platform_time_seconds();
    int n_old, i, probed = 0;
    char path[GAME_PATH_MAX];
    FILE *f;

    memset(plan, 0, sizeof(*plan));
    if (join(plan->game_dir, sizeof(plan->game_dir), g->base, "game") != 0 ||
        join(plan->cache_dir, sizeof(plan->cache_dir), MOVIE_CACHE_ROOT, g->folder) != 0) {
        return -1;
    }
    plan->movies = (MovieEntry *)calloc(MOVIE_PREP_MAX, sizeof(MovieEntry));
    if (plan->movies == NULL) {
        return -1;
    }
    walk(plan, plan->game_dir, "", 0);
    if (plan->count == 0) {
        return 0;
    }
    n_old = read_manifest(plan->cache_dir, &old);
    for (i = 0; i < plan->count; i++) {
        MovieEntry *m = &plan->movies[i];
        const MovieEntry *o = still_valid(old, n_old, m, plan->game_dir);

        if (o != NULL) {
            uint64_t fp = m->fingerprint ? m->fingerprint : o->fingerprint;
            int64_t mtime = m->mtime;

            *m = *o;
            m->mtime = mtime;
            m->fingerprint = fp;
            if (m->verdict == MOVIE_CONV &&
                (strcmp(m->settings, MOVIE_SETTINGS_ID) != 0 || !cached_copy_exists(plan, m))) {
                m->verdict = MOVIE_TODO;
            }
        } else {
            MovieInfo info;
            char err[200];

            probed++;
            if (snprintf(path, sizeof(path), "file:%s/%s", plan->game_dir, m->path) >= (int)sizeof(path) ||
                movie_probe(path, &info, err, sizeof(err)) != 0 || !info.has_video) {
                m->verdict = MOVIE_FAIL;
                snprintf(m->codec, sizeof(m->codec), "%s", info.has_video ? info.codec : "?");
                platform_log("movies: %s: %s", m->path, info.has_video ? err : "no video stream");
            } else {
                m->verdict = movie_plays_in_hardware(&info) ? MOVIE_HW : MOVIE_TODO;
                snprintf(m->codec, sizeof(m->codec), "%s", info.codec);
                m->width = info.width;
                m->height = info.height;
                m->duration = info.duration;
            }
        }
        switch (m->verdict) {
        case MOVIE_HW:
            plan->hw++;
            break;
        case MOVIE_CONV:
            plan->conv++;
            break;
        case MOVIE_FAIL:
            plan->fail++;
            break;
        case MOVIE_TODO:
            plan->todo++;
            plan->todo_seconds += m->duration;
            if (m->width * m->height > plan->todo_max_w * plan->todo_max_h) {
                plan->todo_max_w = m->width;
                plan->todo_max_h = m->height;
            }
            if (strstr(plan->todo_codecs, m->codec) == NULL &&
                strlen(plan->todo_codecs) + strlen(m->codec) + 3 < sizeof(plan->todo_codecs)) {
                if (plan->todo_codecs[0]) {
                    strcat(plan->todo_codecs, ", ");
                }
                strcat(plan->todo_codecs, m->codec);
            }
            break;
        }
    }
    free(old);
    write_manifest(plan);
    if (plan->todo > 0 && join(path, sizeof(path), plan->cache_dir, DECLINED_NAME) == 0 &&
        (f = fopen(path, "r")) != NULL) {
        unsigned long long sig = 0;

        if (fscanf(f, "%llx", &sig) == 1 && sig == todo_signature(plan)) {
            plan->declined = 1;
        }
        fclose(f);
    }
    platform_log("movies: %d in game/ (%d play in hardware, %d converted, %d to convert%s%s, %d failed); %d probed in "
                 "%.1f s%s",
                 plan->count, plan->hw, plan->conv, plan->todo, plan->todo ? ": " : "", plan->todo_codecs, plan->fail,
                 probed, platform_time_seconds() - t0, plan->declined ? "; converting declined before" : "");
    return 0;
}

void movie_prep_free(MoviePlan *plan)
{
    free(plan->movies);
    plan->movies = NULL;
    plan->count = 0;
}

void movie_prep_decline(const MoviePlan *plan)
{
    char path[GAME_PATH_MAX];
    FILE *f;

    if (join(path, sizeof(path), plan->cache_dir, DECLINED_NAME) != 0) {
        return;
    }
    make_parents(path);
    f = fopen(path, "w");
    if (f != NULL) {
        fprintf(f, "%016llx\n", (unsigned long long)todo_signature(plan));
        fclose(f);
    }
}

/* ---- conversion worker --------------------------------------------------------- */

static MoviePlan *g_plan;
static MovieProgress *g_prog;
static SceUID g_worker = -1;

static void on_progress(void *ctx, double done, double total, long frames)
{
    MovieProgress *p = (MovieProgress *)ctx;

    (void)total;
    p->file_done = done;
    p->frames = frames;
}

static int worker(SceSize args, void *argp)
{
    MoviePlan *plan = g_plan;
    MovieProgress *p = g_prog;
    int i, k = 0;

    (void)args;
    (void)argp;
    for (i = 0; i < plan->count && !p->cancel; i++) {
        MovieEntry *m = &plan->movies[i];
        char src[GAME_PATH_MAX + 8], dst[GAME_PATH_MAX], tmp[GAME_PATH_MAX + 16], plain[GAME_PATH_MAX];
        MovieConvertOptions o;
        MovieConvertResult res;
        const char *name;
        double t0 = platform_time_seconds();
        int r;

        if (m->verdict != MOVIE_TODO) {
            continue;
        }
        name = strrchr(m->path, '/');
        snprintf(p->current, sizeof(p->current), "%.127s", name ? name + 1 : m->path);
        p->index = k++;
        p->file_done = 0;
        p->file_total = m->duration;
        if (snprintf(plain, sizeof(plain), "%s/%s", plan->game_dir, m->path) >= (int)sizeof(plain) ||
            snprintf(src, sizeof(src), "file:%s", plain) >= (int)sizeof(src) ||
            cached_path(plan, m, dst, sizeof(dst)) != 0) {
            platform_log("movies: path too long, not converted: %s", m->path);
            continue;
        }
        snprintf(tmp, sizeof(tmp), "file:%s.part", dst);
        make_parents(dst);
        m->fingerprint = movie_fingerprint(plain, m->size);

        memset(&o, 0, sizeof(o));
        o.max_width = MOVIE_MAX_W;
        o.max_height = MOVIE_MAX_H;
        o.threads = 3;
        o.crf = MOVIE_CRF;
        o.preset = MOVIE_PRESET;
        o.cancel = &p->cancel;
        o.progress = on_progress;
        o.progress_ctx = p;
        platform_log("movies: converting %s (%s %dx%d, %.1f s)", m->path, m->codec, m->width, m->height, m->duration);
        r = movie_convert(src, tmp, &o, &res);
        if (r == 0) {
            remove(dst);
            if (rename(tmp + 5, dst) != 0) {
                r = -1;
                snprintf(res.error, sizeof(res.error), "cannot rename the converted file (errno %d)", errno);
                remove(tmp + 5);
            }
        }
        if (r == 0) {
            double secs = platform_time_seconds() - t0;

            m->verdict = MOVIE_CONV;
            snprintf(m->settings, sizeof(m->settings), "%s", MOVIE_SETTINGS_ID);
            m->out_w = res.out_width;
            m->out_h = res.out_height;
            snprintf(m->origin, sizeof(m->origin), "vita");
            p->converted++;
            platform_log("movies: converted %s to %dx%d H.264: %ld frames in %.1f s (%.1f fps, %.2fx real time)",
                         m->path, res.out_width, res.out_height, res.frames, secs, secs > 0 ? res.frames / secs : 0.0,
                         m->duration > 0 && secs > 0 ? m->duration / secs : 0.0);
        } else if (r == MOVIE_CONVERT_CANCELLED) {
            platform_log("movies: converting %s stopped by the player", m->path);
            break;
        } else {
            m->verdict = MOVIE_FAIL;
            p->failed++;
            snprintf(p->last_error, sizeof(p->last_error), "%.60s: %.130s", p->current, res.error);
            platform_log("movies: FAILED %s: %s", m->path, res.error);
        }
        p->done_seconds += m->duration;
        write_manifest(plan);
    }
    p->finished = 1;
    return sceKernelExitThread(0);
}

int movie_prep_start(MoviePlan *plan, MovieProgress *p)
{
    int prio = stall_diag_main_priority(), i;

    memset(p, 0, sizeof(*p));
    for (i = 0; i < plan->count; i++) {
        if (plan->movies[i].verdict == MOVIE_TODO) {
            p->total++;
            p->total_seconds += plan->movies[i].duration;
        }
    }
    p->started = platform_time_seconds();
    {
        char declined[GAME_PATH_MAX];

        if (join(declined, sizeof(declined), plan->cache_dir, DECLINED_NAME) == 0) {
            remove(declined); /* converting now overrides "play without converting" */
        }
    }
    g_plan = plan;
    g_prog = p;
    /* Below the UI thread: the worker and every thread FFmpeg and x264 make. */
    stall_diag_force_new_thread_priority(prio > 0 && prio < 0xbf ? prio + 1 : 0);
    g_worker = sceKernelCreateThread("movie_convert", worker, prio > 0 && prio < 0xbf ? prio + 1 : 0x10000101,
                                     1024 * 1024, 0, 0, NULL);
    if (g_worker < 0 || sceKernelStartThread(g_worker, 0, NULL) < 0) {
        stall_diag_force_new_thread_priority(0);
        platform_log("movies: cannot start the conversion thread (0x%08x)", (unsigned)g_worker);
        return -1;
    }
    platform_log("movies: converting %d on the Vita (%.0f s of movie), threads at priority 0x%x", p->total,
                 p->total_seconds, prio + 1);
    return 0;
}

void movie_prep_join(void)
{
    if (g_worker >= 0) {
        sceKernelWaitThreadEnd(g_worker, NULL, NULL);
        sceKernelDeleteThread(g_worker);
        g_worker = -1;
    }
    stall_diag_force_new_thread_priority(0);
}
