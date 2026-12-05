/*
 * Time played per game; see playtime.h.
 */
#include "app/playtime.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define PLAYTIME_MAX_FILE (256 * 1024)
#define PLAYTIME_PATH_MAX 512

static int valid_folder(const char *folder)
{
    return folder != NULL && folder[0] != '\0' && strpbrk(folder, "\t\r\n") == NULL;
}

static char *read_all(const char *file)
{
    char tmp[PLAYTIME_PATH_MAX];
    FILE *f = fopen(file, "rb");
    char *buf;
    size_t n;

    if (f == NULL && snprintf(tmp, sizeof(tmp), "%s.tmp", file) < (int)sizeof(tmp)) {
        f = fopen(tmp, "rb"); /* interrupted between remove and rename */
    }
    if (f == NULL) {
        return NULL;
    }
    buf = (char *)malloc(PLAYTIME_MAX_FILE + 1);
    if (buf == NULL) {
        fclose(f);
        return NULL;
    }
    n = fread(buf, 1, PLAYTIME_MAX_FILE, f);
    fclose(f);
    buf[n] = '\0';
    return buf;
}

/* Finds the line for folder: its seconds, its start (*line) and the next line (*next). */
static int find_line(char *text, const char *folder, uint64_t *seconds, char **line, char **next)
{
    char *p = text;
    size_t flen = strlen(folder);

    while (p && *p) {
        char *nl = strchr(p, '\n');
        char *tab = strchr(p, '\t');

        if (tab != NULL && (nl == NULL || tab < nl)) {
            size_t len = (size_t)((nl ? nl : p + strlen(p)) - (tab + 1));
            if (len == flen && strncmp(tab + 1, folder, flen) == 0) {
                *seconds = strtoull(p, NULL, 10);
                *line = p;
                *next = nl ? nl + 1 : p + strlen(p);
                return 1;
            }
        }
        p = nl ? nl + 1 : NULL;
    }
    return 0;
}

uint64_t playtime_get(const char *file, const char *folder)
{
    char *text;
    char *line, *next;
    uint64_t s = 0;

    if (!valid_folder(folder) || (text = read_all(file)) == NULL) {
        return 0;
    }
    if (!find_line(text, folder, &s, &line, &next)) {
        s = 0;
    }
    free(text);
    return s;
}

int playtime_add(const char *file, const char *folder, uint64_t seconds)
{
    char tmp[PLAYTIME_PATH_MAX];
    char *text;
    char *line = NULL, *next = NULL;
    uint64_t total = 0;
    FILE *f;
    int ok;

    if (!valid_folder(folder) || snprintf(tmp, sizeof(tmp), "%s.tmp", file) >= (int)sizeof(tmp)) {
        return -1;
    }
    text = read_all(file);
    if (text != NULL && find_line(text, folder, &total, &line, &next)) {
        memmove(line, next, strlen(next) + 1); /* drop the old line */
    }
    total += seconds;

    f = fopen(tmp, "wb");
    if (f == NULL) {
        free(text);
        return -1;
    }
    ok = fprintf(f, "%llu\t%s\n", (unsigned long long)total, folder) > 0;
    if (ok && text != NULL && text[0] != '\0') {
        size_t n = strlen(text);
        ok = fwrite(text, 1, n, f) == n;
    }
    ok = (fclose(f) == 0) && ok;
    free(text);
    if (!ok) {
        remove(tmp);
        return -1;
    }
    /* The Vita's rename does not replace an existing file. */
    remove(file);
    return rename(tmp, file) == 0 ? 0 : -1;
}

void playtime_format(uint64_t s, char *out, size_t cap)
{
    uint64_t minutes = s / 60, hours = s / 3600;

    if (s == 0) {
        snprintf(out, cap, "NOT PLAYED YET");
    } else if (minutes == 0) {
        snprintf(out, cap, "LESS THAN A MINUTE");
    } else if (hours == 0) {
        snprintf(out, cap, "%llu MINUTE%s", (unsigned long long)minutes, minutes == 1 ? "" : "S");
    } else if (hours < 10 && minutes % 60 != 0) {
        snprintf(out, cap, "%llu HOUR%s %llu MIN", (unsigned long long)hours, hours == 1 ? "" : "S",
                 (unsigned long long)(minutes % 60));
    } else {
        snprintf(out, cap, "%llu HOUR%s", (unsigned long long)hours, hours == 1 ? "" : "S");
    }
}

/* ---- session thread ----------------------------------------------------- */

static struct {
    pthread_t thread;
    pthread_mutex_t lock;
    int running;
    int stop;
    unsigned interval;
    char file[PLAYTIME_PATH_MAX];
    char folder[256];
    time_t last;
} g_session = {.lock = PTHREAD_MUTEX_INITIALIZER};

static void session_flush(void)
{
    time_t now = time(NULL);

    if (now > g_session.last) {
        uint64_t delta = (uint64_t)(now - g_session.last);
        /* A clock change while playing must not add days. */
        if (delta > (uint64_t)g_session.interval + 120) {
            delta = g_session.interval;
        }
        playtime_add(g_session.file, g_session.folder, delta);
    }
    g_session.last = now;
}

static void *session_main(void *arg)
{
    unsigned waited = 0;

    (void)arg;
    for (;;) {
        int stop;

        sleep(1);
        pthread_mutex_lock(&g_session.lock);
        stop = g_session.stop;
        if (!stop && ++waited >= g_session.interval) {
            session_flush();
            waited = 0;
        }
        pthread_mutex_unlock(&g_session.lock);
        if (stop) {
            return NULL;
        }
    }
}

int playtime_session_start(const char *file, const char *folder, unsigned interval_s)
{
    if (g_session.running || !valid_folder(folder) || strlen(file) >= sizeof(g_session.file) ||
        strlen(folder) >= sizeof(g_session.folder)) {
        return -1;
    }
    strcpy(g_session.file, file);
    strcpy(g_session.folder, folder);
    g_session.interval = interval_s ? interval_s : 60;
    g_session.stop = 0;
    g_session.last = time(NULL);
    {
        /* Explicit stack: the Vita's pthread default is 32 KiB (TEST_REPORT 7ag). */
        pthread_attr_t attr;
        int rc;

        pthread_attr_init(&attr);
        pthread_attr_setstacksize(&attr, 128 * 1024);
        rc = pthread_create(&g_session.thread, &attr, session_main, NULL);
        pthread_attr_destroy(&attr);
        if (rc != 0) {
            return -1;
        }
    }
    g_session.running = 1;
    return 0;
}

void playtime_session_stop(void)
{
    if (!g_session.running) {
        return;
    }
    pthread_mutex_lock(&g_session.lock);
    g_session.stop = 1;
    session_flush();
    pthread_mutex_unlock(&g_session.lock);
    pthread_join(g_session.thread, NULL);
    g_session.running = 0;
}
