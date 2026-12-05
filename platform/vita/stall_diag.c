/*
 * Freeze diagnostics (TEST_REPORT 7bk).
 *
 * Device run 18l froze for 10-24 s a dozen times in 14 minutes. During each
 * freeze no Python thread ran (the 5 s stack snapshots stop), while native
 * threads did: some thread held the GIL inside C. Python-level tools cannot
 * see inside that call, and faulthandler's watchdog crashed the Vita (7aj).
 * These link-time wrappers (-Wl,--wrap, CMakeLists.txt) time the native calls
 * that can block for seconds and log the slow ones with their thread:
 *
 *   sceIo*                 file and directory I/O (Ren'Py's save scanner was
 *                          inside os.listdir after most freezes)
 *   sceKernelDelayThread   VitaGL sleeps 1 s per retry when a GPU allocation
 *                          fails (utils/gpu_utils.c); any sleep >= 0.5 s
 *   sceClibPrintf          VitaGL's own error log (LOG_ERRORS=1), which says
 *                          when and why such an allocation failed
 *   SDL_LockAudio          Ren'Py's audio calls wait here for the mixer
 *   SDL_OpenAudio          the mixer callback is timed: late or slow
 *                          callbacks are what the owner hears as laggy audio
 *   SDL_CreateThread       Ren'Py starts one "decode: <file>" thread per
 *                          sound it opens: logs when new audio is loaded
 *
 * stall_diag_io_tick() reports, once a second, each thread that spent over
 * 250 ms in sceIoRead. (SDL_RWFromFile itself is replaced by the block-cached
 * reader in rwops_file.c, D-053.)
 *
 * Cost: two clock reads per wrapped call; nothing is logged unless slow.
 */
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <SDL2/SDL.h>
#include <psp2/io/dirent.h>
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>

#include "platform/vita/video_hw.h"
#include "platform/vita/video_stats.h"
#include "platform/platform.h"

#define SLOW_IO_US (500u * 1000u)
#define LONG_SLEEP_US (500u * 1000u)

/* The thread currently inside platform_log from a wrapper: its own sceIoWrite
 * must not log again. */
static volatile SceUID g_logging_thread = -1;

/* The main thread's priority, read at start-up (decoder priority, 7bn). */
static int g_main_prio = -1;

static uint64_t now_us(void)
{
    return sceKernelGetProcessTimeWide();
}

static void thread_name(char *out, size_t cap)
{
    SceKernelThreadInfo info;

    memset(&info, 0, sizeof(info));
    info.size = sizeof(info);
    if (sceKernelGetThreadInfo(sceKernelGetThreadId(), &info) >= 0) {
        snprintf(out, cap, "%s", info.name);
    } else {
        snprintf(out, cap, "?");
    }
}

static int may_log(void)
{
    return g_logging_thread != sceKernelGetThreadId();
}

static void diag_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void diag_log(const char *fmt, ...)
{
    char line[512];
    char name[40];
    va_list ap;
    SceUID me = sceKernelGetThreadId();

    if (g_logging_thread == me) {
        return;
    }
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    thread_name(name, sizeof(name));
    g_logging_thread = me;
    platform_log("stall: %s [thread %s]", line, name);
    g_logging_thread = -1;
}

/* ---- File I/O ------------------------------------------------------------- */

/* Per-thread read accounting, reported by stall_diag_io_tick(). Slots are
 * claimed with a compare-and-swap and released after an idle second; a race
 * can only misattribute a few reads. */
#define IO_SLOTS 16
#define IO_REPORT_US (250u * 1000u)

typedef struct {
    volatile SceUID tid;
    volatile unsigned reads, seeks;
    volatile uint64_t bytes, us, max_us;
} IoSlot;

static IoSlot g_io[IO_SLOTS];

static IoSlot *io_slot(void)
{
    SceUID me = sceKernelGetThreadId();
    unsigned i;

    for (i = 0; i < IO_SLOTS; i++) {
        if (g_io[i].tid == me) {
            return &g_io[i];
        }
    }
    for (i = 0; i < IO_SLOTS; i++) {
        if (g_io[i].tid == 0 && __sync_bool_compare_and_swap(&g_io[i].tid, 0, me)) {
            return &g_io[i];
        }
    }
    return NULL;
}

static void io_account_read(uint64_t t0, SceSize bytes)
{
    IoSlot *slot = io_slot();
    uint64_t dt = now_us() - t0;

    if (slot == NULL) {
        return;
    }
    slot->reads++;
    slot->bytes += bytes;
    slot->us += dt;
    if (dt > slot->max_us) {
        slot->max_us = dt;
    }
}

static void io_account_seek(void)
{
    IoSlot *slot = io_slot();

    if (slot != NULL) {
        slot->seeks++;
    }
}

/* Called once a second by the hang watchdog thread. */
void stall_diag_io_tick(void)
{
    unsigned i;

    for (i = 0; i < IO_SLOTS; i++) {
        IoSlot *slot = &g_io[i];
        SceUID tid = slot->tid;

        if (tid == 0) {
            continue;
        }
        if (slot->reads == 0 && slot->seeks == 0) {
            slot->tid = 0; /* idle for a second: free the slot */
            continue;
        }
        if (slot->us >= IO_REPORT_US) {
            SceKernelThreadInfo info;

            memset(&info, 0, sizeof(info));
            info.size = sizeof(info);
            if (sceKernelGetThreadInfo(tid, &info) < 0) {
                snprintf(info.name, sizeof(info.name), "0x%x", (unsigned)tid);
            }
            g_logging_thread = sceKernelGetThreadId();
            platform_log("io: thread %s: %u reads (%u KiB), %u seeks, %u ms reading, longest %u ms", info.name,
                         slot->reads, (unsigned)(slot->bytes / 1024u), slot->seeks, (unsigned)(slot->us / 1000u),
                         (unsigned)(slot->max_us / 1000u));
            g_logging_thread = -1;
        }
        slot->reads = slot->seeks = 0;
        slot->bytes = slot->us = slot->max_us = 0;
    }
}

