/*
 * Game library; see game_library.h. Inspection only: nothing in a game
 * folder is executed or modified.
 */
#include "app/game_library.h"

#include <ctype.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <sys/types.h>

#include <zlib.h>

#ifdef __vita__
#include <psp2/io/stat.h>
#endif

#define WALK_MAX_DEPTH 24
#define WALK_MAX_ENTRIES 200000
#define TEXT_READ_MAX (64 * 1024)

/* ---- small helpers ------------------------------------------------------ */

/* out = a + "/" + b; -1 (out untouched) when it would not fit. */
static int join(char *out, size_t cap, const char *a, const char *b)
{
    size_t la = strlen(a), lb = strlen(b);

    if (la + 1 + lb + 1 > cap) {
        return -1;
    }
    memmove(out, a, la);
    out[la] = '/';
    memcpy(out + la + 1, b, lb + 1);
    return 0;
}

static int copy_str(char *out, size_t cap, const char *src)
{
    size_t n = strlen(src);

    if (n >= cap) {
        n = cap - 1;
        /* Do not cut a UTF-8 sequence in half. */
        while (n > 0 && ((unsigned char)src[n] & 0xC0) == 0x80) {
            n--;
        }
    }
    memcpy(out, src, n);
    out[n] = '\0';
    return 0;
}

/* Drops an incomplete UTF-8 sequence left at the end by a length cap. */
static void trim_partial_utf8(char *s)
{
    size_t n = strlen(s);
    size_t start = n;
    size_t need;
    unsigned char lead;

    while (start > 0 && ((unsigned char)s[start - 1] & 0xC0) == 0x80) {
        start--;
    }
    if (start == 0) {
        if (n > 0 && ((unsigned char)s[0] & 0xC0) == 0x80) {
            s[0] = '\0';
        }
        return;
    }
    lead = (unsigned char)s[start - 1];
    if (lead < 0x80) {
        return;
    }
    need = lead >= 0xF0 ? 4 : lead >= 0xE0 ? 3 : lead >= 0xC0 ? 2 : 1;
    if (n - (start - 1) < need) {
        s[start - 1] = '\0';
    }
}

static int path_kind(const char *path) /* 1 dir, 0 file, -1 missing */
{
    struct stat st;

    if (stat(path, &st) != 0) {
        return -1;
    }
    return S_ISDIR(st.st_mode) ? 1 : 0;
}

/* Kind of a directory entry without following symlinks: 1 dir, 0 regular
 * file, -1 anything else. On the Vita readdir already carries the stat (no
 * extra I/O per file); there are no symlinks there. */
static int entry_kind(const char *dir, struct dirent *de, uint64_t *size)
{
#ifdef __vita__
    (void)dir;
    *size = (uint64_t)de->d_stat.st_size;
    return SCE_S_ISDIR(de->d_stat.st_mode) ? 1 : 0;
#else
    char path[GAME_PATH_MAX];
    struct stat st;

    *size = 0;
    if (join(path, sizeof(path), dir, de->d_name) != 0 || lstat(path, &st) != 0) {
        return -1;
    }
    if (S_ISDIR(st.st_mode)) {
        return 1;
    }
    if (S_ISREG(st.st_mode)) {
        *size = (uint64_t)st.st_size;
        return 0;
    }
    return -1;
#endif
}

static int is_dot(const char *name)
{
    return strcmp(name, ".") == 0 || strcmp(name, "..") == 0;
}

static const char *extension(const char *name)
{
    const char *dot = strrchr(name, '.');
    return dot ? dot + 1 : "";
}

static int ext_in(const char *ext, const char *const *list)
{
    for (; *list; list++) {
        if (strcasecmp(ext, *list) == 0) {
            return 1;
        }
    }
    return 0;
}

/* Reads at most TEXT_READ_MAX bytes of a text file, NUL-terminated. */
static char *read_text(const char *path)
{
    FILE *f = fopen(path, "rb");
    char *buf;
    size_t n;

    if (f == NULL) {
        return NULL;
    }
    buf = (char *)malloc(TEXT_READ_MAX + 1);
    if (buf == NULL) {
        fclose(f);
        return NULL;
    }
    n = fread(buf, 1, TEXT_READ_MAX, f);
    fclose(f);
    buf[n] = '\0';
    return buf;
}

/* ---- the file walk over game/ ------------------------------------------- */

static const char *const k_image_ext[] = {"png", "jpg", "jpeg", "webp", "avif", "bmp", "gif", NULL};
static const char *const k_audio_ext[] = {"ogg", "opus", "mp3", "wav", "flac", "m4a", NULL};
static const char *const k_video_ext[] = {"webm", "mp4", "mkv", "ogv", "avi", "mpg", "mpeg", "m4v", NULL};

typedef struct {
    GameEntry *e;
    int entries;
    char rpa[GAME_PATH_MAX]; /* the smallest .rpa (version detection), or "" */
    uint64_t rpa_size;
} Walk;

