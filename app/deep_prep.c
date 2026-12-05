/*
 * Game files nested deeper than the Vita opens; see deep_prep.h.
 */
#include "app/deep_prep.h"

#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#ifdef __vita__
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>

#include "platform/platform.h"
#define DEEP_LOG(...) platform_log(__VA_ARGS__)
#else
#define DEEP_LOG(...) ((void)0)
#endif

#define INDEX_NAME "deep.txt"
#define JOURNAL_NAME "deep-journal.txt"
#define STORE_DIR "deep"
#define INDEX_HEADER "# RenPy-Vita deep files 1"
#define PATH_CAP 1024
#define MAX_LIFTS 64
#define COPY_CHUNK (64 * 1024)

static const uint64_t FNV_OFFSET = 14695981039346656037ull;
static const uint64_t FNV_PRIME = 1099511628211ull;

static uint64_t fnv_str(uint64_t h, const char *s)
{
    for (; *s; s++) {
        h = (h ^ (unsigned char)*s) * FNV_PRIME;
    }
    return h;
}

static uint64_t fnv_u64(uint64_t h, uint64_t v)
{
    int i;

    for (i = 0; i < 8; i++) {
        h = (h ^ ((v >> (8 * i)) & 0xFF)) * FNV_PRIME;
    }
    return h;
}

int deep_path_depth(const char *path)
{
    const char *p = strchr(path, ':');
    int n = 0, in_name = 0;

    for (p = p ? p + 1 : path; *p; p++) {
        if (*p == '/' || *p == '\\') {
            in_name = 0;
        } else if (!in_name) {
            in_name = 1;
            n++;
        }
    }
    return n;
}

static int join(char *out, size_t cap, const char *a, const char *b)
{
    int n = snprintf(out, cap, "%s/%s", a, b);

    return n < 0 || (size_t)n >= cap ? -1 : 0;
}

/* Copies src into dst if it fits; -1 (dst untouched) if it does not. */
static int copy_fit(char *dst, size_t cap, const char *src)
{
    size_t n = strlen(src);

    if (n >= cap) {
        return -1;
    }
    memcpy(dst, src, n + 1);
    return 0;
}

static int is_dot(const char *name)
{
    return name[0] == '.' && (name[1] == '\0' || (name[1] == '.' && name[2] == '\0'));
}

/* Kind and size as the listing gives them: on the Vita readdir carries the
 * stat (no lookup, so it also works deeper than the limit); on the PC, lstat.
 * 1 directory, 0 file, -1 other. */
static int listed_kind(const char *dir, struct dirent *de, uint64_t *size)
{
#ifdef __vita__
    (void)dir;
    *size = SCE_S_ISDIR(de->d_stat.st_mode) ? 0 : (uint64_t)de->d_stat.st_size;
    return SCE_S_ISDIR(de->d_stat.st_mode) ? 1 : 0;
#else
    char path[PATH_CAP];
    struct stat st;

    *size = 0;
    if (join(path, sizeof(path), dir, de->d_name) != 0 || lstat(path, &st) != 0) {
        return -1;
    }
    if (S_ISDIR(st.st_mode)) {
        return 1;
    }
    *size = (uint64_t)st.st_size;
    return S_ISREG(st.st_mode) ? 0 : -1;
#endif
}

/* ---- scan ------------------------------------------------------------------ */

static void scan_walk(const char *dir, const char *rel, int limit, DeepScan *out, int depth_guard)
{
    DIR *d;
    struct dirent *de;
    int dir_depth = deep_path_depth(dir);

    if (depth_guard > 32 || (d = opendir(dir)) == NULL) {
        return;
    }
    while ((de = readdir(d)) != NULL) {
        char full[PATH_CAP], sub[PATH_CAP];
        uint64_t size;
        int kind;

        if (de->d_name[0] == '.' || join(full, sizeof(full), dir, de->d_name) != 0 ||
            (rel[0] ? join(sub, sizeof(sub), rel, de->d_name) : snprintf(sub, sizeof(sub), "%s", de->d_name)) < 0) {
            continue;
        }
        kind = listed_kind(dir, de, &size);
        if (dir_depth + 1 > limit) {
            /* Deeper than the Vita opens: listed (with the size readdir gives)
             * but not entered; the signature covers this first level. */
            out->signature = fnv_u64(fnv_str(out->signature, sub), size);
            out->files++;
            if (kind == 0 && out->sample[0] == '\0') {
                copy_fit(out->sample, sizeof(out->sample), full);
            }
        } else if (kind == 1) {
            scan_walk(full, sub, limit, out, depth_guard + 1);
        }
    }
    closedir(d);
}