SceUID __real_sceIoOpen(const char *file, int flags, SceMode mode);
int __real_sceIoClose(SceUID fd);
SceSSize __real_sceIoRead(SceUID fd, void *buf, SceSize nbyte);
SceSSize __real_sceIoWrite(SceUID fd, const void *buf, SceSize nbyte);
SceOff __real_sceIoLseek(SceUID fd, SceOff offset, int whence);
int __real_sceIoPread(SceUID fd, void *data, SceSize size, SceOff offset);
long __real_sceIoLseek32(SceUID fd, long offset, int whence);
SceUID __real_sceIoDopen(const char *dirname);
int __real_sceIoDread(SceUID fd, SceIoDirent *dir);
int __real_sceIoDclose(SceUID fd);
int __real_sceIoGetstat(const char *file, SceIoStat *stat);
int __real_sceIoGetstatByFd(SceUID fd, SceIoStat *stat);
int __real_sceIoRemove(const char *file);
int __real_sceIoRename(const char *oldname, const char *newname);
int __real_sceIoMkdir(const char *dir, SceMode mode);

#define IO_SLOW(t0) (now_us() - (t0) >= SLOW_IO_US && may_log())
#define IO_MS(t0) ((unsigned)((now_us() - (t0)) / 1000u))

SceUID __wrap_sceIoOpen(const char *file, int flags, SceMode mode)
{
    uint64_t t0 = now_us();
    SceUID r = __real_sceIoOpen(file, flags, mode);
    if (IO_SLOW(t0)) {
        diag_log("sceIoOpen(%s, 0x%x) took %u ms -> 0x%x", file, flags, IO_MS(t0), (unsigned)r);
    }
    return r;
}

int __wrap_sceIoClose(SceUID fd)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoClose(fd);
    if (IO_SLOW(t0)) {
        diag_log("sceIoClose(0x%x) took %u ms", (unsigned)fd, IO_MS(t0));
    }
    return r;
}

SceSSize __wrap_sceIoRead(SceUID fd, void *buf, SceSize nbyte)
{
    uint64_t t0 = now_us();
    SceSSize r = __real_sceIoRead(fd, buf, nbyte);
    io_account_read(t0, r > 0 ? (SceSize)r : 0);
    if (IO_SLOW(t0)) {
        diag_log("sceIoRead(0x%x, %u bytes) took %u ms -> %d", (unsigned)fd, (unsigned)nbyte, IO_MS(t0), (int)r);
    }
    return r;
}

SceSSize __wrap_sceIoWrite(SceUID fd, const void *buf, SceSize nbyte)
{
    uint64_t t0 = now_us();
    SceSSize r = __real_sceIoWrite(fd, buf, nbyte);
    if (IO_SLOW(t0)) {
        diag_log("sceIoWrite(0x%x, %u bytes) took %u ms -> %d", (unsigned)fd, (unsigned)nbyte, IO_MS(t0), (int)r);
    }
    return r;
}

SceOff __wrap_sceIoLseek(SceUID fd, SceOff offset, int whence)
{
    uint64_t t0 = now_us();
    SceOff r = __real_sceIoLseek(fd, offset, whence);
    io_account_seek();
    if (IO_SLOW(t0)) {
        diag_log("sceIoLseek(0x%x, %lld, %d) took %u ms", (unsigned)fd, (long long)offset, whence, IO_MS(t0));
    }
    return r;
}

long __wrap_sceIoLseek32(SceUID fd, long offset, int whence)
{
    uint64_t t0 = now_us();
    long r = __real_sceIoLseek32(fd, offset, whence);
    io_account_seek();
    if (IO_SLOW(t0)) {
        diag_log("sceIoLseek32(0x%x, %ld, %d) took %u ms", (unsigned)fd, offset, whence, IO_MS(t0));
    }
    return r;
}

int __wrap_sceIoPread(SceUID fd, void *data, SceSize size, SceOff offset)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoPread(fd, data, size, offset);
    io_account_read(t0, r > 0 ? (SceSize)r : 0);
    if (IO_SLOW(t0)) {
        diag_log("sceIoPread(0x%x, %u bytes at %lld) took %u ms", (unsigned)fd, (unsigned)size, (long long)offset,
                 IO_MS(t0));
    }
    return r;
}

SceUID __wrap_sceIoDopen(const char *dirname)
{
    uint64_t t0 = now_us();
    SceUID r = __real_sceIoDopen(dirname);
    if (IO_SLOW(t0)) {
        diag_log("sceIoDopen(%s) took %u ms -> 0x%x", dirname, IO_MS(t0), (unsigned)r);
    }
    return r;
}

int __wrap_sceIoDread(SceUID fd, SceIoDirent *dir)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoDread(fd, dir);
    if (IO_SLOW(t0)) {
        diag_log("sceIoDread(0x%x) took %u ms", (unsigned)fd, IO_MS(t0));
    }
    return r;
}

int __wrap_sceIoDclose(SceUID fd)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoDclose(fd);
    if (IO_SLOW(t0)) {
        diag_log("sceIoDclose(0x%x) took %u ms", (unsigned)fd, IO_MS(t0));
    }
    return r;
}

int __wrap_sceIoGetstat(const char *file, SceIoStat *stat)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoGetstat(file, stat);
    if (IO_SLOW(t0)) {
        diag_log("sceIoGetstat(%s) took %u ms", file, IO_MS(t0));
    }
    return r;
}

int __wrap_sceIoGetstatByFd(SceUID fd, SceIoStat *stat)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoGetstatByFd(fd, stat);
    if (IO_SLOW(t0)) {
        diag_log("sceIoGetstatByFd(0x%x) took %u ms", (unsigned)fd, IO_MS(t0));
    }
    return r;
}

int __wrap_sceIoRemove(const char *file)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoRemove(file);
    if (IO_SLOW(t0)) {
        diag_log("sceIoRemove(%s) took %u ms", file, IO_MS(t0));
    }
    return r;
}

int __wrap_sceIoRename(const char *oldname, const char *newname)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoRename(oldname, newname);
    if (IO_SLOW(t0)) {
        diag_log("sceIoRename(%s -> %s) took %u ms", oldname, newname, IO_MS(t0));
    }
    return r;
}

int __wrap_sceIoMkdir(const char *dir, SceMode mode)
{
    uint64_t t0 = now_us();
    int r = __real_sceIoMkdir(dir, mode);
    if (IO_SLOW(t0)) {
        diag_log("sceIoMkdir(%s) took %u ms", dir, IO_MS(t0));
    }
    return r;
}

/* ---- Long sleeps (VitaGL's allocation retries) ---------------------------- */

int __real_sceKernelDelayThread(SceUInt delay);
int __real_sceKernelDelayThreadCB(SceUInt delay);