/* Path components below the device root: "ux0:a/b" and "/a/b" are 2. */
int game_path_depth(const char *path)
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

static void walk(Walk *w, const char *dir, int depth)
{
    int entry_depth = game_path_depth(dir) + 1;

    DIR *d;
    struct dirent *de;

    if (depth > WALK_MAX_DEPTH) {
        w->e->truncated = 1;
        return;
    }
    d = opendir(dir);
    if (d == NULL) {
        return;
    }
    while ((de = readdir(d)) != NULL) {
        uint64_t size = 0;
        int kind;

        if (is_dot(de->d_name)) {
            continue;
        }
        if (++w->entries > WALK_MAX_ENTRIES) {
            w->e->truncated = 1;
            break;
        }
        if (entry_depth > w->e->deepest) {
            w->e->deepest = entry_depth;
        }
        kind = entry_kind(dir, de, &size);
        if (kind == 1) {
            char sub[GAME_PATH_MAX];
            if (join(sub, sizeof(sub), dir, de->d_name) == 0) {
                walk(w, sub, depth + 1);
            }
        } else if (kind == 0) {
            const char *ext = extension(de->d_name);

            w->e->game_bytes += size;
            if (strcasecmp(ext, "rpyc") == 0) {
                w->e->rpyc_files++;
            } else if (strcasecmp(ext, "rpy") == 0) {
                w->e->rpy_files++;
            } else if (strcasecmp(ext, "rpa") == 0) {
                w->e->rpa_files++;
                if (size >= 64 && (w->rpa[0] == '\0' || size < w->rpa_size) &&
                    join(w->rpa, sizeof(w->rpa), dir, de->d_name) == 0) {
                    w->rpa_size = size;
                }
            } else if (ext_in(ext, k_image_ext)) {
                w->e->image_files++;
            } else if (ext_in(ext, k_audio_ext)) {
                w->e->audio_files++;
            } else if (ext_in(ext, k_video_ext)) {
                w->e->video_files++;
            }
        }
        if (w->e->truncated) {
            break;
        }
    }
    closedir(d);
}

/* ---- metadata ----------------------------------------------------------- */

/* Value of `name = '...'` / `name = "..."` at the start of a line. */
static int find_assignment_string(const char *text, const char *name, char *out, size_t cap)
{
    size_t nlen = strlen(name);
    const char *line = text;

    while (line && *line) {
        const char *p = line;
        const char *next = strchr(line, '\n');

        while (*p == ' ' || *p == '\t') {
            p++;
        }
        if (strncmp(p, name, nlen) == 0 && (p[nlen] == ' ' || p[nlen] == '\t' || p[nlen] == '=')) {
            p += nlen;
            while (*p == ' ' || *p == '\t') {
                p++;
            }
            if (*p == '=' && p[1] != '=') {
                char q;
                size_t n = 0;

                p++;
                while (*p == ' ' || *p == '\t') {
                    p++;
                }
                q = *p;
                if (q == '\'' || q == '"') {
                    p++;
                    while (*p && *p != q && *p != '\n' && n + 1 < cap) {
                        out[n++] = *p++;
                    }
                    if (*p == q) {
                        out[n] = '\0';
                        return 0;
                    }
                }
            }
        }
        line = next ? next + 1 : NULL;
    }
    return -1;
}

static void parse_version_numbers(GameEntry *e)
{
    const char *p = e->engine_version;

    e->engine_major = 0;
    e->engine_minor = 0;
    if (!isdigit((unsigned char)*p)) {
        return;
    }
    e->engine_major = atoi(p);
    p = strchr(p, '.');
    if (p != NULL) {
        e->engine_minor = atoi(p + 1);
    }
}

/* Reads "7, 5, 3" (after "version_tuple = (" or "(") into v; returns how
 * many numbers were read (at most 3). */
static int parse_version_tuple(const char *p, int v[3])
{
    int got = 0;

    v[0] = v[1] = v[2] = 0;
    while (got < 3) {
        while (*p == ' ') {
            p++;
        }
        if (!isdigit((unsigned char)*p)) {
            break;
        }
        v[got++] = atoi(p);
        while (isdigit((unsigned char)*p)) {
            p++;
        }
        while (*p == ' ') {
            p++;
        }
        if (*p != ',') {
            break;
        }
        p++;
    }
    return got;
}

/* ---- Ren'Py and Python version (docs/VERSION_DETECTION.md) --------------
 *
 * Two answers: the game's Python (2 -> renpy7.bin, 3 -> eboot.bin) and the
 * Ren'Py version that shipped with it. Each comes from the strongest evidence
 * present; e->detected_by names it, and the picker logs it. */

/* Reads up to n bytes from the start of path; returns the count or -1. */
static int read_head(const char *path, unsigned char *buf, size_t n)
{
    FILE *f = fopen(path, "rb");
    size_t got;

    if (f == NULL) {
        return -1;
    }
    got = fread(buf, 1, n, f);
    fclose(f);
    return (int)got;
}