int deep_scan(const char *game_dir, int limit, DeepScan *out)
{
    memset(out, 0, sizeof(*out));
    out->signature = FNV_OFFSET;
    scan_walk(game_dir, "", limit, out, 0);
    return out->files;
}

/* ---- index ------------------------------------------------------------------ */

int deep_store_valid(const char *cache_dir, const DeepScan *scan)
{
    char path[PATH_CAP], line[PATH_CAP + 64];
    unsigned long long sig = 0;
    int files = -1;
    FILE *f;

    if (join(path, sizeof(path), cache_dir, INDEX_NAME) != 0 || (f = fopen(path, "r")) == NULL) {
        return 0;
    }
    while (fgets(line, sizeof(line), f) != NULL) {
        if (sscanf(line, "# signature %llx %d", &sig, &files) == 2) {
            break;
        }
    }
    fclose(f);
    return files == scan->files && sig == scan->signature;
}

/* ---- journal ------------------------------------------------------------------ */

typedef struct {
    char tmp[PATH_CAP], orig[PATH_CAP];
} Lift;

typedef struct {
    const char *base, *cache_dir;
    int limit;
    Lift lifts[MAX_LIFTS];
    int n_lifts, next_tmp, copied;
    FILE *index;
    char *buf;
    char err[200];
} Build;

static int journal_write(Build *b)
{
    char path[PATH_CAP], tmp[PATH_CAP + 8];
    FILE *f;
    int i;

    if (join(path, sizeof(path), b->cache_dir, JOURNAL_NAME) != 0) {
        return -1;
    }
    if (b->n_lifts == 0) {
        remove(path);
        return 0;
    }
    snprintf(tmp, sizeof(tmp), "%s.new", path);
    f = fopen(tmp, "w");
    if (f == NULL) {
        return -1;
    }
    for (i = 0; i < b->n_lifts; i++) {
        fprintf(f, "%s\t%s\n", b->lifts[i].tmp, b->lifts[i].orig);
    }
    if (fclose(f) != 0) {
        return -1;
    }
    remove(path);
    return rename(tmp, path);
}

int deep_recover(const char *cache_dir)
{
    char path[PATH_CAP], line[2 * PATH_CAP + 8];
    Lift *lifts;
    struct stat st;
    FILE *f;
    int n = 0, i, restored = 0, failed = 0;

    if (join(path, sizeof(path), cache_dir, JOURNAL_NAME) != 0 || (f = fopen(path, "r")) == NULL) {
        return 0;
    }
    lifts = (Lift *)calloc(MAX_LIFTS, sizeof(Lift));
    while (lifts != NULL && n < MAX_LIFTS && fgets(line, sizeof(line), f) != NULL) {
        char *tab = strchr(line, '\t');

        line[strcspn(line, "\r\n")] = '\0';
        if (tab == NULL) {
            continue;
        }
        *tab = '\0';
        if (copy_fit(lifts[n].tmp, sizeof(lifts[n].tmp), line) == 0 &&
            copy_fit(lifts[n].orig, sizeof(lifts[n].orig), tab + 1) == 0) {
            n++;
        }
    }
    fclose(f);
    for (i = n - 1; lifts != NULL && i >= 0; i--) { /* innermost lift first */
        if (stat(lifts[i].tmp, &st) == 0 && stat(lifts[i].orig, &st) != 0) {
            if (rename(lifts[i].tmp, lifts[i].orig) == 0) {
                restored++;
                DEEP_LOG("deep files: put %s back after an interrupted preparation", lifts[i].orig);
            } else {
                failed++;
                DEEP_LOG("deep files: FAILED to put %s back (it is at %s)", lifts[i].orig, lifts[i].tmp);
            }
        }
    }
    free(lifts);
    if (!failed) {
        remove(path);
    }
    return failed ? -failed : restored;
}

/* ---- build ------------------------------------------------------------------- */

static int copy_file(Build *b, const char *src, const char *rel)
{
    char name[24], dst[PATH_CAP];
    uint64_t total = 0;
    FILE *in, *out;
    size_t n;

    snprintf(name, sizeof(name), "%016llx.dat", (unsigned long long)fnv_str(FNV_OFFSET, rel));
    if (snprintf(dst, sizeof(dst), "%s/%s/%s", b->cache_dir, STORE_DIR, name) >= (int)sizeof(dst)) {
        return -1;
    }
    in = fopen(src, "rb");
    if (in == NULL) {
        snprintf(b->err, sizeof(b->err), "cannot read %.150s (errno %d)", rel, errno);
        return -1;
    }
    out = fopen(dst, "wb");
    if (out == NULL) {
        fclose(in);
        snprintf(b->err, sizeof(b->err), "cannot write the copy of %.150s", rel);
        return -1;
    }
    while ((n = fread(b->buf, 1, COPY_CHUNK, in)) > 0) {
        if (fwrite(b->buf, 1, n, out) != n) {
            fclose(in);
            fclose(out);
            remove(dst);
            snprintf(b->err, sizeof(b->err), "memory card full? copying %.150s", rel);
            return -1;
        }
        total += n;
    }
    fclose(in);
    if (fclose(out) != 0) {
        remove(dst);
        return -1;
    }
    fprintf(b->index, "%s\t%llu\t%s\n", rel, (unsigned long long)total, name);
    b->copied++;
    return 0;
}