/* VitaGL's retries sleep on the thread that called GL: the main thread.
 * Other threads (Python's, the app's watchdogs) sleep a second at a time as a
 * matter of course. The first 100 long sleeps are logged, then one in 100. */
static SceUID g_main_thread = -1;

static void thread_registry_init(void);

void stall_diag_init(void)
{
    g_main_thread = sceKernelGetThreadId();
    thread_registry_init();
}

static void log_long_sleep(const char *what, SceUInt delay)
{
    static unsigned count;

    if (delay < LONG_SLEEP_US || sceKernelGetThreadId() != g_main_thread || !may_log()) {
        return;
    }
    count++;
    if (count <= 100 || count % 100 == 0) {
        diag_log("%s(%u ms) #%u", what, (unsigned)(delay / 1000u), count);
    }
}

int __wrap_sceKernelDelayThread(SceUInt delay)
{
    log_long_sleep("sceKernelDelayThread", delay);
    return __real_sceKernelDelayThread(delay);
}

int __wrap_sceKernelDelayThreadCB(SceUInt delay)
{
    log_long_sleep("sceKernelDelayThreadCB", delay);
    return __real_sceKernelDelayThreadCB(delay);
}

/* ---- VitaGL's error log ----------------------------------------------------
 *
 * LOG_ERRORS=1 prints through sceClibPrintf, which only a debugger sees.
 * platform_log calls __real_sceClibPrintf, so this does not loop. Kept: the
 * error lines, which start with VitaGL's source path ("source/...") or
 * "Shader Compiler: E]"; not
 * kept: HAVE_PROFILING's 30-frame summaries and the "unimplemented function"
 * notes for the optional entry points Ren'Py probes. Each distinct message
 * is logged the first 3 times, then every 1000th time with its count (Ren'Py
 * sets GL_TEXTURE_MAX_LEVEL, which VitaGL rejects, on every texture). */

int __real_sceClibPrintf(const char *fmt, ...);

#define SEEN_SLOTS 64

static unsigned seen_count(const char *msg)
{
    static uint32_t hashes[SEEN_SLOTS];
    static unsigned counts[SEEN_SLOTS];
    uint32_t h = 2166136261u;
    const unsigned char *p;
    unsigned i;

    for (p = (const unsigned char *)msg; *p; p++) {
        h = (h ^ *p) * 16777619u;
    }
    if (h == 0) {
        h = 1;
    }
    for (i = 0; i < SEEN_SLOTS; i++) {
        if (hashes[i] == h) {
            return ++counts[i];
        }
        if (hashes[i] == 0) {
            hashes[i] = h;
            counts[i] = 1;
            return 1;
        }
    }
    return 1; /* table full: log everything new */
}

int __wrap_sceClibPrintf(const char *fmt, ...)
{
    unsigned count;
    char msg[400];
    size_t n;
    va_list ap;

    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    n = strlen(msg);
    while (n > 0 && (msg[n - 1] == '\n' || msg[n - 1] == '\r')) {
        msg[--n] = '\0';
    }
    /* Also kept: the console shader compiler's errors (VitaGL's shark_log_cb,
     * "Shader Compiler: E] <message> on line N."), which say why a game's
     * shader did not compile (TEST_REPORT 7di). Warnings and notes are not. */
    if ((strncmp(msg, "source/", 7) != 0 && strncmp(msg, "Shader Compiler: E]", 19) != 0) ||
        strstr(msg, "Requested an unimplemented function") != NULL) {
        return (int)n;
    }
    count = seen_count(msg);
    if ((count <= 3 || count % 1000 == 0) && may_log()) {
        diag_log("vitagl: %s (x%u)", msg, count);
    }
    return (int)n;
}

/* ---- Audio ------------------------------------------------------------------ */

void __real_SDL_LockAudio(void);

void __wrap_SDL_LockAudio(void)
{
    uint64_t t0 = now_us();
    __real_SDL_LockAudio();
    if (now_us() - t0 >= 100000u && may_log()) {
        diag_log("SDL_LockAudio waited %u ms (the mixer callback held it)", IO_MS(t0));
    }
}

static SDL_AudioCallback g_audio_cb;
static uint64_t g_audio_buffer_us; /* duration of one callback's buffer */
static uint64_t g_audio_last_start;
static uint64_t g_audio_report_at;
static unsigned g_audio_calls, g_audio_late, g_audio_slow;
static uint64_t g_audio_worst_gap, g_audio_worst_run;

/* Called on SDL's audio thread. A gap between callbacks longer than two
 * buffers means the audio thread did not get the CPU in time (the device
 * plays silence); a callback running longer than one buffer means mixing
 * itself is too slow. Summarised at most every 10 s, only when it happened. */
static void timed_audio_callback(void *userdata, Uint8 *stream, int len)
{
    uint64_t t0 = now_us();
    uint64_t run;

    if (g_audio_last_start != 0) {
        uint64_t gap = t0 - g_audio_last_start;
        if (gap > 2 * g_audio_buffer_us) {
            g_audio_late++;
        }
        if (gap > g_audio_worst_gap) {
            g_audio_worst_gap = gap;
        }
    }
    g_audio_last_start = t0;
    g_audio_cb(userdata, stream, len);
    run = now_us() - t0;
    g_audio_calls++;
    if (run > g_audio_buffer_us) {
        g_audio_slow++;
    }
    if (run > g_audio_worst_run) {
        g_audio_worst_run = run;
    }
    if (t0 >= g_audio_report_at) {
        if (g_audio_late || g_audio_slow) {
            diag_log("audio: %u callbacks, %u late (gap > %u ms, worst %u ms), %u slow (worst %u ms)", g_audio_calls,
                     g_audio_late, (unsigned)(2 * g_audio_buffer_us / 1000u), (unsigned)(g_audio_worst_gap / 1000u),
                     g_audio_slow, (unsigned)(g_audio_worst_run / 1000u));
        }
        g_audio_calls = g_audio_late = g_audio_slow = 0;
        g_audio_worst_gap = g_audio_worst_run = 0;
        g_audio_report_at = t0 + 10u * 1000u * 1000u;
    }
}

int __real_SDL_OpenAudio(SDL_AudioSpec *desired, SDL_AudioSpec *obtained);