/* Python of the interpreter lib/ ships (Windows/Linux/Mac builds):
 * lib/py3-windows-x86_64, lib/python3.9 -> 3; lib/py2-*, lib/python2.7,
 * lib/pythonlib2.7 -> 2; the pre-7.5 layout (lib/windows-i686,
 * lib/linux-x86_64 ...) -> 2. *py2_split is set for lib/py2-*, a layout only
 * Ren'Py 7.5 and later use. */
static int python_from_lib(const char *base, int *py2_split)
{
    char path[GAME_PATH_MAX];
    DIR *d;
    struct dirent *de;
    int major = 0, legacy = 0;

    *py2_split = 0;
    if (join(path, sizeof(path), base, "lib") != 0 || (d = opendir(path)) == NULL) {
        return 0;
    }
    while ((de = readdir(d)) != NULL) {
        const char *n = de->d_name;

        if (strncmp(n, "py3-", 4) == 0 || strncmp(n, "python3", 7) == 0) {
            major = 3;
        } else if (strncmp(n, "py2-", 4) == 0 || strncmp(n, "python2", 7) == 0 || strncmp(n, "pythonlib2", 10) == 0) {
            if (major == 0) {
                major = 2;
            }
            if (strncmp(n, "py2-", 4) == 0) {
                *py2_split = 1;
            }
        } else if (strncmp(n, "windows-", 8) == 0 || strncmp(n, "linux-", 6) == 0 || strncmp(n, "darwin-", 7) == 0 ||
                   strncmp(n, "mac-", 4) == 0) {
            legacy = 1;
        }
    }
    closedir(d);
    return major ? major : (legacy ? 2 : 0);
}

/* Python that compiled a .pyc/.pyo, from its magic number: 2.7 writes
 * 62211 ("\x03\xf3\r\n"); every Python 3 magic is in 3000-3999. */
static int python_from_pyc(const char *path)
{
    unsigned char h[4];
    unsigned magic;

    if (read_head(path, h, sizeof(h)) != 4 || h[2] != '\r' || h[3] != '\n') {
        return 0;
    }
    magic = h[0] | (unsigned)h[1] << 8;
    if (magic >= 60000) {
        return 2;
    }
    return magic >= 3000 && magic < 4000 ? 3 : 0;
}

/* Python of the bytecode beside the engine: renpy/__pycache__/ only exists
 * under Python 3; renpy/__init__.pyc (Summertime Saga 21 ships no .py) and
 * renpy/__init__.pyo (Python 2 only) by magic number. */
static int python_from_renpy_dir(const char *base)
{
    char path[GAME_PATH_MAX];
    int py;

    if (join(path, sizeof(path), base, "renpy/__pycache__") == 0 && path_kind(path) == 1) {
        return 3;
    }
    if (join(path, sizeof(path), base, "renpy/__init__.pyc") == 0 && (py = python_from_pyc(path)) != 0) {
        return py;
    }
    if (join(path, sizeof(path), base, "renpy/__init__.pyo") == 0 && path_kind(path) == 0) {
        py = python_from_pyc(path);
        return py ? py : 2;
    }
    return 0;
}

/* Pickle protocol of an RPA-3.0/2.0 archive's index: the launcher pickles it
 * with HIGHEST_PROTOCOL, 2 under Python 2 and 5 under Ren'Py 8's Python 3.
 * Python 2 cannot read protocol 3 or more (ZATO on renpy7.bin, TEST_REPORT
 * 7dn). 0 when unknown: another header, an index past 2 GiB, or no PROTO
 * opcode. Only the first two bytes of the index are inflated. */
static int rpa_index_protocol(const char *path)
{
    unsigned char head[40], in[512], out[2];
    char hex[17];
    unsigned long long off;
    FILE *f;
    size_t n;
    z_stream z;
    int ok;

    if (read_head(path, head, sizeof(head)) < 24 ||
        (memcmp(head, "RPA-3.0 ", 8) != 0 && memcmp(head, "RPA-2.0 ", 8) != 0)) {
        return 0;
    }
    memcpy(hex, head + 8, 16);
    hex[16] = '\0';
    off = strtoull(hex, NULL, 16);
    if (off < 24 || off > 0x7FFFFFFFull || (f = fopen(path, "rb")) == NULL) {
        return 0;
    }
    if (fseek(f, (long)off, SEEK_SET) != 0) {
        fclose(f);
        return 0;
    }
    n = fread(in, 1, sizeof(in), f);
    fclose(f);
    memset(&z, 0, sizeof(z));
    if (n == 0 || inflateInit(&z) != Z_OK) {
        return 0;
    }
    z.next_in = in;
    z.avail_in = (uInt)n;
    z.next_out = out;
    z.avail_out = sizeof(out);
    ok = inflate(&z, Z_SYNC_FLUSH);
    ok = (ok == Z_OK || ok == Z_STREAM_END) && z.total_out == sizeof(out) && out[0] == 0x80;
    inflateEnd(&z);
    return ok ? out[1] : 0;
}