static int lift_walk(Build *b, const char *dir, const char *rel, int in_lift, int depth_guard);

/* dir sits exactly `limit` deep and holds entries: rename it somewhere
 * shallow in the game folder, copy what it holds, rename it back. */
static int lift(Build *b, const char *dir, const char *rel)
{
    Lift *l;
    struct stat st;
    int r;

    if (b->n_lifts == MAX_LIFTS) {
        snprintf(b->err, sizeof(b->err), "too many nested folders below %.150s", rel);
        return -1;
    }
    l = &b->lifts[b->n_lifts];
    do {
        snprintf(l->tmp, sizeof(l->tmp), "%s/.rvlift-%d", b->base, b->next_tmp++);
    } while (stat(l->tmp, &st) == 0);
    snprintf(l->orig, sizeof(l->orig), "%s", dir);
    b->n_lifts++;
    if (journal_write(b) != 0) {
        b->n_lifts--;
        snprintf(b->err, sizeof(b->err), "cannot write the journal");
        return -1;
    }
    if (rename(l->orig, l->tmp) != 0) {
        b->n_lifts--;
        journal_write(b);
        snprintf(b->err, sizeof(b->err), "cannot move %.150s (errno %d)", rel, errno);
        return -1;
    }
    r = lift_walk(b, l->tmp, rel, 1, 0);
    if (rename(l->tmp, l->orig) != 0) {
        snprintf(b->err, sizeof(b->err), "cannot move %.120s back (errno %d); the journal records it", rel, errno);
        return -1; /* journal kept: deep_recover() retries */
    }
    b->n_lifts--;
    journal_write(b);
    return r;
}

/* The names in dir, read completely before anything in it is renamed (a
 * listing must not change while it is read). Hidden names are left out, as
 * Ren'Py's own walk does. NULL-terminated; free with free_names(). */
static char **list_names(const char *dir)
{
    DIR *d = opendir(dir);
    struct dirent *de;
    char **names = NULL;
    size_t n = 0, cap = 0;

    if (d == NULL) {
        return NULL;
    }
    while ((de = readdir(d)) != NULL) {
        if (de->d_name[0] == '.') {
            continue;
        }
        if (n + 1 >= cap) {
            char **grown = (char **)realloc(names, (cap = cap ? cap * 2 : 32) * sizeof(char *));

            if (grown == NULL) {
                break;
            }
            names = grown;
        }
        names[n] = strdup(de->d_name);
        if (names[n] != NULL) {
            n++;
        }
    }
    closedir(d);
    if (names == NULL) {
        names = (char **)calloc(1, sizeof(char *));
    } else {
        names[n] = NULL;
    }
    return names;
}

static void free_names(char **names)
{
    size_t i;

    for (i = 0; names != NULL && names[i] != NULL; i++) {
        free(names[i]);
    }
    free(names);
}

static int lift_walk(Build *b, const char *dir, const char *rel, int in_lift, int depth_guard)
{
    char **names;
    int dir_depth = deep_path_depth(dir), r = 0;
    size_t i;

    if (depth_guard > 32 || (names = list_names(dir)) == NULL) {
        return in_lift ? -1 : 0;
    }
    for (i = 0; r == 0 && names[i] != NULL; i++) {
        char full[PATH_CAP], sub[PATH_CAP];
        struct stat st;

        if (join(full, sizeof(full), dir, names[i]) != 0 ||
            (rel[0] ? join(sub, sizeof(sub), rel, names[i]) : snprintf(sub, sizeof(sub), "%s", names[i])) < 0 ||
            stat(full, &st) != 0) {
            continue;
        }
        if (S_ISDIR(st.st_mode)) {
            if (dir_depth + 1 >= b->limit) {
                /* Its entries would be deeper than the limit. */
                DIR *probe = opendir(full);
                struct dirent *pe;
                int has_entries = 0;

                while (probe != NULL && (pe = readdir(probe)) != NULL) {
                    if (pe->d_name[0] != '.') {
                        has_entries = 1;
                        break;
                    }
                }
                if (probe != NULL) {
                    closedir(probe);
                }
                if (has_entries) {
                    r = lift(b, full, sub);
                }
            } else {
                r = lift_walk(b, full, sub, in_lift, depth_guard + 1);
            }
        } else if (S_ISREG(st.st_mode) && in_lift) {
            r = copy_file(b, full, sub);
        }
    }
    free_names(names);
    return r;
}