int __wrap_SDL_OpenAudio(SDL_AudioSpec *desired, SDL_AudioSpec *obtained)
{
    int r;

    if (desired == NULL || desired->callback == NULL || desired->freq <= 0) {
        return __real_SDL_OpenAudio(desired, obtained);
    }
    g_audio_cb = desired->callback;
    desired->callback = timed_audio_callback;
    g_audio_buffer_us = (uint64_t)desired->samples * 1000000u / (uint64_t)desired->freq;
    r = __real_SDL_OpenAudio(desired, obtained);
    if (obtained != NULL && r == 0 && obtained->freq > 0) {
        g_audio_buffer_us = (uint64_t)obtained->samples * 1000000u / (uint64_t)obtained->freq;
    }
    platform_log("audio: SDL_OpenAudio %d Hz, %d channels, %u-sample buffers (%u ms) -> %d", desired->freq,
                 desired->channels, (unsigned)desired->samples, (unsigned)(g_audio_buffer_us / 1000u), r);
    return r;
}

SDL_Thread *__real_SDL_CreateThread(SDL_ThreadFunction fn, const char *name, void *data);

/* Decoder priority (TEST_REPORT 7bn). SDL gives a new thread its creator's
 * priority; Ren'Py starts decoders from Python threads (0x9f), which outrank
 * the main thread (0xa0, lower numbers win). The Vita kernel does not
 * time-slice, so busy decoders could keep the main thread off every core
 * for 20 s at a time (run 18o). Decoders now run one step below the main
 * thread: it always wins a core, and the decoders still outrank nothing
 * that draws. The mixer itself is SDL's audio thread at 0x40, unchanged. */
static int g_decode_prio_logged;

SDL_Thread *__wrap_SDL_CreateThread(SDL_ThreadFunction fn, const char *name, void *data)
{
    SDL_Thread *thread;

    if (name != NULL && strncmp(name, "decode: ", 8) == 0) {
        platform_log("audio: opening %s", name + 8);
    }
    thread = __real_SDL_CreateThread(fn, name, data);
    if (thread != NULL && name != NULL && strncmp(name, "decode: ", 8) == 0 && g_main_prio > 0) {
        SceUID uid = (SceUID)SDL_GetThreadID(thread);
        int prio = g_main_prio + 1 <= 0xbf ? g_main_prio + 1 : 0xbf;
        int r = sceKernelChangeThreadPriority(uid, prio);

        if (!g_decode_prio_logged) {
            g_decode_prio_logged = 1;
            platform_log("audio: decoder threads run at priority 0x%x, below the main thread's 0x%x (7bn): %s", prio,
                         g_main_prio, r >= 0 ? "ok" : "sceKernelChangeThreadPriority failed");
        }
    }
    return thread;
}

/* ---- Thread registry, CPU accounting and freeze dump (7bm, 7bn) ------------
 *
 * Every thread created in the process goes through sceKernelCreateThread
 * (SDL, pthreads, VitaGL, ours), so the wrapper keeps a table; the main
 * thread is added by stall_diag_init. stall_diag_thread_tick(), once a second
 * from the hang watchdog, samples each thread's CPU time.
 *
 * Run 18o showed, during every freeze, Ren'Py's audio decoder threads using
 * a full core each ("decode: <file>", 1.1-1.2 s of CPU per second) while
 * every Python thread stayed READY with no CPU for 20 s. To see what that
 * CPU is spent on, the calls a decoder makes are timed per thread (FN_*
 * below: ffmpeg's demux/decode/resample steps, SDL_CondWait, and the GIL
 * through PyGILState_Ensure/Release, which Ren'Py's native code uses when it
 * calls back into Python). Reported:
 *   - "busy:" any thread other than the main one that used over BUSY_MS of
 *     CPU in a second, with its per-call breakdown (at most every 5 s per
 *     thread);
 *   - "freeze:" when no game frame has been presented for FREEZE_DUMP_S
 *     seconds, every thread: status, priority, CPU, wait object, CPU ms in
 *     the last second and the breakdown; repeated every 5 s while frozen. */
#define THREAD_SLOTS 96
#define STACK_TOP 48          /* distinct return addresses kept per thread */
#define STACK_SCAN_BYTES 16384u
#define STACK_SAMPLE_AFTER_US 2000000u
#define FREEZE_DUMP_S 3.0
#define BUSY_MS 600u

enum {
    FN_OPEN_INPUT,
    FN_FIND_INFO,
    FN_READ_FRAME,
    FN_SEND_PACKET,
    FN_RECV_FRAME,
    FN_SWR,
    FN_SEEK,
    FN_CONDWAIT,
    FN_GIL_WAIT,
    FN_GIL_HOLD,
    /* Sub-steps of open/probe (7bo): only in the slow-open breakdown. */
    FN_CODEC_OPEN,
    FN_PARSER,
    FN_PROBE_BUF,
    FN_AVIO_SEEK,
    FN_AVIO_SIZE,
    FN_AVIO_SKIP,
    FN_AVIO_READ,
    FN_RW_READ,
    FN_RW_SEEK,
    FN_VORBIS_PARSE,
    FN_GETTIME,
    FN_COUNT
};
#define FN_FIRST_SUB FN_CODEC_OPEN

static const char *const k_fn_names[FN_COUNT] = {
    "open", "probe", "read", "send", "recv", "resample", "seek", "condwait", "gil-wait", "gil-hold",
    "codec_open", "parser", "probe_buf", "avio_seek", "avio_size", "avio_skip", "avio_read", "rw_read", "rw_seek",
    "vorbis_parse", "gettime",
};

typedef struct {
    volatile SceUID uid;
    uint64_t last_run_us;
    unsigned run_ms; /* CPU time in the last sampled second */
    uint64_t busy_logged_us;
    /* Per-call totals, written only by the thread itself. */
    volatile unsigned fn_n[FN_COUNT];
    volatile uint64_t fn_us[FN_COUNT];
    unsigned prev_n[FN_COUNT];
    uint64_t prev_us[FN_COUNT];
    unsigned gil_depth;
    uint64_t gil_since;
    /* Stack sampling while an open/probe call is slow (7bo). */
    volatile uint64_t in_open_since; /* 0 when not inside open/probe */
    unsigned stack_samples;
    struct {
        uint32_t addr;
        unsigned count;
    } ret[STACK_TOP];
} ThreadSlot;

static ThreadSlot g_threads[THREAD_SLOTS];
static unsigned g_threads_logged;