/* game/cache/bytecode-27.rpyb -> 2, bytecode-39.rpyb / -312 -> 3 (the
 * Python-versioned name of Ren'Py 7.6+/8.1+; plain bytecode.rpyb is from
 * either Python and decides nothing). */
static int python_from_bytecode_cache(const char *base)
{
    char path[GAME_PATH_MAX];
    DIR *d;
    struct dirent *de;
    int py = 0;

    if (join(path, sizeof(path), base, "game/cache") != 0 || (d = opendir(path)) == NULL) {
        return 0;
    }
    while ((de = readdir(d)) != NULL && py == 0) {
        if (strncmp(de->d_name, "bytecode-", 9) == 0 && (de->d_name[9] == '2' || de->d_name[9] == '3') &&
            isdigit((unsigned char)de->d_name[10])) {
            py = de->d_name[9] - '0';
        }
    }
    closedir(d);
    return py;
}

/* config.script_version from game/script_version.txt ("(7, 3, 5)", written
 * by the launcher since 6.99.12) or game/script_version.rpy
 * ("config.script_version = (6, 18, 3)", 6.16 to 6.99.11). It is the
 * compatibility level the game asks for, not the engine it shipped with:
 * Methods (Ren'Py 8.3.0, Python 3) keeps "(7, 3, 5)", Echo (7.2.2) keeps
 * "(6, 99, 8)". Never a version on its own; a last resort for the Python.
 * Returns the count of numbers read into v. */
static int read_script_version(const char *base, int v[3])
{
    static const char *const files[] = {"game/script_version.txt", "game/script_version.rpy", NULL};
    char path[GAME_PATH_MAX];
    int i, got = 0;

    v[0] = v[1] = v[2] = 0;
    for (i = 0; files[i] && got < 2; i++) {
        char *text;
        const char *p;

        if (join(path, sizeof(path), base, files[i]) != 0 || (text = read_text(path)) == NULL) {
            continue;
        }
        p = i == 0 ? text : strstr(text, "config.script_version");
        if (p != NULL && (p = strchr(p, '(')) != NULL) {
            got = parse_version_tuple(p + 1, v);
        }
        free(text);
    }
    return got >= 2 ? got : 0;
}

/* Copies the leading "8.3.7.25031702" (digits and dots) of src. */
static void copy_version_digits(char *out, size_t cap, const char *src)
{
    size_t n = 0;

    while (n + 1 < cap && (isdigit((unsigned char)src[n]) || src[n] == '.')) {
        n++;
    }
    memcpy(out, src, n);
    out[n] = '\0';
    while (n > 0 && out[n - 1] == '.') {
        out[--n] = '\0';
    }
}

/* 7.6.1+ / 8.1.3+ (to 8.6 at least): renpy/vc_version.py, generated at build
 * time, holds `version = '8.3.7.25031702'`; older ones hold only
 * `vc_version = 606`. */
static int version_from_vc_version_py(const char *base, char *out, size_t cap)
{
    char path[GAME_PATH_MAX];
    char value[32];
    char *text;
    int found = -1;

    if (join(path, sizeof(path), base, "renpy/vc_version.py") != 0 || (text = read_text(path)) == NULL) {
        return -1;
    }
    if (find_assignment_string(text, "version", value, sizeof(value)) == 0 && isdigit((unsigned char)value[0])) {
        copy_version_digits(out, cap, value);
        found = out[0] ? 0 : -1;
    }
    free(text);
    return found;
}

/* The same version in renpy/vc_version.pyc or .pyo, for games that ship the
 * engine as bytecode only (Summertime Saga 21): marshal stores the string as
 * plain ASCII, the only "N.N.N.N" run in that small file. */
static int version_from_vc_version_bytecode(const char *base, char *out, size_t cap)
{
    static const char *const files[] = {"renpy/vc_version.pyc", "renpy/vc_version.pyo", NULL};
    char path[GAME_PATH_MAX];
    unsigned char buf[4096];
    int i;

    for (i = 0; files[i]; i++) {
        int n, j;

        if (join(path, sizeof(path), base, files[i]) != 0 || (n = read_head(path, buf, sizeof(buf))) <= 0) {
            continue;
        }
        for (j = 0; j < n; j++) {
            int k = j, dots = 0, major;
            char run[32];

            if (!isdigit(buf[j]) || (j > 0 && (isdigit(buf[j - 1]) || buf[j - 1] == '.'))) {
                continue;
            }
            while (k < n && k - j < (int)sizeof(run) - 1 && (isdigit(buf[k]) || buf[k] == '.')) {
                dots += buf[k] == '.';
                k++;
            }
            memcpy(run, buf + j, (size_t)(k - j));
            run[k - j] = '\0';
            major = atoi(run);
            if (dots == 3 && major >= 6 && major < 100 && run[k - j - 1] != '.' && strstr(run, "..") == NULL) {
                copy_str(out, cap, run);
                return 0;
            }
            j = k;
        }
    }
    return -1;
}