static void clear_store(const char *store)
{
    DIR *d = opendir(store);
    struct dirent *de;

    while (d != NULL && (de = readdir(d)) != NULL) {
        char p[PATH_CAP];

        if (!is_dot(de->d_name) && join(p, sizeof(p), store, de->d_name) == 0) {
            remove(p);
        }
    }
    if (d != NULL) {
        closedir(d);
    }
}

int deep_build(const char *base, const char *cache_dir, int limit, const DeepScan *scan, char *err, size_t err_len)
{
    char game[PATH_CAP], store[PATH_CAP], index[PATH_CAP], index_tmp[PATH_CAP + 8];
    Build *b;
    int r;

    if (join(game, sizeof(game), base, "game") != 0 || join(store, sizeof(store), cache_dir, STORE_DIR) != 0 ||
        join(index, sizeof(index), cache_dir, INDEX_NAME) != 0) {
        snprintf(err, err_len, "path too long");
        return -1;
    }
    b = (Build *)calloc(1, sizeof(Build));
    if (b == NULL || (b->buf = (char *)malloc(COPY_CHUNK)) == NULL) {
        free(b);
        snprintf(err, err_len, "out of memory");
        return -1;
    }
    b->base = base;
    b->cache_dir = cache_dir;
    b->limit = limit;
    mkdir(cache_dir, 0777);
    mkdir(store, 0777);
    clear_store(store);
    remove(index);
    snprintf(index_tmp, sizeof(index_tmp), "%s.new", index);
    b->index = fopen(index_tmp, "w");
    if (b->index == NULL) {
        free(b->buf);
        free(b);
        snprintf(err, err_len, "cannot write %s", index_tmp);
        return -1;
    }
    fprintf(b->index, "%s\n# path\tsize\tfile\n", INDEX_HEADER);
    r = lift_walk(b, game, "", 0, 0);
    /* The signature goes last: an index without it is never valid. */
    fprintf(b->index, "# signature %016llx %d\n", (unsigned long long)scan->signature, scan->files);
    if (fclose(b->index) != 0 && r == 0) {
        snprintf(b->err, sizeof(b->err), "cannot write the index");
        r = -1;
    }
    if (r == 0) {
        r = rename(index_tmp, index) == 0 ? b->copied : -1;
    } else {
        remove(index_tmp);
    }
    if (r < 0) {
        snprintf(err, err_len, "%s", b->err[0] ? b->err : "failed");
    }
    free(b->buf);
    free(b);
    return r;
}

/* ---- probe (D-061 A) ------------------------------------------------------------ */

#ifdef __vita__
/* SceIofilemgr's syscalls, which SceLibKernel's sceIo* wrap. Not declared by
 * the SDK; Vita3K implements them as (path, stat), (path, flags, mode). The
 * firmware may take one more argument: it is passed as 0/NULL, harmless
 * either way. Read-only use. */
int _sceIoGetstat(const char *file, SceIoStat *stat, int unused);
SceUID _sceIoOpen(const char *file, int flags, SceMode mode, void *unused);

void deep_probe(const char *path)
{
    static int done;
    char alt[PATH_CAP];
    SceIoStat st;
    const char *colon = strchr(path, ':');
    int r1, r2 = 0, r3, r4;

    if (done || path[0] == '\0') {
        return;
    }
    done = 1;
    r1 = sceIoGetstat(path, &st);
    if (colon != NULL && colon[1] != '/') {
        snprintf(alt, sizeof(alt), "%.*s/%s", (int)(colon - path + 1), path, colon + 1);
        r2 = sceIoGetstat(alt, &st);
    }
    r3 = _sceIoGetstat(path, &st, 0);
    r4 = _sceIoOpen(path, SCE_O_RDONLY, 0, NULL);
    if (r4 >= 0) {
        sceIoClose(r4);
    }
    DEEP_LOG("deep files: probe (D-061 A) on %s: sceIoGetstat 0x%08x, \"ux0:/\" spelling 0x%08x, _sceIoGetstat "
             "0x%08x, _sceIoOpen 0x%08x", path, (unsigned)r1, (unsigned)r2, (unsigned)r3, (unsigned)r4);
}
#else
void deep_probe(const char *path)
{
    (void)path;
}
#endif