static ThreadSlot *thread_register(SceUID uid)
{
    unsigned i;

    for (i = 0; i < THREAD_SLOTS; i++) {
        if (g_threads[i].uid == 0 && __sync_bool_compare_and_swap(&g_threads[i].uid, 0, uid)) {
            ThreadSlot *t = &g_threads[i];
            t->last_run_us = 0;
            t->run_ms = 0;
            t->busy_logged_us = 0;
            memset((void *)t->fn_n, 0, sizeof(t->fn_n));
            memset((void *)t->fn_us, 0, sizeof(t->fn_us));
            memset(t->prev_n, 0, sizeof(t->prev_n));
            memset(t->prev_us, 0, sizeof(t->prev_us));
            t->gil_depth = 0;
            t->gil_since = 0;
            t->in_open_since = 0;
            t->stack_samples = 0;
            memset(t->ret, 0, sizeof(t->ret));
            return t;
        }
    }
    return NULL;
}

static ThreadSlot *thread_self(void)
{
    SceUID me = sceKernelGetThreadId();
    unsigned i;

    for (i = 0; i < THREAD_SLOTS; i++) {
        if (g_threads[i].uid == me) {
            return &g_threads[i];
        }
    }
    return NULL;
}

static void fn_account(int fn, uint64_t t0)
{
    ThreadSlot *t = thread_self();

    if (t != NULL) {
        t->fn_n[fn]++;
        t->fn_us[fn] += now_us() - t0;
    }
}

/* Called from stall_diag_init (main thread, before any other thread). */
static void thread_registry_init(void)
{
    SceKernelThreadInfo info;

    thread_register(sceKernelGetThreadId());
    memset(&info, 0, sizeof(info));
    info.size = sizeof(info);
    if (sceKernelGetThreadInfo(sceKernelGetThreadId(), &info) >= 0) {
        g_main_prio = (int)info.currentPriority;
    }
}

SceUID __real_sceKernelCreateThread(const char *name, SceKernelThreadEntry entry, int initPriority,
                                    SceSize stackSize, SceUInt attr, int cpuAffinityMask,
                                    const SceKernelThreadOptParam *option);

/* While movies are converted (app/movie_prep.c, D-059) every new thread -
 * the converter's and FFmpeg's and x264's pthreads - starts at this
 * priority, below the launcher's UI thread: the Vita does not time-slice
 * threads of equal priority, and the UI must keep drawing. 0 = off. */
static volatile int g_forced_prio;

void stall_diag_force_new_thread_priority(int prio)
{
    g_forced_prio = prio;
}

int stall_diag_main_priority(void)
{
    return g_main_prio;
}

SceUID __wrap_sceKernelCreateThread(const char *name, SceKernelThreadEntry entry, int initPriority,
                                    SceSize stackSize, SceUInt attr, int cpuAffinityMask,
                                    const SceKernelThreadOptParam *option)
{
    SceUID uid;

    if (g_forced_prio > 0) {
        initPriority = g_forced_prio;
    }
    uid = __real_sceKernelCreateThread(name, entry, initPriority, stackSize, attr, cpuAffinityMask, option);

    if (uid >= 0) {
        thread_register(uid);
    }
    /* The first threads (SDL audio, pthreads, VitaGL) say what they ask for;
     * decode threads are one per sound and are logged as "audio: opening". */
    if (g_threads_logged < 24 && (name == NULL || strncmp(name, "decode: ", 8) != 0)) {
        char me[40];

        g_threads_logged++;
        thread_name(me, sizeof(me));
        platform_log("thread: created '%s' prio 0x%x stack %u KiB affinity 0x%x by '%s' -> 0x%x",
                     name ? name : "?", (unsigned)initPriority, (unsigned)(stackSize / 1024u),
                     (unsigned)cpuAffinityMask, me, (unsigned)uid);
    }
    return uid;
}

/* ---- Timed calls ---------------------------------------------------------- */

int __real_avformat_open_input(void **ps, const char *url, const void *fmt, void **options);
int __real_avformat_find_stream_info(void *ic, void **options);
int __real_av_read_frame(void *s, void *pkt);
int __real_avcodec_send_packet(void *avctx, const void *avpkt);
int __real_avcodec_receive_frame(void *avctx, void *frame);
int __real_swr_convert_frame(void *swr, void *output, const void *input);
int __real_av_seek_frame(void *s, int stream_index, int64_t timestamp, int flags);
int __real_SDL_CondWait(SDL_cond *cond, SDL_mutex *mutex);

/* Opening and probing a sound took 10-35 s on the device (7bo); every one
 * over 200 ms is logged with its thread. */
/* ---- Stack sampling (7bo) ----------------------------------------------------
 *
 * Opening or probing a sound took 10-42 s (device and Vita3K) with almost no
 * time in any call that can be wrapped: the time is inside ffmpeg's own
 * demuxer code. While a thread has been inside avformat_open_input or
 * avformat_find_stream_info for STACK_SAMPLE_AFTER_US, the watchdog thread
 * reads the top of that thread's stack once a second (same address space,
 * read only) and counts the words that are return addresses into this
 * program: inside its code segment and preceded by a call instruction. When
 * the slow call ends, its thread logs the most frequent ones; the addresses
 * persisting across samples are the call chain of the loop, symbolised
 * offline against the ELF (the image is loaded at its link address, S0). */
extern char _init[], _fini[]; /* bounds of the code segment (VitaSDK link script) */

static int is_return_address(uint32_t w)
{
    uintptr_t lo = (uintptr_t)_init, hi = (uintptr_t)_fini;
    uint32_t a = w & ~1u;

    if (a < lo + 8u || a >= hi) {
        return 0;
    }
    if (w & 1u) {
        /* Thumb: a 32-bit BL/BLX ends at a: first halfword 11110xxx..., second 11x1x... */
        uint16_t h1 = *(const uint16_t *)(uintptr_t)(a - 4u);
        uint16_t h2 = *(const uint16_t *)(uintptr_t)(a - 2u);
        return (h1 & 0xf800u) == 0xf000u && (h2 & 0xc000u) == 0xc000u;
    }
    /* ARM: BL (cond 1110, 1011) or BLX register. */
    {
        uint32_t insn = *(const uint32_t *)(uintptr_t)(a - 4u);
        return (insn & 0x0f000000u) == 0x0b000000u || (insn & 0x0ffffff0u) == 0x012fff30u;
    }
}