/* renpy/__init__.py, for engines without a version in vc_version.py:
 *   6.12.2 - 7.4.10   version_tuple = (7, 3, 5, vc_version)
 *   7.4.11 - 7.5/8.0  if PY2: version_tuple = (7, 5, 3, ...)
 *                     else: version_tuple = (8, 0, 3, ...)
 *   7.6.0/8.1.0       the same with VersionTuple(7, 6, 0, ...)
 *   6.7 - 6.12.0      version = "Ren'Py 6.10.2d"
 * With two tuples the one matching want_python (2 or 3) wins; with
 * want_python 0, the first. *both is set when the file held a 7.x and an 8.x
 * tuple (then the version follows the Python, not the other way round). */
static int version_from_init_py(const char *base, int want_python, char *out, size_t cap, int *both)
{
    static const char key[] = "version_tuple = ";
    static const char wrapped[] = "VersionTuple(";
    char path[GAME_PATH_MAX];
    char *text;
    const char *p;
    int best[3] = {0, 0, 0}, best_got = 0, seen7 = 0, seen8 = 0;

    *both = 0;
    out[0] = '\0';
    if (join(path, sizeof(path), base, "renpy/__init__.py") != 0 || (text = read_text(path)) == NULL) {
        return -1;
    }
    for (p = text; (p = strstr(p, key)) != NULL;) {
        int v[3];
        int got;

        p += sizeof(key) - 1;
        if (strncmp(p, wrapped, sizeof(wrapped) - 1) == 0) {
            p += sizeof(wrapped) - 1;
        } else if (*p == '(') {
            p++;
        } else {
            continue; /* VersionTuple(*(int(i) for i in version.split("."))) */
        }
        got = parse_version_tuple(p, v);
        if (got < 2) {
            continue;
        }
        seen7 |= v[0] < 8;
        seen8 |= v[0] >= 8;
        if (best_got == 0 || (want_python == 3 && best[0] < 8 && v[0] >= 8) ||
            (want_python == 2 && best[0] >= 8 && v[0] < 8)) {
            memcpy(best, v, sizeof(best));
            best_got = got;
        }
    }
    if (best_got >= 2) {
        snprintf(out, cap, best_got == 3 ? "%d.%d.%d" : "%d.%d", best[0], best[1], best[2]);
    } else {
        char value[32];
        static const char prefix[] = "Ren'Py ";

        if (find_assignment_string(text, "version", value, sizeof(value)) == 0 &&
            strncmp(value, prefix, sizeof(prefix) - 1) == 0 && isdigit((unsigned char)value[sizeof(prefix) - 1])) {
            copy_version_digits(out, cap, value + sizeof(prefix) - 1);
        }
    }
    free(text);
    *both = seen7 && seen8;
    return out[0] ? 0 : -1;
}

/* Fills python_major, engine_version/major/minor and detected_by. rpa is
 * the smallest archive under game/ ("" if none). */