static void stack_sample(ThreadSlot *t, const SceKernelThreadInfo *info)
{
    uintptr_t top, bottom, p;

    if (info->stack == NULL || info->stackSize <= 0) {
        return;
    }
    top = (uintptr_t)info->stack + (uintptr_t)info->stackSize;
    bottom = (uintptr_t)info->stackSize > STACK_SCAN_BYTES ? top - STACK_SCAN_BYTES : (uintptr_t)info->stack;
    t->stack_samples++;
    for (p = top - 4u; p >= bottom; p -= 4u) {
        uint32_t w = *(const volatile uint32_t *)p;
        unsigned k, free_k = STACK_TOP;

        if (!is_return_address(w)) {
            continue;
        }
        for (k = 0; k < STACK_TOP; k++) {
            if (t->ret[k].addr == w) {
                t->ret[k].count++;
                break;
            }
            if (t->ret[k].addr == 0 && free_k == STACK_TOP) {
                free_k = k;
            }
        }
        if (k == STACK_TOP && free_k < STACK_TOP) {
            t->ret[free_k].addr = w;
            t->ret[free_k].count = 1;
        }
    }
}

/* Logs the return addresses seen in at least a quarter of the samples. */
static void stack_report(ThreadSlot *t, const char *what)
{
    char line[600];
    size_t used = 0;
    unsigned k, min = t->stack_samples / 4u ? t->stack_samples / 4u : 1u;

    if (t->stack_samples == 0) {
        return;
    }
    line[0] = '\0';
    for (k = 0; k < STACK_TOP; k++) {
        int w;

        if (t->ret[k].addr == 0 || t->ret[k].count < min) {
            continue;
        }
        w = snprintf(line + used, sizeof(line) - used, " %08x:%u", (unsigned)t->ret[k].addr, t->ret[k].count);
        if (w < 0 || (size_t)w >= sizeof(line) - used) {
            break;
        }
        used += (size_t)w;
    }
    diag_log("stack: %s, %u samples, return addresses (addr:count, outermost first):%s", what, t->stack_samples, line);
    t->stack_samples = 0;
    memset(t->ret, 0, sizeof(t->ret));
}

typedef struct {
    unsigned n[FN_COUNT];
    uint64_t us[FN_COUNT];
} FnSnapshot;

static void fn_snapshot(FnSnapshot *snap)
{
    ThreadSlot *t = thread_self();
    unsigned f;

    memset(snap, 0, sizeof(*snap));
    if (t == NULL) {
        return;
    }
    for (f = 0; f < FN_COUNT; f++) {
        snap->n[f] = t->fn_n[f];
        snap->us[f] = t->fn_us[f];
    }
}

static void log_slow_open(const char *what, uint64_t t0, const FnSnapshot *before)
{
    uint64_t dt = now_us() - t0;
    ThreadSlot *t = thread_self();
    char sub[400];
    size_t used = 0;
    unsigned f;

    if (dt < 200000u || !may_log()) {
        return;
    }
    sub[0] = '\0';
    for (f = FN_FIRST_SUB; t != NULL && f < FN_COUNT; f++) {
        unsigned n = t->fn_n[f] - before->n[f];
        unsigned ms = (unsigned)((t->fn_us[f] - before->us[f]) / 1000u);
        int w;

        if (n == 0) {
            continue;
        }
        w = snprintf(sub + used, sizeof(sub) - used, " %s %ux %ums", k_fn_names[f], n, ms);
        if (w < 0 || (size_t)w >= sizeof(sub) - used) {
            break;
        }
        used += (size_t)w;
    }
    for (f = FN_SEND_PACKET; t != NULL && f <= FN_RECV_FRAME; f++) {
        unsigned n = t->fn_n[f] - before->n[f];
        int w;

        if (n == 0) {
            continue;
        }
        w = snprintf(sub + used, sizeof(sub) - used, " %s %ux %ums", k_fn_names[f], n,
                     (unsigned)((t->fn_us[f] - before->us[f]) / 1000u));
        if (w < 0 || (size_t)w >= sizeof(sub) - used) {
            break;
        }
        used += (size_t)w;
    }
    diag_log("%s took %u ms; inside:%s", what, (unsigned)(dt / 1000u), used ? sub : " (no timed calls)");
}

int __wrap_avformat_open_input(void **ps, const char *url, const void *fmt, void **options)
{
    FnSnapshot before;
    uint64_t t0;
    int r;

    ThreadSlot *self = thread_self();

    fn_snapshot(&before);
    t0 = now_us();
    if (self != NULL) {
        self->stack_samples = 0;
        memset(self->ret, 0, sizeof(self->ret));
        self->in_open_since = t0;
    }
    r = __real_avformat_open_input(ps, url, fmt, options);
    if (self != NULL) {
        self->in_open_since = 0;
        stack_report(self, "avformat_open_input");
    }
    fn_account(FN_OPEN_INPUT, t0);
    log_slow_open("avformat_open_input", t0, &before);
    return r;
}

int __wrap_avformat_find_stream_info(void *ic, void **options)
{
    FnSnapshot before;
    uint64_t t0;
    int r;

    ThreadSlot *self = thread_self();

    fn_snapshot(&before);
    t0 = now_us();
    if (self != NULL) {
        self->stack_samples = 0;
        memset(self->ret, 0, sizeof(self->ret));
        self->in_open_since = t0;
    }
    r = __real_avformat_find_stream_info(ic, options);
    if (self != NULL) {
        self->in_open_since = 0;
        stack_report(self, "avformat_find_stream_info");
    }
    fn_account(FN_FIND_INFO, t0);
    log_slow_open("avformat_find_stream_info", t0, &before);
    return r;
}

/* Sub-steps (opaque pointers; the ABI only needs the argument widths). */
int __real_avcodec_open2(void *avctx, const void *codec, void **options);
int __real_av_parser_parse2(void *s, void *avctx, uint8_t **poutbuf, int *poutbuf_size, const uint8_t *buf,
                            int buf_size, int64_t pts, int64_t dts, int64_t pos);
int __real_av_probe_input_buffer2(void *pb, const void **fmt, const char *url, void *logctx, unsigned int offset,
                                  unsigned int max_probe_size);