static void detect_versions(GameEntry *e, const char *rpa)
{
    const char *py_by = "", *ver_by = "";
    int py, py2_split = 0, proto = 0, both = 0, sv[3], sv_got;
    char proto_by[32];

    /* The Python: lib/, then the engine's bytecode, then the archives'
     * pickle protocol, then game/cache. */
    if ((py = python_from_lib(e->base, &py2_split)) != 0) {
        py_by = "lib/";
    } else if ((py = python_from_renpy_dir(e->base)) != 0) {
        py_by = "renpy/ bytecode";
    }
    if (rpa[0] != '\0') {
        proto = rpa_index_protocol(rpa);
    }
    snprintf(proto_by, sizeof(proto_by), "rpa pickle %d", proto);
    if (proto >= 3 && py != 3) {
        /* Python 2 cannot even list this game's archives. */
        py = 3;
        py_by = proto_by;
    } else if (py == 0 && proto == 2) {
        py = 2;
        py_by = proto_by;
    }
    if (py == 0 && (py = python_from_bytecode_cache(e->base)) != 0) {
        py_by = "game/cache";
    }

    /* The engine version. */
    sv_got = read_script_version(e->base, sv);
    e->engine_version[0] = '\0';
    if (version_from_vc_version_py(e->base, e->engine_version, sizeof(e->engine_version)) == 0) {
        ver_by = "vc_version.py";
    } else if (version_from_vc_version_bytecode(e->base, e->engine_version, sizeof(e->engine_version)) == 0) {
        ver_by = "vc_version bytecode";
    } else if (version_from_init_py(e->base, py ? py : (sv_got ? (sv[0] >= 8 ? 3 : 2) : 0), e->engine_version,
                                    sizeof(e->engine_version), &both) == 0) {
        ver_by = "__init__.py";
    }
    parse_version_numbers(e);

    /* A version names its Python (Ren'Py 8 is Python 3, older is 2), unless
     * the source held both and the Python chose between them. */
    if (e->engine_major >= 1 && !both) {
        int vpy = e->engine_major >= 8 ? 3 : 2;

        if (py != vpy) {
            py = vpy;
            py_by = ver_by;
        }
    } else if (e->engine_major >= 1 && py == 0) {
        /* Both tuples, chosen by script_version (or the first one). */
        py = e->engine_major >= 8 ? 3 : 2;
        py_by = sv_got ? "script_version" : "first version_tuple";
    }

    /* Last resort for the Python: the game's script_version. */
    if (py == 0 && sv_got) {
        py = sv[0] >= 8 ? 3 : 2;
        py_by = "script_version";
    }

    /* Python 2 with no readable version: Ren'Py 7 when lib/py2-* (7.5+
     * layout) or a 7.x script_version says so (a Python 2 engine is at most
     * 7.8 and at least the script_version); else it may be Ren'Py 6. */
    if (py == 2 && e->engine_major == 0 && (py2_split || (sv_got && sv[0] == 7))) {
        e->engine_major = 7;
        ver_by = py2_split ? "lib/py2-*" : "script_version";
    }

    e->python_major = py;
    snprintf(e->detected_by, sizeof(e->detected_by), "version: %s; python: %s", ver_by[0] ? ver_by : "none",
             py_by[0] ? py_by : "none");
}

/* `define config.name = _("Title")` (or `config.name = "Title"` in an init
 * python block) in game/options.rpy, read as text. Comment lines are skipped
 * and simple backslash escapes are undone. */
static int detect_config_name(const char *base, char *out, size_t cap)
{
    char path[GAME_PATH_MAX];
    char *text;
    const char *line;
    int found = -1;

    if (join(path, sizeof(path), base, "game/options.rpy") != 0 || (text = read_text(path)) == NULL) {
        return -1;
    }
    for (line = text; line && *line && found != 0;) {
        const char *next = strchr(line, '\n');
        const char *p = line;

        while (*p == ' ' || *p == '\t') {
            p++;
        }
        if (strncmp(p, "define ", 7) == 0) {
            p += 7;
            while (*p == ' ') {
                p++;
            }
        }
        if (strncmp(p, "config.name", 11) == 0) {
            p += 11;
            while (*p == ' ' || *p == '\t') {
                p++;
            }
            if (*p == '=' && p[1] != '=') {
                char q;
                size_t n = 0;

                p++;
                while (*p == ' ' || *p == '\t') {
                    p++;
                }
                if (p[0] == '_' && p[1] == '(') {
                    p += 2;
                    while (*p == ' ') {
                        p++;
                    }
                }
                q = *p;
                if (q == '"' || q == '\'') {
                    p++;
                    while (*p && *p != q && *p != '\n') {
                        if (*p == '\\' && p[1] && p[1] != '\n') {
                            p++;
                        }
                        if (n + 1 < cap) {
                            out[n++] = *p;
                        }
                        p++;
                    }
                    out[n] = '\0';
                    trim_partial_utf8(out);
                    if (*p == q && out[0] != '\0') {
                        found = 0;
                    }
                }
            }
        }
        line = next ? next + 1 : NULL;
    }
    free(text);
    return found;
}

/* Game.exe (not Game-32.exe), else Game.sh, in the base folder. The .exe
 * path (if any) goes to exe_out, for its icon. */
static int detect_launcher_name(const char *base, char *out, size_t cap, char *exe_out, size_t exe_cap)
{
    DIR *d = opendir(base);
    struct dirent *de;
    char best_exe[GAME_TEXT_MAX] = "", best_sh[GAME_TEXT_MAX] = "";

    if (d == NULL) {
        return -1;
    }
    while ((de = readdir(d)) != NULL) {
        const char *n = de->d_name;
        size_t len = strlen(n);
        const char *ext = extension(n);

        if (len >= GAME_TEXT_MAX || n[0] == '.') {
            continue;
        }
        if (strcasecmp(ext, "exe") == 0) {
            if (len > 7 && strcasecmp(n + len - 7, "-32.exe") == 0) {
                continue;
            }
            if (best_exe[0] == '\0' || strcmp(n, best_exe) < 0) {
                copy_str(best_exe, sizeof(best_exe), n);
            }
        } else if (strcasecmp(ext, "sh") == 0 && strcmp(n, "renpy.sh") != 0) {
            if (best_sh[0] == '\0' || strcmp(n, best_sh) < 0) {
                copy_str(best_sh, sizeof(best_sh), n);
            }
        }
    }
    closedir(d);
    exe_out[0] = '\0';
    if (best_exe[0] != '\0' && join(exe_out, exe_cap, base, best_exe) != 0) {
        exe_out[0] = '\0';
    }
    if (best_exe[0] == '\0' && best_sh[0] == '\0') {
        return -1;
    }
    copy_str(out, cap, best_exe[0] ? best_exe : best_sh);
    *strrchr(out, '.') = '\0';
    return out[0] ? 0 : -1;
}

static void first_existing(const char *base, const char *const *candidates, char *out, size_t cap)
{
    char path[GAME_PATH_MAX];

    out[0] = '\0';
    for (; *candidates; candidates++) {
        if (join(path, sizeof(path), base, *candidates) == 0 && path_kind(path) == 0) {
            copy_str(out, cap, path);
            return;
        }
    }
}

/* ---- inspect / scan ----------------------------------------------------- */

static int has_game_dir(const char *base)
{
    char path[GAME_PATH_MAX];
    return join(path, sizeof(path), base, "game") == 0 && path_kind(path) == 1;
}

/* An extracted zip often adds a level: games/X/X-1.0-pc/game. Use the single
 * visible subfolder when it has game/ and the folder itself does not. */
static int find_nested_base(const char *dir, char *out, size_t cap)
{
    DIR *d = opendir(dir);
    struct dirent *de;
    char only[GAME_PATH_MAX] = "";
    int dirs = 0;

    if (d == NULL) {
        return -1;
    }
    while ((de = readdir(d)) != NULL) {
        uint64_t size;
        char sub[GAME_PATH_MAX];

        if (is_dot(de->d_name) || de->d_name[0] == '.') {
            continue;
        }
        if (entry_kind(dir, de, &size) == 1 && join(sub, sizeof(sub), dir, de->d_name) == 0) {
            dirs++;
            copy_str(only, sizeof(only), sub);
        }
    }
    closedir(d);
    if (dirs != 1 || !has_game_dir(only)) {
        return -1;
    }
    return copy_str(out, cap, only);
}

static const char *const k_icon_candidates[] = {"game/gui/window_icon.png", "game/window_icon.png", "game/icon.png",
                                                NULL};
static const char *const k_banner_candidates[] = {"game/gui/main_menu.png", "game/gui/main_menu.jpg",
                                                  "game/gui/game_menu.png", NULL};

int game_library_inspect(const char *root, const char *folder, GameEntry *e)
{
    char dir[GAME_PATH_MAX];
    char game_dir[GAME_PATH_MAX];
    Walk w;

    memset(e, 0, sizeof(*e));
    if (join(dir, sizeof(dir), root, folder) != 0 || path_kind(dir) != 1) {
        return -1;
    }
    copy_str(e->folder, sizeof(e->folder), folder);
    copy_str(e->title, sizeof(e->title), folder);
    e->title_source = GAME_TITLE_FOLDER;
    copy_str(e->base, sizeof(e->base), dir);

    if (!has_game_dir(dir)) {
        if (find_nested_base(dir, e->base, sizeof(e->base)) == 0) {
            e->nested = 1;
        } else {
            e->status = GAME_NOT_A_GAME;
            copy_str(e->reason, sizeof(e->reason), "no game/ folder: copy the whole game folder");
            return 0;
        }
    }

    if (join(game_dir, sizeof(game_dir), e->base, "game") != 0) {
        e->status = GAME_NOT_A_GAME;
        copy_str(e->reason, sizeof(e->reason), "folder path too long");
        return 0;
    }
    w.e = e;
    w.entries = 0;
    w.rpa[0] = '\0';
    w.rpa_size = 0;
    walk(&w, game_dir, 0);

    {
        char title[GAME_TEXT_MAX];
        char exe_title[GAME_TEXT_MAX];
        int have_launcher = detect_launcher_name(e->base, exe_title, sizeof(exe_title), e->exe, sizeof(e->exe)) == 0;

        if (detect_config_name(e->base, title, sizeof(title)) == 0) {
            copy_str(e->title, sizeof(e->title), title);
            e->title_source = GAME_TITLE_CONFIG;
        } else if (have_launcher) {
            copy_str(e->title, sizeof(e->title), exe_title);
            e->title_source = GAME_TITLE_LAUNCHER;
        }
    }
    detect_versions(e, w.rpa);
    first_existing(e->base, k_icon_candidates, e->icon, sizeof(e->icon));
    first_existing(e->base, k_banner_candidates, e->banner, sizeof(e->banner));

    if (e->rpyc_files + e->rpy_files + e->rpa_files == 0) {
        e->status = GAME_NOT_A_GAME;
        copy_str(e->reason, sizeof(e->reason), "game/ has no scripts (.rpyc, .rpy or .rpa)");
    } else if (e->python_major == 2 && e->engine_major == 7) {
        /* D-068, R7-5: Ren'Py 7 games run on renpy7.bin's Ren'Py 7.8.7. */
        e->status = GAME_PLAYABLE;
        if (e->engine_version[0] == '\0') {
            copy_str(e->reason, sizeof(e->reason), "made with Ren'Py 7 (exact version not found): runs on this "
                                                   "app's Ren'Py 7.8.7");
        } else if (e->engine_minor > 8) {
            snprintf(e->reason, sizeof(e->reason), "made with Ren'Py %s, newer than this app's Ren'Py 7.8.7",
                     e->engine_version);
        } else {
            snprintf(e->reason, sizeof(e->reason), "made with Ren'Py %s: runs on this app's Ren'Py 7.8.7",
                     e->engine_version);
        }
    } else if (e->python_major == 2) {
        e->status = GAME_UNSUPPORTED;
        snprintf(e->reason, sizeof(e->reason), "made with Ren'Py %s (Python 2); not supported yet",
                 e->engine_version[0] ? e->engine_version : "7 or older");
    } else {
        e->status = GAME_PLAYABLE;
        if (e->engine_major == 0) {
            copy_str(e->reason, sizeof(e->reason), "Ren'Py version unknown");
        } else if (e->deepest > GAME_PATH_DEPTH_MAX) {
            snprintf(e->reason, sizeof(e->reason), "some files nested too deep for the Vita: copied once, at the first start");
        } else if (e->engine_major > 8 || (e->engine_major == 8 && e->engine_minor > 5)) {
            snprintf(e->reason, sizeof(e->reason), "made with Ren'Py %s, newer than this app's 8.5.3",
                     e->engine_version);
        } else if (e->rpyc_files == 0 && e->rpa_files == 0) {
            copy_str(e->reason, sizeof(e->reason), "no compiled scripts: the first launch compiles them (slow)");
        } else if (e->truncated) {
            copy_str(e->reason, sizeof(e->reason), "very large game folder: file counts are partial");
        }
    }
    return 0;
}