int64_t __real_avio_seek(void *s, int64_t offset, int whence);
int64_t __real_avio_size(void *s);
int64_t __real_avio_skip(void *s, int64_t offset);
int __real_avio_read(void *s, unsigned char *buf, int size);
size_t __real_SDL_RWread(SDL_RWops *ctx, void *ptr, size_t size, size_t maxnum);
Sint64 __real_SDL_RWseek(SDL_RWops *ctx, Sint64 offset, int whence);
int __real_av_vorbis_parse_frame_flags(void *s, const uint8_t *buf, int buf_size, int *flags);
int64_t __real_av_gettime(void);

int __wrap_avcodec_open2(void *avctx, const void *codec, void **options)
{
    uint64_t t0 = now_us();
    ThreadSlot *self = thread_self();
    /* Probing (inside avformat_open_input/find_stream_info) keeps software
     * decoders; Ren'Py's own H.264 decoders may get the hardware (D-058). */
    int r = video_hw_open2(avctx, codec, options, self != NULL && self->in_open_since != 0);
    fn_account(FN_CODEC_OPEN, t0);
    return r;
}

int __wrap_av_parser_parse2(void *s, void *avctx, uint8_t **poutbuf, int *poutbuf_size, const uint8_t *buf,
                            int buf_size, int64_t pts, int64_t dts, int64_t pos)
{
    uint64_t t0 = now_us();
    int r = __real_av_parser_parse2(s, avctx, poutbuf, poutbuf_size, buf, buf_size, pts, dts, pos);
    fn_account(FN_PARSER, t0);
    return r;
}

int __wrap_av_probe_input_buffer2(void *pb, const void **fmt, const char *url, void *logctx, unsigned int offset,
                                  unsigned int max_probe_size)
{
    uint64_t t0 = now_us();
    int r = __real_av_probe_input_buffer2(pb, fmt, url, logctx, offset, max_probe_size);
    fn_account(FN_PROBE_BUF, t0);
    return r;
}

int64_t __wrap_avio_seek(void *s, int64_t offset, int whence)
{
    uint64_t t0 = now_us();
    int64_t r = __real_avio_seek(s, offset, whence);
    fn_account(FN_AVIO_SEEK, t0);
    return r;
}

int64_t __wrap_avio_size(void *s)
{
    uint64_t t0 = now_us();
    int64_t r = __real_avio_size(s);
    fn_account(FN_AVIO_SIZE, t0);
    return r;
}

int64_t __wrap_avio_skip(void *s, int64_t offset)
{
    uint64_t t0 = now_us();
    int64_t r = __real_avio_skip(s, offset);
    fn_account(FN_AVIO_SKIP, t0);
    return r;
}

int __wrap_avio_read(void *s, unsigned char *buf, int size)
{
    uint64_t t0 = now_us();
    int r = __real_avio_read(s, buf, size);
    fn_account(FN_AVIO_READ, t0);
    return r;
}

size_t __wrap_SDL_RWread(SDL_RWops *ctx, void *ptr, size_t size, size_t maxnum)
{
    uint64_t t0 = now_us();
    size_t r = __real_SDL_RWread(ctx, ptr, size, maxnum);
    fn_account(FN_RW_READ, t0);
    return r;
}

Sint64 __wrap_SDL_RWseek(SDL_RWops *ctx, Sint64 offset, int whence)
{
    uint64_t t0 = now_us();
    Sint64 r = __real_SDL_RWseek(ctx, offset, whence);
    fn_account(FN_RW_SEEK, t0);
    return r;
}

int __wrap_av_vorbis_parse_frame_flags(void *s, const uint8_t *buf, int buf_size, int *flags)
{
    uint64_t t0 = now_us();
    int r = __real_av_vorbis_parse_frame_flags(s, buf, buf_size, flags);
    fn_account(FN_VORBIS_PARSE, t0);
    return r;
}

int64_t __wrap_av_gettime(void)
{
    uint64_t t0 = now_us();
    int64_t r = __real_av_gettime();
    fn_account(FN_GETTIME, t0);
    return r;
}

int __wrap_av_read_frame(void *s, void *pkt)
{
    uint64_t t0 = now_us();
    int r = __real_av_read_frame(s, pkt);
    fn_account(FN_READ_FRAME, t0);
    return r;
}

int __wrap_avcodec_send_packet(void *avctx, const void *avpkt)
{
    uint64_t t0 = now_us();
    int r = __real_avcodec_send_packet(avctx, avpkt);
    fn_account(FN_SEND_PACKET, t0);
    video_stats_decode(avctx, now_us() - t0, 0);
    return r;
}

int __wrap_avcodec_receive_frame(void *avctx, void *frame)
{
    uint64_t t0 = now_us();
    int r = __real_avcodec_receive_frame(avctx, frame);
    fn_account(FN_RECV_FRAME, t0);
    video_stats_decode(avctx, now_us() - t0, r == 0);
    return r;
}

int __wrap_swr_convert_frame(void *swr, void *output, const void *input)
{
    uint64_t t0 = now_us();
    int r = __real_swr_convert_frame(swr, output, input);
    fn_account(FN_SWR, t0);
    return r;
}

int __wrap_av_seek_frame(void *s, int stream_index, int64_t timestamp, int flags)
{
    uint64_t t0 = now_us();
    int r = __real_av_seek_frame(s, stream_index, timestamp, flags);
    fn_account(FN_SEEK, t0);
    return r;
}

int __wrap_SDL_CondWait(SDL_cond *cond, SDL_mutex *mutex)
{
    uint64_t t0 = now_us();
    int r = __real_SDL_CondWait(cond, mutex);
    fn_account(FN_CONDWAIT, t0);
    return r;
}

/* PyGILState_STATE is an enum (int). Hold time is measured from the outermost
 * Ensure to the matching Release. */
int __real_PyGILState_Ensure(void);
void __real_PyGILState_Release(int state);

int __wrap_PyGILState_Ensure(void)
{
    uint64_t t0 = now_us();
    int r = __real_PyGILState_Ensure();
    ThreadSlot *t = thread_self();

    if (t != NULL) {
        t->fn_n[FN_GIL_WAIT]++;
        t->fn_us[FN_GIL_WAIT] += now_us() - t0;
        if (t->gil_depth++ == 0) {
            t->gil_since = now_us();
        }
    }
    return r;
}

void __wrap_PyGILState_Release(int state)
{
    ThreadSlot *t = thread_self();

    if (t != NULL && t->gil_depth > 0 && --t->gil_depth == 0) {
        t->fn_n[FN_GIL_HOLD]++;
        t->fn_us[FN_GIL_HOLD] += now_us() - t->gil_since;
    }
    __real_PyGILState_Release(state);
}