static int compare_entries(const void *a, const void *b)
{
    const GameEntry *x = (const GameEntry *)a;
    const GameEntry *y = (const GameEntry *)b;
    int c;

    if (x->status != y->status) {
        return (int)x->status - (int)y->status;
    }
    c = strcasecmp(x->title, y->title);
    return c ? c : strcmp(x->folder, y->folder);
}

int game_library_scan(const char *root, GameEntry *out, int max)
{
    DIR *d = opendir(root);
    struct dirent *de;
    int n = 0;

    if (d == NULL) {
        return -1;
    }
    while ((de = readdir(d)) != NULL && n < max) {
        uint64_t size;

        if (de->d_name[0] == '.' || strlen(de->d_name) >= GAME_TEXT_MAX) {
            continue;
        }
        if (entry_kind(root, de, &size) != 1) {
            continue;
        }
        if (game_library_inspect(root, de->d_name, &out[n]) == 0) {
            n++;
        }
    }
    closedir(d);
    qsort(out, (size_t)n, sizeof(out[0]), compare_entries);
    return n;
}

int game_library_scan_root(const char *device_root, GameEntry *out, int *n, int max)
{
    DIR *d = opendir(device_root);
    struct dirent *de;
    int added = 0;

    if (d == NULL) {
        return 0;
    }
    while ((de = readdir(d)) != NULL && *n < max) {
        char dir[GAME_PATH_MAX], game[GAME_PATH_MAX];
        struct stat st;
        uint64_t size;

        if (de->d_name[0] == '.' || strlen(de->d_name) >= GAME_TEXT_MAX || entry_kind(device_root, de, &size) != 1) {
            continue;
        }
        if (join(dir, sizeof(dir), device_root, de->d_name) != 0 || join(game, sizeof(game), dir, "game") != 0 ||
            stat(game, &st) != 0 || !S_ISDIR(st.st_mode)) {
            continue;
        }
        if (game_library_inspect(device_root, de->d_name, &out[*n]) == 0 && out[*n].status != GAME_NOT_A_GAME) {
            (*n)++;
            added++;
        }
    }
    closedir(d);
    qsort(out, (size_t)*n, sizeof(out[0]), compare_entries);
    return added;
}

const char *game_status_name(GameStatus status)
{
    switch (status) {
    case GAME_PLAYABLE:
        return "playable";
    case GAME_UNSUPPORTED:
        return "unsupported";
    case GAME_NOT_A_GAME:
        return "not a game";
    default:
        return "?";
    }
}

int game_library_prepared_on_pc(const char *cache_root, const char *folder)
{
    char path[GAME_PATH_MAX];
    struct stat st;

    if (cache_root == NULL || folder == NULL || folder[0] == '\0' ||
        snprintf(path, sizeof(path), "%s/%s/prepared/manifest.json", cache_root, folder) >= (int)sizeof(path)) {
        return 0;
    }
    return stat(path, &st) == 0 && S_ISREG(st.st_mode);
}