/* "read 120x 350ms recv 80x 400ms ..." for the calls made in the last
 * second; empty when none. */
static void fn_breakdown(ThreadSlot *t, char *out, size_t cap)
{
    size_t used = 0;
    unsigned f;

    out[0] = '\0';
    for (f = 0; f < FN_FIRST_SUB; f++) {
        unsigned n = t->fn_n[f] - t->prev_n[f];
        unsigned ms = (unsigned)((t->fn_us[f] - t->prev_us[f]) / 1000u);
        int w;

        if (n == 0 && ms == 0) {
            continue;
        }
        w = snprintf(out + used, cap - used, "%s%s %ux %ums", used ? ", " : " | ", k_fn_names[f], n, ms);
        if (w < 0 || (size_t)w >= cap - used) {
            break;
        }
        used += (size_t)w;
    }
}

static const char *status_name(unsigned st)
{
    switch (st) {
    case 0x01: return "RUN";
    case 0x02: return "READY";
    case 0x04: return "STANDBY";
    case 0x08: return "WAIT";
    case 0x10: return "SUSPEND";
    case 0x20: return "DORMANT";
    case 0x40: return "DEAD";
    default: return "?";
    }
}

double renpyvita_last_swap_time(void); /* sdl_gl_bridge.c */

void stall_diag_thread_tick(void)
{
    static double next_dump;
    double now = platform_time_seconds();
    double last = renpyvita_last_swap_time();
    uint64_t now_u = now_us();
    SceUID main_uid = g_main_thread;
    int dump = 0;
    unsigned i;

    if (last > 0.0 && now - last >= FREEZE_DUMP_S) {
        if (now >= next_dump) {
            dump = 1;
            next_dump = now + 5.0;
        }
    } else {
        next_dump = 0.0;
    }
    g_logging_thread = sceKernelGetThreadId();
    if (dump) {
        platform_log("freeze: no frame for %.1f s; threads (status prio cpu/last wait-type/id, CPU ms in the last "
                     "second | calls in the last second):", now - last);
    }
    for (i = 0; i < THREAD_SLOTS; i++) {
        ThreadSlot *t = &g_threads[i];
        SceKernelThreadInfo info;
        uint64_t run;
        char calls[256];
        unsigned f;

        if (t->uid == 0) {
            continue;
        }
        memset(&info, 0, sizeof(info));
        info.size = sizeof(info);
        if (sceKernelGetThreadInfo(t->uid, &info) < 0 || info.status == 0x40) {
            t->uid = 0; /* gone */
            continue;
        }
        if (t->in_open_since != 0 && now_u - t->in_open_since >= STACK_SAMPLE_AFTER_US) {
            stack_sample(t, &info);
        }
        run = (uint64_t)info.runClocks;
        t->run_ms = t->last_run_us != 0 && run >= t->last_run_us ? (unsigned)((run - t->last_run_us) / 1000u) : 0;
        t->last_run_us = run;
        fn_breakdown(t, calls, sizeof(calls));
        if (dump && info.status != 0x20) {
            platform_log("freeze:   %-28s %-7s 0x%03x cpu %d/%d wait 0x%x/0x%x %4u ms%s", info.name,
                         status_name(info.status), (unsigned)info.currentPriority, (int)info.currentCpuId,
                         (int)info.lastExecutedCpuId, (unsigned)info.waitType, (unsigned)info.waitId, t->run_ms,
                         calls);
        } else if (!dump && t->uid != main_uid && t->run_ms >= BUSY_MS && now_u - t->busy_logged_us >= 5000000u &&
                   strcmp(info.name, "renpyvita_hangwatch") != 0) {
            t->busy_logged_us = now_u;
            platform_log("busy: %s used %u ms of CPU in the last second (prio 0x%x, cpu %d/%d)%s", info.name,
                         t->run_ms, (unsigned)info.currentPriority, (int)info.currentCpuId,
                         (int)info.lastExecutedCpuId, calls);
        }
        for (f = 0; f < FN_COUNT; f++) {
            t->prev_n[f] = t->fn_n[f];
            t->prev_us[f] = t->fn_us[f];
        }
    }
    g_logging_thread = -1;
}

/* ---- Input evidence (milestone 19, TEST_REPORT 7bq) -------------------------
 *
 * The first touch and mouse events SDL hands to Ren'Py (pygame_sdl2 reads
 * them with SDL_PollEvent / SDL_WaitEvent), so a log says whether the
 * touchscreen reaches the game at all and at which coordinates. */
#define INPUT_LOG_MAX 24

static unsigned g_input_logged;

static void log_input_event(const SDL_Event *e)
{
    if (g_input_logged >= INPUT_LOG_MAX || e == NULL) {
        return;
    }
    switch (e->type) {
    case SDL_FINGERDOWN:
    case SDL_FINGERUP:
    case SDL_FINGERMOTION:
        if (e->type == SDL_FINGERMOTION && g_input_logged > INPUT_LOG_MAX / 2) {
            return; /* keep room for downs and ups */
        }
        g_input_logged++;
        platform_log("input: finger %s touch %lld finger %lld at (%.3f, %.3f)",
                     e->type == SDL_FINGERDOWN ? "down" : e->type == SDL_FINGERUP ? "up" : "motion",
                     (long long)e->tfinger.touchId, (long long)e->tfinger.fingerId, e->tfinger.x, e->tfinger.y);
        break;
    case SDL_MOUSEBUTTONDOWN:
    case SDL_MOUSEBUTTONUP:
        g_input_logged++;
        platform_log("input: mouse button %d %s at (%d, %d)%s", e->button.button,
                     e->type == SDL_MOUSEBUTTONDOWN ? "down" : "up", e->button.x, e->button.y,
                     e->button.which == SDL_TOUCH_MOUSEID ? " (from touch)" : "");
        break;
    default:
        break;
    }
}

int __real_SDL_PollEvent(SDL_Event *event);
int __real_SDL_WaitEvent(SDL_Event *event);

int __wrap_SDL_PollEvent(SDL_Event *event)
{
    int r = __real_SDL_PollEvent(event);

    if (r == 1) {
        log_input_event(event);
    }
    return r;
}

int __wrap_SDL_WaitEvent(SDL_Event *event)
{
    int r = __real_SDL_WaitEvent(event);

    if (r == 1) {
        log_input_event(event);
    }
    return r;
}

