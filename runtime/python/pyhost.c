/*
 * Runtime layer: Python host integration (see pyhost.h for scope).
 *
 * The sequence below is the cython probe (tests/device/cython_probe/probe.c)
 * that PASSED on a physical Vita on 2026-11-18 (TEST_REPORT 7l), lifted
 * into the application with only these changes:
 *   - logging goes through platform_log() instead of a dedicated fd;
 *   - file-existence checks use the same raw sceIoOpen pattern as the probes
 *     (they run before Py_Initialize, where no Python is involved);
 *   - the probes' [PASS]/[FAIL] markers become the app's phase-9 result.
 */

#include <stdlib.h>
#include <string.h>

/* Lengths of "#" formats (ime_open's y#) are Py_ssize_t: required since
 * Python 3.10, a SystemError otherwise (TEST_REPORT 7bt). */
#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include "platform/vita/video_stats.h"

#include <psp2/io/fcntl.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>

#include "platform/platform.h"
#include <malloc.h>
#include "renderer/renderer.h"
unsigned int _get_vita_heap_size(void); /* platform/vita/heap.c */

#include "runtime/python/gilwatch.h"
#include "runtime/python/pyhost.h"

/* Cython-generated initialisers for the pinned Ren'Py modules that are
 * linked into this executable (see tests/device/renpy_modules). They are
 * registered in the import table as submodules of the real `renpy` package,
 * which is imported from app0:/renpy.zip. */
/* Every upstream Ren'Py native module, statically linked. Generated from
 * upstream setup.py by tests/device/renpy_native/build_renpy_native.sh. */
extern struct _inittab renpy_native_inittab[];
extern const int renpy_native_module_count;

/* ---- _renpyvita: builtin module for live diagnostics ---------------------
 *
 * heartbeat(): records that a Python thread could run (it needs the GIL).
 * log(msg):    writes one line to the app log immediately, unlike the
 *              "lines" a check returns, which are logged only when it ends.
 *
 * The hang watchdog below watches the heartbeat (TEST_REPORT 7al). */

static volatile SceUInt32 g_heartbeat_us;     /* sceKernelGetProcessTimeLow */
static volatile unsigned g_heartbeat_count;

static PyObject *renpyvita_heartbeat(PyObject *self, PyObject *unused)
{
    (void)self;
    (void)unused;
    g_heartbeat_us = sceKernelGetProcessTimeLow();
    g_heartbeat_count++;
    Py_RETURN_NONE;
}

static PyObject *renpyvita_log(PyObject *self, PyObject *args)
{
    const char *msg;

    (void)self;
    if (!PyArg_ParseTuple(args, "s", &msg)) {
        return NULL;
    }
    platform_log("%s", msg);
    Py_RETURN_NONE;
}

/* ---- System keyboard (sceImeDialog) for Ren'Py inputs (milestone 20, D-054) ---
 *
 * ime_open(title, text, max_length): title and text are UTF-16LE bytes
 * (Python encodes); opens the Vita's keyboard dialog pre-filled with text.
 * Returns True when the dialog started. ime_poll(): None while it is open;
 * when it closes, (accepted, utf16le_bytes) and the dialog is terminated.
 * The dialog draws itself over the game while the bridge passes "a common
 * dialog is active" to vglSwapBuffers (sdl_gl_bridge.c). */
#include <psp2/ime_dialog.h>

#define RV_IME_MAX 512

static SceWChar16 g_ime_title[64];
static SceWChar16 g_ime_initial[RV_IME_MAX + 1];
static SceWChar16 g_ime_buffer[RV_IME_MAX + 1];
static int g_ime_open;

static void copy_utf16(SceWChar16 *dst, size_t cap, const char *src, Py_ssize_t bytes)
{
    size_t n = (size_t)bytes / 2;

    if (n > cap - 1) {
        n = cap - 1;
    }
    memcpy(dst, src, n * 2);
    dst[n] = 0;
}

static PyObject *renpyvita_ime_open(PyObject *self, PyObject *args)
{
    const char *title, *text;
    Py_ssize_t title_len, text_len;
    int max_len;
    SceImeDialogParam param;
    int r;

    (void)self;
    if (!PyArg_ParseTuple(args, "y#y#i", &title, &title_len, &text, &text_len, &max_len)) {
        return NULL;
    }
    if (g_ime_open || sceImeDialogGetStatus() != SCE_COMMON_DIALOG_STATUS_NONE) {
        Py_RETURN_FALSE;
    }
    if (max_len < 1 || max_len > RV_IME_MAX) {
        max_len = RV_IME_MAX;
    }
    copy_utf16(g_ime_title, sizeof(g_ime_title) / sizeof(g_ime_title[0]), title, title_len);
    copy_utf16(g_ime_initial, (size_t)max_len + 1, text, text_len);
    memset(g_ime_buffer, 0, sizeof(g_ime_buffer));

    sceImeDialogParamInit(&param);
    param.supportedLanguages = 0; /* the console's own languages */
    param.languagesForced = SCE_FALSE;
    param.type = SCE_IME_TYPE_DEFAULT;
    param.option = 0;
    param.textBoxMode = SCE_IME_DIALOG_TEXTBOX_MODE_WITH_CLEAR;
    param.maxTextLength = (SceUInt32)max_len;
    param.title = g_ime_title;
    param.initialText = g_ime_initial;
    param.inputTextBuffer = g_ime_buffer;
    r = sceImeDialogInit(&param);
    platform_log("ime: keyboard %s (max %d characters)%s", r >= 0 ? "opened" : "failed to open", max_len,
                 r >= 0 ? "" : "; see the error code");
    if (r < 0) {
        platform_log("ime: sceImeDialogInit returned 0x%08x", (unsigned)r);
        Py_RETURN_FALSE;
    }
    g_ime_open = 1;
    Py_RETURN_TRUE;
}

/* video_stats() -> (frames decoded, decode microseconds, frames shown,
 * RGBA conversion microseconds), totals since start over every movie
 * (platform/vita/video_stats.c; tests/fixtures/video_game). */
static PyObject *renpyvita_video_stats(PyObject *self, PyObject *unused)
{
    VideoStatsTotals t;

    (void)self;
    (void)unused;
    video_stats_totals(&t);
    return Py_BuildValue("(KKKK)", (unsigned long long)t.decoded, (unsigned long long)t.decode_us,
                         (unsigned long long)t.shown, (unsigned long long)t.convert_us);
}

double renpyvita_last_swap_time(void); /* renderer/vitagl/sdl_gl_bridge.c */

/* Seconds since the game last showed a frame, -1 before its first (D-067):
 * the launcher's freeze watch logs the main thread's Python stack when the
 * screen stops changing. */
static PyObject *renpyvita_frame_age(PyObject *self, PyObject *unused)
{
    double last = renpyvita_last_swap_time();

    (void)self;
    (void)unused;
    return PyFloat_FromDouble(last > 0.0 ? platform_time_seconds() - last : -1.0);
}

static PyObject *renpyvita_ime_poll(PyObject *self, PyObject *unused)
{
    SceImeDialogResult result;
    size_t n = 0;
    int accepted;

    (void)self;
    (void)unused;
    if (!g_ime_open) {
        return Py_BuildValue("(Oy#)", Py_False, "", (Py_ssize_t)0);
    }
    if (sceImeDialogGetStatus() != SCE_COMMON_DIALOG_STATUS_FINISHED) {
        Py_RETURN_NONE;
    }
    memset(&result, 0, sizeof(result));
    sceImeDialogGetResult(&result);
    sceImeDialogTerm();
    g_ime_open = 0;
    accepted = result.button == SCE_IME_DIALOG_BUTTON_ENTER;
    while (n < RV_IME_MAX && g_ime_buffer[n] != 0) {
        n++;
    }
    platform_log("ime: keyboard closed (%s, %u characters)", accepted ? "OK" : "cancelled", (unsigned)n);
    return Py_BuildValue("(Oy#)", accepted ? Py_True : Py_False, (const char *)g_ime_buffer, (Py_ssize_t)(n * 2));
}

/* heap_info() -> (heap bytes, bytes in use, big-heap mode) as renpy7.bin's
 * (runtime/python2/pyhost2.c): the launcher marks a Ren'Py 8 game that
 * fills the heap for eboot.bin's big-heap mode (TEST_REPORT 7dl). */
static PyObject *renpyvita_heap_info(PyObject *self, PyObject *unused)
{
    unsigned int _get_vita_heap_size(void);
    extern int renpyvita_big_heap;
    struct mallinfo mi = mallinfo();

    (void)self;
    (void)unused;
    return Py_BuildValue("(kki)", (unsigned long)_get_vita_heap_size(), (unsigned long)mi.uordblks,
                         renpyvita_big_heap);
}

static PyMethodDef k_renpyvita_methods[] = {
    {"heartbeat", renpyvita_heartbeat, METH_NOARGS, "Record that a Python thread ran."},
    {"log", renpyvita_log, METH_VARARGS, "Write one line to the RenPy-Vita log now."},
    {"ime_open", renpyvita_ime_open, METH_VARARGS, "Open the system keyboard (UTF-16LE title, text, max length)."},
    {"ime_poll", renpyvita_ime_poll, METH_NOARGS, "None while the keyboard is open, then (accepted, UTF-16LE text)."},
    {"video_stats", renpyvita_video_stats, METH_NOARGS,
     "(frames decoded, decode us, frames shown, conversion us) since start, all movies."},
    {"frame_age", renpyvita_frame_age, METH_NOARGS, "Seconds since the last frame was shown, -1 before the first."},
    {"heap_info", renpyvita_heap_info, METH_NOARGS, "(heap bytes, bytes in use, big-heap mode)."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef k_renpyvita_module = {
    PyModuleDef_HEAD_INIT, "_renpyvita", "RenPy-Vita host services.", -1, k_renpyvita_methods,
    NULL, NULL, NULL, NULL,
};

static PyObject *PyInit__renpyvita(void)
{
    return PyModule_Create(&k_renpyvita_module);
}

/* ---- Hang watchdog ----------------------------------------------------------
 *
 * A Python-level watchdog cannot report a hang in which a thread keeps the
 * GIL inside C: it needs the GIL itself (TEST_REPORT 7ak). This native thread
 * needs nothing from Python. While armed, once heartbeats have started, a gap
 * longer than PYHOST_HANG_TIMEOUT_US means no Python thread has run for that
 * long: it logs the fact and traps, so that the core dump records the PC and
 * LR of every thread, including the one stuck in C. It runs at the highest
 * user priority so that spinning threads cannot starve it. */

#define PYHOST_HANG_TIMEOUT_US (45u * 1000u * 1000u)
#define PYHOST_HANGWATCH_PRIORITY 64 /* highest user-thread priority (user range 64..191) */

static volatile int g_hangwatch_armed;
static SceUID g_hangwatch_thread = -1;

/* Memory while a game runs (TEST_REPORT 7bc): newlib heap use, user RAM
 * outside it, VitaGL pools. */
size_t bigbuf_cached_bytes(void); /* renderer/vitagl/gl_unpack_emul.c */
extern volatile unsigned renpyvita_large_live, renpyvita_large_fallbacks; /* platform/vita/heap.c */
extern volatile size_t renpyvita_large_bytes, renpyvita_large_peak;

static void pyhost_log_memory(void)
{
    struct mallinfo mi = mallinfo();
    PlatformMemoryInfo mem;
    size_t vram = 0, glram = 0;

    platform_get_memory_info(&mem);
    renderer_vitagl_pool_free(&vram, &glram);
    /* GIL hand-offs per second since the last line (7bn): a few hundred is
     * normal; tens of thousands would mean waiters are not sleeping. */
    static unsigned long prev_switches;
    static double prev_t;
    GilSample gs;
    double now = platform_time_seconds();
    double switches_per_s = -1.0;

    if (gilwatch_sample(&gs)) {
        if (prev_t > 0.0 && now > prev_t) {
            switches_per_s = (double)(gs.switch_number - prev_switches) / (now - prev_t);
        }
        prev_switches = gs.switch_number;
        prev_t = now;
    }
    platform_log("mem: heap in use %.1f MiB (arena %.1f of %.1f MiB) | large blocks %u, %.1f MiB (peak %.1f, "
                 "%u fell back to the heap; %.0f MiB reusable upload buffers) | user RAM free %.1f MiB | VitaGL free: "
                 "vram %.1f MiB, ram %.1f MiB | GIL switches %.0f/s",
                 mi.uordblks / 1048576.0, mi.arena / 1048576.0, _get_vita_heap_size() / 1048576.0,
                 renpyvita_large_live, renpyvita_large_bytes / 1048576.0, renpyvita_large_peak / 1048576.0,
                 renpyvita_large_fallbacks, bigbuf_cached_bytes() / 1048576.0, mem.user_free / 1048576.0,
                 vram / 1048576.0, glram / 1048576.0, switches_per_s);
}

/* GIL holds (TEST_REPORT 7bk). The stack watchdog's thread asks for the GIL
 * every 5 s and Ren'Py's audio thread more often, so the same holder with no
 * switch for GIL_REPORT_S seconds means that thread is stuck in a C call that
 * keeps the GIL. Logged when it is noticed (with the GL call in progress, if
 * any) and again when it ends. */
#define GIL_REPORT_S 6u

const char *renpyvita_gl_busy(double *since); /* sdl_gl_bridge.c */
void stall_diag_io_tick(void);                 /* platform/vita/stall_diag.c */
void stall_diag_thread_tick(void);

static void pyhost_gil_tick(void)
{
    static GilSample prev;
    static unsigned held;
    static int reported;
    GilSample now;

    if (!gilwatch_sample(&now)) {
        return;
    }
    if (now.locked && now.switch_number == prev.switch_number && now.holder_ident == prev.holder_ident) {
        held++;
        if (held == GIL_REPORT_S || (reported && held % 10u == 0)) {
            double since = 0.0;
            const char *gl = renpyvita_gl_busy(&since);
            char what[96] = "";

            if (gl != NULL) {
                snprintf(what, sizeof(what), "; GL call in progress: %s for %.1f s", gl,
                         platform_time_seconds() - since);
            }
            platform_log("gil: thread %#lx has held the GIL for %u s without a switch%s", now.holder_ident, held,
                         what);
            reported = 1;
        }
    } else {
        if (reported) {
            platform_log("gil: thread %#lx released the GIL after about %u s", prev.holder_ident, held + 1u);
        }
        held = 0;
        reported = 0;
    }
    prev = now;
}

static int pyhost_hangwatch_main(SceSize args, void *argp)
{
    unsigned tick = 0;

    (void)args;
    (void)argp;
    for (;;) {
        SceUInt32 age;

        sceKernelDelayThread(1000 * 1000);
        if (!g_hangwatch_armed || g_heartbeat_count == 0) {
            continue;
        }
        if (++tick % 15 == 0) {
            pyhost_log_memory();
        }
        pyhost_gil_tick();
        stall_diag_io_tick();
        stall_diag_thread_tick();
        video_stats_tick();
        age = sceKernelGetProcessTimeLow() - g_heartbeat_us;
        if (age > PYHOST_HANG_TIMEOUT_US) {
            platform_log("hangwatch: no Python heartbeat for %.1f s (after %u beats): a thread is holding "
                         "the GIL inside C or the scheduler starves Python threads; trapping deliberately so "
                         "the core dump records every thread's PC/LR",
                         (double)age / 1e6, g_heartbeat_count);
            platform_log_flush();
            __builtin_trap();
        }
    }
    return 0;
}

static void pyhost_hangwatch_arm(int armed)
{
    if (armed && g_hangwatch_thread < 0) {
        g_hangwatch_thread = sceKernelCreateThread("renpyvita_hangwatch", pyhost_hangwatch_main,
                                                   PYHOST_HANGWATCH_PRIORITY, 0x10000, 0, 0, NULL);
        if (g_hangwatch_thread < 0) {
            platform_log("hangwatch: sceKernelCreateThread failed 0x%08x; no hang watchdog",
                         (unsigned)g_hangwatch_thread);
            return;
        }
        sceKernelStartThread(g_hangwatch_thread, 0, NULL);
    }
    g_heartbeat_count = 0;
    g_hangwatch_armed = armed;
    platform_log("hangwatch: %s (timeout %u s after the first heartbeat)", armed ? "armed" : "disarmed",
                 PYHOST_HANG_TIMEOUT_US / 1000000u);
}

/* Defined below; used by the environment logger, which runs before it. */
static int pyhost_log_python_error(const char *where);

/* Locations of the pure-Python standard library, priority order. The VPK
 * ships python312.zip next to eboot.bin (app0:); the ux0: path is the
 * documented shared location for a loose install. */
struct pyhost_stdlib_candidate {
    const char *narrow;
    const wchar_t *wide;
};

static const struct pyhost_stdlib_candidate k_stdlib_candidates[] = {
    { "app0:/python312.zip",               L"app0:/python312.zip" },
    { "ux0:data/RenPy-Vita/python312.zip", L"ux0:data/RenPy-Vita/python312.zip" },
    { "app0:/python3.12",                  L"app0:/python3.12" },
};

/* The pinned upstream Ren'Py package (pure Python, packed by
 * tools/pack_renpy_zip.py). Required: `import renpy.pydict` resolves the
 * parent package from here, and phases 10+ import the real engine modules. */
static const struct pyhost_stdlib_candidate k_renpy_zip_candidates[] = {
    { "app0:/renpy.zip",               L"app0:/renpy.zip" },
    { "ux0:data/RenPy-Vita/renpy.zip", L"ux0:data/RenPy-Vita/renpy.zip" },
};

static int pyhost_path_exists(const char *path)
{
    SceUID fd = sceIoOpen(path, SCE_O_RDONLY, 0);

    if (fd < 0) {
        return 0;
    }
    sceIoClose(fd);
    return 1;
}

/* Replace sys.path with exactly the device paths we validated, and drop any
 * importer cached for a previous value. Called after initialisation so the
 * entries cannot have been rewritten behind our back. */
static int pyhost_apply_sys_path(const char *const *paths, size_t count)
{
    PyObject *list = PyList_New(0);
    PyObject *cache;

    if (list == NULL) {
        return 0;
    }
    for (size_t i = 0; i < count; ++i) {
        PyObject *item = PyUnicode_FromString(paths[i]);
        if (item == NULL) {
            Py_DECREF(list);
            return 0;
        }
        if (PyList_Append(list, item) < 0) {
            Py_DECREF(item);
            Py_DECREF(list);
            return 0;
        }
        Py_DECREF(item);
    }

    if (PySys_SetObject("path", list) < 0) {
        Py_DECREF(list);
        return 0;
    }
    Py_DECREF(list);

    cache = PySys_GetObject("path_importer_cache"); /* borrowed */
    if (cache != NULL && PyDict_Check(cache)) {
        PyDict_Clear(cache);
    }
    return 1;
}

/* Log what the interpreter can actually see. These facts are cheap and they
 * are the difference between a diagnosable failure and a guess: the first
 * phase-11 run failed at `import renpy` with nothing else in the log. */
static void pyhost_log_environment(void)
{
    static const char k_script[] =
        "import sys, os\n"
        "_diag = []\n"
        "def _d(text):\n"
        "    _diag.append(str(text))\n"
        "_d('sys.path=%r' % (sys.path,))\n"
        "_d('sys.flags.no_site=%r' % (sys.flags.no_site,))\n"
        "try:\n"
        "    _d('cwd=%r' % (os.getcwd(),))\n"
        "except Exception as _e:\n"
        "    _d('cwd: %s: %s' % (type(_e).__name__, _e))\n"
        "import zipimport\n"
        "for _p in ('app0:/python312.zip', 'app0:/renpy.zip'):\n"
        "    try:\n"
        "        _st = os.stat(_p)\n"
        "        _d('stat %s size=%d' % (_p, _st.st_size))\n"
        "    except Exception as _e:\n"
        "        _d('stat %s: %s: %s' % (_p, type(_e).__name__, _e))\n"
        "    try:\n"
        "        _z = zipimport.zipimporter(_p)\n"
        "        _d('zipimporter %s entries=%d' % (_p, len(getattr(_z, '_files', {}))))\n"
        "    except Exception as _e:\n"
        "        _d('zipimporter %s: %s: %s' % (_p, type(_e).__name__, _e))\n";
    PyObject *main_module;
    PyObject *globals;
    PyObject *result;
    PyObject *diag;
    Py_ssize_t count;

    main_module = PyImport_AddModule("__main__");
    if (main_module == NULL) {
        pyhost_log_python_error("access __main__ for environment log");
        return;
    }
    globals = PyModule_GetDict(main_module); /* borrowed */
    result = PyRun_String(k_script, Py_file_input, globals, globals);
    if (result == NULL) {
        pyhost_log_python_error("log environment");
        return;
    }
    Py_DECREF(result);

    diag = PyDict_GetItemString(globals, "_diag"); /* borrowed */
    if (diag == NULL || !PyList_Check(diag)) {
        platform_log("python: environment log produced no _diag list");
        return;
    }
    count = PyList_Size(diag);
    for (Py_ssize_t i = 0; i < count; ++i) {
        PyObject *item = PyList_GetItem(diag, i); /* borrowed */
        const char *text = PyUnicode_AsUTF8(item);
        if (text != NULL) {
            platform_log("python: env %s", text);
        } else {
            PyErr_Clear();
        }
    }
}

static int pyhost_add_search_path(PyConfig *config, const wchar_t *path)
{
    PyStatus status = PyWideStringList_Append(&config->module_search_paths, path);

    if (PyStatus_Exception(status)) {
        platform_log("python: FAIL PyWideStringList_Append: %s",
                     status.err_msg ? status.err_msg : "unknown");
        return 0;
    }
    return 1;
}

/* Walk the traceback by hand instead of importing the `traceback` module.
 * When the import system itself is what broke, importing anything to format
 * the error fails too - the first phase-11 run printed the exception type and
 * message but no frames, because `import traceback` was failing for exactly
 * the reason being reported (TEST_REPORT 7y). */
static void pyhost_log_traceback(PyObject *traceback)
{
    PyObject *tb;
    int depth = 0;

    if (traceback == NULL || traceback == Py_None) {
        return;
    }

    Py_INCREF(traceback);
    tb = traceback;
    while (tb != NULL && tb != Py_None && depth < 32) {
        PyObject *frame = PyObject_GetAttrString(tb, "tb_frame");
        PyObject *lineno = PyObject_GetAttrString(tb, "tb_lineno");
        PyObject *code = (frame != NULL) ? PyObject_GetAttrString(frame, "f_code") : NULL;
        PyObject *filename = (code != NULL) ? PyObject_GetAttrString(code, "co_filename") : NULL;
        PyObject *name = (code != NULL) ? PyObject_GetAttrString(code, "co_name") : NULL;
        const char *file_text = (filename != NULL && PyUnicode_Check(filename))
                                    ? PyUnicode_AsUTF8(filename) : NULL;
        const char *name_text = (name != NULL && PyUnicode_Check(name))
                                    ? PyUnicode_AsUTF8(name) : NULL;
        long line = (lineno != NULL && PyLong_Check(lineno)) ? PyLong_AsLong(lineno) : -1L;

        platform_log("python:   at %s:%ld in %s",
                     file_text ? file_text : "?",
                     line,
                     name_text ? name_text : "?");

        Py_XDECREF(filename);
        Py_XDECREF(name);
        Py_XDECREF(code);
        Py_XDECREF(lineno);
        Py_XDECREF(frame);

        PyObject *next = PyObject_GetAttrString(tb, "tb_next");
        Py_DECREF(tb);
        tb = next;
        PyErr_Clear();
        ++depth;
    }
    Py_XDECREF(tb);
}

static int pyhost_log_python_error(const char *where)
{
    PyObject *type = NULL;
    PyObject *value = NULL;
    PyObject *traceback = NULL;

    PyErr_Fetch(&type, &value, &traceback);
    PyErr_NormalizeException(&type, &value, &traceback);

    platform_log("python: FAIL %s: exception raised", where);
    if (type != NULL) {
        PyObject *name = PyObject_GetAttrString(type, "__name__");
        if (name != NULL && PyUnicode_Check(name)) {
            platform_log("python:   type=%s", PyUnicode_AsUTF8(name));
        }
        Py_XDECREF(name);
        PyErr_Clear();
    }
    if (value != NULL) {
        /* The fetched value is an exception instance, not a str: str() is
         * what produces "No module named 'x'". */
        PyObject *text = PyObject_Str(value);
        if (text != NULL && PyUnicode_Check(text)) {
            platform_log("python:   value=%s", PyUnicode_AsUTF8(text));
        }
        Py_XDECREF(text);
        PyErr_Clear();
    }

    /* Log the full traceback. This phase can fail deep inside upstream
     * renpy/__init__.py; the module and line are the useful part of the
     * diagnosis, and the walker needs no imports to produce them. */
    if (traceback != NULL && traceback != Py_None) {
        pyhost_log_traceback(traceback);
    }

    Py_XDECREF(type);
    Py_XDECREF(value);
    Py_XDECREF(traceback);
    PyErr_Clear();
    return 0;
}

int pyhost_selftest(void)
{
    PyConfig config;
    PyStatus status;
    int have_stdlib = 0;
    size_t i;
    PlatformMemoryInfo mem;
    uint32_t ram_before;

    platform_get_memory_info(&mem);
    ram_before = mem.user_free;
    platform_log("python: phase 9 start, user ram free=%u", (unsigned)ram_before);

    /* Step 1: inittab entries must be registered before Py_Initialize.
     * The `renpy` package itself comes from renpy.zip (real upstream
     * __init__.py); only the compiled Cython submodules are built in. */
    if (PyImport_ExtendInittab(renpy_native_inittab) < 0) {
        platform_log("python: FAIL PyImport_ExtendInittab");
        return 0;
    }
    if (PyImport_AppendInittab("_renpyvita", PyInit__renpyvita) < 0) {
        platform_log("python: FAIL PyImport_AppendInittab(_renpyvita)");
        return 0;
    }
    platform_log("python: [1/7] registered %d upstream native modules (renpy.*, _renpy) and _renpyvita",
                 renpy_native_module_count);

    /* Step 2: configuration. No argv, no signals, no environment. */
    PyConfig_InitPythonConfig(&config);
    config.parse_argv = 0;
    config.install_signal_handlers = 0;
    config.use_environment = 0;
    config.write_bytecode = 0;
    config.module_search_paths_set = 1;
    /* -S: do not run site.main() during initialisation.
     *
     * site.py ends with `if not sys.flags.no_site: main()`, and main() calls
     * removeduppaths(), which makes every sys.path entry absolute with
     * os.path.abspath(). posixpath.isabs("app0:/renpy.zip") is False (it does
     * not start with "/"), so the entries become "/app0:/renpy.zip" - paths
     * the Vita cannot open. encodings is imported before site.main() runs, so
     * initialisation still succeeds; every later import then fails with
     * "No module named 'renpy'". That is exactly what the first phase-11 run
     * showed (docs/TEST_REPORT.md 7y). sys.flags.no_site also keeps the
     * rewrite from happening when Ren'Py itself imports site later.
     */
    config.site_import = 0;

    /* The paths we validated, kept so sys.path can be re-asserted verbatim
     * after initialisation (D-029). */
    const char *search_paths[8];
    size_t search_path_count = 0;

    for (i = 0; i < sizeof(k_stdlib_candidates) / sizeof(k_stdlib_candidates[0]); ++i) {
        const struct pyhost_stdlib_candidate *candidate = &k_stdlib_candidates[i];

        if (!pyhost_path_exists(candidate->narrow)) {
            continue;
        }
        platform_log("python: found stdlib %s", candidate->narrow);
        if (pyhost_add_search_path(&config, candidate->wide)) {
            have_stdlib = 1;
            if (search_path_count < sizeof(search_paths) / sizeof(search_paths[0])) {
                search_paths[search_path_count++] = candidate->narrow;
            }
        }
    }
    if (!have_stdlib) {
        platform_log("python: FAIL no stdlib found (expected app0:/python312.zip in the VPK)");
        PyConfig_Clear(&config);
        return 0;
    }
    platform_log("python: [2/7] config with %d stdlib search path(s)", have_stdlib);

    /* The real Ren'Py package is required: it is the parent of the built-in
     * Cython submodules and the source of every engine module from phase 11
     * onward. */
    int have_renpy = 0;
    for (i = 0; i < sizeof(k_renpy_zip_candidates) / sizeof(k_renpy_zip_candidates[0]); ++i) {
        const struct pyhost_stdlib_candidate *candidate = &k_renpy_zip_candidates[i];

        if (!pyhost_path_exists(candidate->narrow)) {
            continue;
        }
        platform_log("python: found renpy package %s", candidate->narrow);
        if (pyhost_add_search_path(&config, candidate->wide)) {
            have_renpy = 1;
            if (search_path_count < sizeof(search_paths) / sizeof(search_paths[0])) {
                search_paths[search_path_count++] = candidate->narrow;
            }
        }
    }
    if (!have_renpy) {
        platform_log("python: FAIL no renpy.zip found (expected app0:/renpy.zip in the VPK)");
        PyConfig_Clear(&config);
        return 0;
    }

    status = PyConfig_SetString(&config, &config.program_name, L"RenPyVita");
    if (PyStatus_Exception(status)) {
        platform_log("python: FAIL PyConfig_SetString: %s",
                     status.err_msg ? status.err_msg : "unknown");
        PyConfig_Clear(&config);
        return 0;
    }

    /* Step 3: initialisation. */
    double init_start = platform_time_seconds();
    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        platform_log("python: FAIL Py_InitializeFromConfig: %s",
                     status.err_msg ? status.err_msg : "unknown");
        return 0;
    }
    platform_log("python: [3/7] initialised, Python %s (%.2f s)",
                 Py_GetVersion(), platform_time_seconds() - init_start);

    /* Re-assert sys.path and drop importers cached for any other spelling of
     * these paths. With -S nothing should have touched it, but the whole
     * phase depends on the interpreter seeing exactly the paths the device
     * can open, so check the effect instead of trusting the flag (D-025). */
    if (!pyhost_apply_sys_path(search_paths, search_path_count)) {
        pyhost_log_python_error("apply sys.path");
        return 0;
    }
    pyhost_log_environment();

    /* Step 4: execute Python and read a value back. */
    if (PyRun_SimpleString(
            "import sys\n"
            "sys.stdout = sys.stderr\n"
            "value = sum(i * i for i in range(1000))\n"
            "text = 'renpy-vita-' + str(value)\n") != 0) {
        pyhost_log_python_error("PyRun_SimpleString");
        return 0;
    }

    PyObject *main_module = PyImport_AddModule("__main__");
    if (main_module == NULL) {
        pyhost_log_python_error("access __main__");
        return 0;
    }
    PyObject *globals = PyModule_GetDict(main_module); /* borrowed */
    PyObject *result = PyRun_String("text", Py_eval_input, globals, globals);
    if (result == NULL) {
        pyhost_log_python_error("eval 'text'");
        return 0;
    }
    const char *text = PyUnicode_Check(result) ? PyUnicode_AsUTF8(result) : NULL;
    platform_log("python: [4/7] executed Python, text=%s", text ? text : "<not a str>");
    int step4 = text != NULL && strcmp(text, "renpy-vita-332833500") == 0;
    Py_DECREF(result);
    if (!step4) {
        platform_log("python: FAIL wrong value (expected renpy-vita-332833500)");
        return 0;
    }

    /* Step 5: import the Cython module and exercise its real API. This is
     * also the first import that goes through the zip, so its duration is the
     * number that bytecode precompilation is meant to change; and
     * renpy.__file__ says whether the .pyc or the .py was used. */
    double import_start = platform_time_seconds();
    PyObject *pydict_module = PyImport_ImportModule("renpy.pydict");
    if (pydict_module == NULL) {
        pyhost_log_python_error("import renpy.pydict");
        return 0;
    }
    platform_log("python: [5/7] imported renpy.pydict in %.2f s",
                 platform_time_seconds() - import_start);
    PyObject *renpy_module = PyImport_ImportModule("renpy");
    if (renpy_module != NULL) {
        PyObject *file_attr = PyObject_GetAttrString(renpy_module, "__file__");
        if (file_attr != NULL && PyUnicode_Check(file_attr)) {
            const char *file_text = PyUnicode_AsUTF8(file_attr);
            platform_log("python: [5/7] renpy.__file__=%s",
                         file_text ? file_text : "<not utf-8>");
        } else {
            PyErr_Clear();
            platform_log("python: [5/7] renpy.__file__ is not a string");
        }
        Py_XDECREF(file_attr);
        Py_DECREF(renpy_module);
    } else {
        pyhost_log_python_error("import renpy after renpy.pydict");
        Py_DECREF(pydict_module);
        return 0;
    }
    result = PyRun_String(
        "import renpy.pydict as pydict\n"
        "a, b, c, d = 'alpha', 'beta', 'gamma', 'delta'\n"
        "old = pydict.DictItems({a: 1, b: 2, c: 3})\n"
        "new = pydict.DictItems({a: 1, b: 20, d: 4})\n"
        "changes = pydict.find_changes(old, new, 'DELETED')\n"
        "check_ok = (changes == {b: 2, c: 3, d: 'DELETED'})\n",
        Py_file_input, globals, globals);
    if (result == NULL) {
        pyhost_log_python_error("pydict checks");
        Py_DECREF(pydict_module);
        return 0;
    }
    Py_DECREF(result);
    result = PyRun_String("check_ok", Py_eval_input, globals, globals);
    int check_ok = result != NULL && result == Py_True;
    Py_XDECREF(result);
    Py_DECREF(pydict_module);
    if (!check_ok) {
        platform_log("python: FAIL pydict check_ok is not True");
        return 0;
    }
    platform_log("python: [5/7] DictItems/find_changes check passed");

    /* Step 6: allocator. The 7l probe only did memset+free; phase 9's first
     * attempt added an XOR-of-sampled-pages check, which is mathematically
     * broken (XOR of an even count of identical bytes is 0) and reported a
     * good allocation as corrupt on the 7r device run. Verify every byte
     * instead - unambiguous and parity-proof. */
    const size_t block_size = 8u * 1024u * 1024u;
    void *block = PyMem_RawMalloc(block_size);
    if (block == NULL) {
        platform_log("python: FAIL PyMem_RawMalloc(8 MiB) returned NULL");
        return 0;
    }
    memset(block, 0xA5, block_size);
    size_t bad = 0;
    const unsigned char *bytes = (const unsigned char *)block;
    for (size_t j = 0; j < block_size; ++j) {
        bad += (bytes[j] != 0xA5);
    }
    PyMem_RawFree(block);
    if (bad != 0) {
        platform_log("python: FAIL %zu of %zu bytes did not retain 0xA5", bad, block_size);
        return 0;
    }
    platform_log("python: [6/7] PyMem_RawMalloc 8 MiB write-read-verified and freed");

    /* Step 7: memory picture and stats. */
    platform_get_memory_info(&mem);
    platform_log("python: [7/7] done, user ram %u -> %u bytes",
                 (unsigned)ram_before, (unsigned)mem.user_free);
    platform_log("python: RESULT: PASS");
    return 1;
}

/* ------------------------------------------------------------------ */
/* Phase 11 - upstream Ren'Py package and whitelisted unpickling       */
/* ------------------------------------------------------------------ */

/* Read a small text file (our own check script) into a NUL-terminated
 * buffer. Returns NULL on failure, after logging. */
static char *pyhost_read_text(const char *path)
{
    void *data = NULL;
    size_t size = 0;
    char *text;

    if (platform_read_file(path, &data, &size) != 0) {
        return NULL;
    }
    if (size > 256u * 1024u) {
        platform_log("python: FAIL %s is implausibly large (%u bytes)",
                     path, (unsigned)size);
        platform_free_file(data);
        return NULL;
    }

    text = (char *)malloc(size + 1);
    if (text == NULL) {
        platform_free_file(data);
        return NULL;
    }
    memcpy(text, data, size);
    text[size] = '\0';
    platform_free_file(data);
    return text;
}

/* Execute app0:/renpy_check.py in __main__ and return its globals dict
 * (borrowed), or NULL after logging why. The file is our own VPK data, read
 * as text and executed as data: it is never imported, never placed on
 * sys.path and never comes from a game package. */
static PyObject *pyhost_exec_check_script(void)
{
    PyObject *main_module;
    PyObject *globals;
    PyObject *result;
    char *script = pyhost_read_text("app0:/renpy_check.py");

    if (script == NULL) {
        platform_log("python: FAIL cannot read app0:/renpy_check.py");
        return NULL;
    }

    main_module = PyImport_AddModule("__main__");
    if (main_module == NULL) {
        pyhost_log_python_error("access __main__");
        free(script);
        return NULL;
    }
    globals = PyModule_GetDict(main_module); /* borrowed */
    result = PyRun_String(script, Py_file_input, globals, globals);
    free(script);
    if (result == NULL) {
        pyhost_log_python_error("exec app0:/renpy_check.py");
        return NULL;
    }
    Py_DECREF(result);
    return globals;
}

static int pyhost_dict_bool(PyObject *dict, const char *key, int *out)
{
    PyObject *item = PyDict_GetItemString(dict, key); /* borrowed */

    if (item == NULL) {
        return 0;
    }
    int truth = PyObject_IsTrue(item);
    if (truth < 0) {
        PyErr_Clear();
        return 0;
    }
    *out = truth;
    return 1;
}

static const char *pyhost_dict_str(PyObject *dict, const char *key)
{
    PyObject *item = PyDict_GetItemString(dict, key); /* borrowed */

    if (item == NULL || item == Py_None) {
        return "";
    }
    const char *text = PyUnicode_AsUTF8(item);
    if (text == NULL) {
        PyErr_Clear();
        return "";
    }
    return text;
}

int pyhost_renpy_selftest(const uint8_t *payload, size_t payload_size,
                          const uint8_t *hostile, size_t hostile_size)
{
    PyObject *module = NULL;
    PyObject *ast_module = NULL;
    PyObject *say = NULL;
    PyObject *menu = NULL;
    PyObject *globals;
    PyObject *result = NULL;
    PyObject *check_fn;
    PyObject *payload_obj = NULL;
    PyObject *hostile_obj = NULL;
    PyObject *check_result = NULL;
    int ok = 0;

    platform_log("renpy: package check start");
    double phase_start = platform_time_seconds();

    if (payload == NULL || payload_size == 0 || hostile == NULL || hostile_size == 0) {
        platform_log("renpy: FAIL empty payload");
        return 0;
    }

    /* [1/6] the real upstream package, imported from app0:/renpy.zip. */
    double package_start = platform_time_seconds();
    module = PyImport_ImportModule("renpy");
    if (module == NULL) {
        pyhost_log_python_error("import renpy");
        return 0;
    }
    PyObject *package_file_attr = PyObject_GetAttrString(module, "__file__");
    const char *package_file = NULL;
    if (package_file_attr != NULL && PyUnicode_Check(package_file_attr)) {
        package_file = PyUnicode_AsUTF8(package_file_attr);
    } else {
        PyErr_Clear();
    }
    const char *version_text = NULL;
    long script_version = -1;
    PyObject *version_attr = PyObject_GetAttrString(module, "version");
    PyObject *sv_attr = PyObject_GetAttrString(module, "script_version");

    if (version_attr != NULL && PyUnicode_Check(version_attr)) {
        version_text = PyUnicode_AsUTF8(version_attr);
    }
    if (sv_attr != NULL && PyLong_Check(sv_attr)) {
        script_version = PyLong_AsLong(sv_attr);
    }
    if (version_attr == NULL || sv_attr == NULL || version_text == NULL) {
        /* Missing attributes are reported below; clear any exception so it
         * cannot leak into the next Python call. */
        PyErr_Clear();
    }
    if (version_text == NULL) {
        version_text = "<no version attribute>";
    }
    platform_log("renpy: [1/6] imported renpy from renpy.zip in %.2f s: %s (script_version=%ld)",
                 platform_time_seconds() - package_start, version_text, script_version);
    platform_log("renpy: [1/6] renpy.__file__=%s",
                 package_file ? package_file : "<not a string>");
    Py_XDECREF(package_file_attr);
    package_file_attr = NULL;
    Py_XDECREF(version_attr);
    Py_XDECREF(sv_attr);
    Py_DECREF(module);
    module = NULL;

    if (script_version != 5003000) {
        platform_log("renpy: FAIL script_version %ld does not match the pinned 5003000",
                     script_version);
        return 0;
    }

    /* [2/6] renpy.object before renpy.ast: renpy/parameter.py subclasses
     * renpy.object.Object while its module body executes. Importing ast
     * first fails with "module 'renpy' has no attribute 'object'". */
    module = PyImport_ImportModule("renpy.object");
    if (module == NULL) {
        pyhost_log_python_error("import renpy.object");
        return 0;
    }
    Py_DECREF(module);
    module = NULL;
    platform_log("renpy: [2/6] imported renpy.object");

    /* [3/6] renpy.ast, and the classes the fixture references. */
    ast_module = PyImport_ImportModule("renpy.ast");
    if (ast_module == NULL) {
        pyhost_log_python_error("import renpy.ast");
        return 0;
    }
    say = PyObject_GetAttrString(ast_module, "Say");
    menu = PyObject_GetAttrString(ast_module, "Menu");
    if (say == NULL || menu == NULL || !PyType_Check(say) || !PyType_Check(menu)) {
        PyErr_Clear();
        platform_log("renpy: FAIL renpy.ast.Say/Menu are not classes");
        goto done;
    }
    platform_log("renpy: [3/6] imported renpy.ast, Say and Menu are classes");

    /* [4/6] load the whitelist check script. It is our own file shipped in
     * the VPK, read as data and executed in __main__ - never imported, and
     * never game data. */
    globals = pyhost_exec_check_script();
    if (globals == NULL) {
        goto done;
    }
    check_fn = PyDict_GetItemString(globals, "run"); /* borrowed */
    if (check_fn == NULL || !PyCallable_Check(check_fn)) {
        platform_log("renpy: FAIL renpy_check.py defines no run()");
        goto done;
    }
    platform_log("renpy: [4/6] loaded app0:/renpy_check.py");

    /* [5/6] unpickle the synthetic script payload with the whitelist. */
    payload_obj = PyBytes_FromStringAndSize((const char *)payload,
                                            (Py_ssize_t)payload_size);
    hostile_obj = PyBytes_FromStringAndSize((const char *)hostile,
                                            (Py_ssize_t)hostile_size);
    if (payload_obj == NULL || hostile_obj == NULL) {
        pyhost_log_python_error("PyBytes_FromStringAndSize");
        goto done;
    }
    check_result = PyObject_CallFunctionObjArgs(check_fn, payload_obj, hostile_obj, NULL);
    if (check_result == NULL) {
        pyhost_log_python_error("renpy_check.run");
        goto done;
    }

    int ast_ok = 0;
    int hostile_rejected = 0;
    if (!pyhost_dict_bool(check_result, "ast_ok", &ast_ok) ||
        !pyhost_dict_bool(check_result, "hostile_rejected", &hostile_rejected)) {
        platform_log("renpy: FAIL check result missing ast_ok/hostile_rejected");
        goto done;
    }

    PyObject *ast_version_obj = PyDict_GetItemString(check_result, "ast_version");
    long ast_version = -1;
    if (ast_version_obj != NULL && ast_version_obj != Py_None) {
        ast_version = PyLong_AsLong(ast_version_obj);
        if (ast_version == -1 && PyErr_Occurred()) {
            PyErr_Clear();
        }
    }
    const char *ast_types = pyhost_dict_str(check_result, "ast_types");
    const char *error = pyhost_dict_str(check_result, "error");

    platform_log("renpy: [5/6] payload unpickled: version=%ld types=%s",
                 ast_version, ast_types);
    if (error[0] != '\0') {
        platform_log("renpy: payload error: %s", error);
    }

    /* [6/6] the hostile payload must be refused. Accepting it would mean the
     * whitelist does not work, which is a failure, not a pass. */
    platform_log("renpy: [6/6] hostile payload (os.system): %s",
                 hostile_rejected ? "refused" : "ACCEPTED");

    if (!ast_ok) {
        platform_log("renpy: FAIL payload did not load as renpy.ast.Say/Menu");
        goto done;
    }
    if (!hostile_rejected) {
        platform_log("renpy: FAIL whitelist accepted os.system()");
        goto done;
    }

    platform_log("renpy: RESULT: PASS (%.2f s)", platform_time_seconds() - phase_start);
    ok = 1;

done:
    Py_XDECREF(package_file_attr);
    Py_XDECREF(payload_obj);
    Py_XDECREF(hostile_obj);
    Py_XDECREF(check_result);
    Py_XDECREF(result);
    Py_XDECREF(say);
    Py_XDECREF(menu);
    Py_XDECREF(ast_module);
    return ok;
}

/* ------------------------------------------------------------------ */
/* Phase 12 - whole .rpyc containers through upstream renpy.script      */
/* ------------------------------------------------------------------ */

static int pyhost_dict_long(PyObject *dict, const char *key, long *out)
{
    PyObject *item = PyDict_GetItemString(dict, key); /* borrowed */

    if (item == NULL || item == Py_None) {
        return 0;
    }
    long value = PyLong_AsLong(item);
    if (value == -1 && PyErr_Occurred()) {
        PyErr_Clear();
        return 0;
    }
    *out = value;
    return 1;
}

int pyhost_script_selftest(const uint8_t *ast_rpyc, size_t ast_size,
                           const uint8_t *hostile_rpyc, size_t hostile_size)
{
    PyObject *globals;
    PyObject *check_fn;
    PyObject *ast_obj = NULL;
    PyObject *hostile_obj = NULL;
    PyObject *check_result = NULL;
    int ok = 0;

    double phase_start = platform_time_seconds();

    if (ast_rpyc == NULL || ast_size == 0 ||
        hostile_rpyc == NULL || hostile_size == 0) {
        platform_log("script: FAIL empty input");
        return 0;
    }

    globals = pyhost_exec_check_script();
    if (globals == NULL) {
        return 0;
    }
    check_fn = PyDict_GetItemString(globals, "run_script"); /* borrowed */
    if (check_fn == NULL || !PyCallable_Check(check_fn)) {
        platform_log("script: FAIL renpy_check.py defines no run_script()");
        return 0;
    }

    ast_obj = PyBytes_FromStringAndSize((const char *)ast_rpyc,
                                        (Py_ssize_t)ast_size);
    hostile_obj = PyBytes_FromStringAndSize((const char *)hostile_rpyc,
                                            (Py_ssize_t)hostile_size);
    if (ast_obj == NULL || hostile_obj == NULL) {
        pyhost_log_python_error("PyBytes_FromStringAndSize");
        goto done;
    }

    check_result = PyObject_CallFunctionObjArgs(check_fn, ast_obj, hostile_obj, NULL);
    if (check_result == NULL) {
        pyhost_log_python_error("renpy_check.run_script");
        goto done;
    }
    if (!PyDict_Check(check_result)) {
        platform_log("script: FAIL run_script() did not return a dict");
        goto done;
    }

    long script_version = -1;
    long slot = -1;
    long data_version = -1;
    long statement_count = -1;
    int reported_ok = 0;
    int hostile_rejected = 0;

    pyhost_dict_long(check_result, "script_version", &script_version);
    pyhost_dict_long(check_result, "slot", &slot);
    pyhost_dict_long(check_result, "data_version", &data_version);
    pyhost_dict_long(check_result, "statement_count", &statement_count);
    pyhost_dict_bool(check_result, "ok", &reported_ok);
    pyhost_dict_bool(check_result, "hostile_rejected", &hostile_rejected);

    platform_log("script: renpy.script version=%ld format=%s slot=%ld",
                 script_version, pyhost_dict_str(check_result, "format"), slot);
    platform_log("script: payload version=%ld statements=%ld types=%s",
                 data_version, statement_count,
                 pyhost_dict_str(check_result, "statement_types"));

    const char *error = pyhost_dict_str(check_result, "error");
    if (error[0] != '\0') {
        platform_log("script: payload error: %s", error);
    }

    platform_log("script: hostile payload (os.system): %s",
                 hostile_rejected ? "refused" : "ACCEPTED");

    const char *hostile_error = pyhost_dict_str(check_result, "hostile_error");
    if (hostile_error[0] != '\0') {
        platform_log("script: hostile detail: %s", hostile_error);
    }

    if (!reported_ok || !hostile_rejected) {
        platform_log("script: FAIL run_script() reported a failure");
        goto done;
    }
    if (script_version != 5003000 || data_version != 5003000) {
        platform_log("script: FAIL script version %ld / payload version %ld != 5003000",
                     script_version, data_version);
        goto done;
    }
    if (slot < 1 || slot > 2) {
        platform_log("script: FAIL no script slot found");
        goto done;
    }
    if (statement_count != 2) {
        platform_log("script: FAIL expected 2 statements, got %ld", statement_count);
        goto done;
    }

    platform_log("script: RESULT: PASS (%.2f s)", platform_time_seconds() - phase_start);
    ok = 1;

done:
    Py_XDECREF(check_result);
    Py_XDECREF(hostile_obj);
    Py_XDECREF(ast_obj);
    return ok;
}

/* ------------------------------------------------------------------ */
/* Phase 13 - a real .rpyc compiled by the pinned upstream parser       */
/* ------------------------------------------------------------------ */

int pyhost_game_script_selftest(const uint8_t *payload, size_t payload_size,
                                int slot)
{
    PyObject *globals;
    PyObject *check_fn;
    PyObject *payload_obj = NULL;
    PyObject *check_result = NULL;
    int ok = 0;

    double phase_start = platform_time_seconds();

    if (payload == NULL || payload_size == 0) {
        platform_log("game: FAIL empty payload (slot %d)", slot);
        return 0;
    }

    globals = pyhost_exec_check_script();
    if (globals == NULL) {
        return 0;
    }
    check_fn = PyDict_GetItemString(globals, "run_game_script"); /* borrowed */
    if (check_fn == NULL || !PyCallable_Check(check_fn)) {
        platform_log("game: FAIL renpy_check.py defines no run_game_script()");
        return 0;
    }

    payload_obj = PyBytes_FromStringAndSize((const char *)payload,
                                            (Py_ssize_t)payload_size);
    if (payload_obj == NULL) {
        pyhost_log_python_error("PyBytes_FromStringAndSize");
        goto done;
    }

    check_result = PyObject_CallFunction(check_fn, "Oi", payload_obj, slot);
    if (check_result == NULL) {
        pyhost_log_python_error("renpy_check.run_game_script");
        goto done;
    }
    if (!PyDict_Check(check_result)) {
        platform_log("game: FAIL run_game_script() did not return a dict");
        goto done;
    }

    long version = -1;
    long statements = -1;
    long menu_items = -1;
    int reported_ok = 0;

    pyhost_dict_long(check_result, "version", &version);
    pyhost_dict_long(check_result, "statement_count", &statements);
    pyhost_dict_long(check_result, "menu_items", &menu_items);
    pyhost_dict_bool(check_result, "ok", &reported_ok);

    const char *labels = pyhost_dict_str(check_result, "labels");
    const char *top_types = pyhost_dict_str(check_result, "top_types");
    const char *start_types = pyhost_dict_str(check_result, "start_types");
    const char *say_text = pyhost_dict_str(check_result, "say_text");
    const char *captions = pyhost_dict_str(check_result, "menu_captions");
    const char *jump_target = pyhost_dict_str(check_result, "jump_target");
    const char *error = pyhost_dict_str(check_result, "error");

    platform_log("game: slot %d version=%ld statements=%ld labels=%s",
                 slot, version, statements, labels);
    platform_log("game: slot %d top=%s start=%s",
                 slot, top_types, start_types);
    platform_log("game: slot %d say=\"%s\" menu=%ld [%s] jump=%s",
                 slot, say_text, menu_items, captions, jump_target);

    if (error[0] != '\0') {
        platform_log("game: slot %d error: %s", slot, error);
    }

    if (!reported_ok) {
        platform_log("game: FAIL slot %d did not describe the fixture", slot);
        goto done;
    }
    if (version != 5003000 || statements != 3 || menu_items != 2) {
        platform_log("game: FAIL slot %d unexpected version/statements/menu", slot);
        goto done;
    }
    if (strcmp(labels, "start,next") != 0 || strcmp(jump_target, "next") != 0) {
        platform_log("game: FAIL slot %d unexpected labels or jump target", slot);
        goto done;
    }

    platform_log("game: slot %d RESULT: PASS (%.2f s)",
                 slot, platform_time_seconds() - phase_start);
    ok = 1;

done:
    Py_XDECREF(check_result);
    Py_XDECREF(payload_obj);
    return ok;
}

/* Call renpy_check.py function `fn_name` with no arguments; it returns a
 * dict with "ok" and "lines". Every line is logged as "<tag>: <line>". */
static int pyhost_run_lines_call(const char *fn_name, const char *tag, const char *arg);

static int pyhost_run_lines_check(const char *fn_name, const char *tag)
{
    return pyhost_run_lines_call(fn_name, tag, NULL);
}

/* Calls renpy_check.py fn_name() (or fn_name(arg) when arg is not NULL),
 * logs its "lines" under tag and returns its "ok". */
static int pyhost_run_lines_call(const char *fn_name, const char *tag, const char *arg)
{
    PyObject *globals;
    PyObject *check_fn;
    PyObject *check_result = NULL;
    PyObject *lines;
    int reported_ok = 0;
    int ok = 0;
    Py_ssize_t i, n;

    globals = pyhost_exec_check_script();
    if (globals == NULL) {
        return 0;
    }
    check_fn = PyDict_GetItemString(globals, fn_name); /* borrowed */
    if (check_fn == NULL || !PyCallable_Check(check_fn)) {
        platform_log("%s: FAIL renpy_check.py defines no %s()", tag, fn_name);
        return 0;
    }

    if (arg == NULL) {
        check_result = PyObject_CallNoArgs(check_fn);
    } else {
        PyObject *py_arg = PyUnicode_FromString(arg);
        check_result = py_arg ? PyObject_CallOneArg(check_fn, py_arg) : NULL;
        Py_XDECREF(py_arg);
    }
    if (check_result == NULL) {
        pyhost_log_python_error(fn_name);
        return 0;
    }
    if (!PyDict_Check(check_result)) {
        platform_log("%s: FAIL %s() did not return a dict", tag, fn_name);
        goto done;
    }

    lines = PyDict_GetItemString(check_result, "lines"); /* borrowed */
    if (lines != NULL && PyList_Check(lines)) {
        n = PyList_GET_SIZE(lines);
        for (i = 0; i < n; ++i) {
            const char *line = PyUnicode_AsUTF8(PyList_GET_ITEM(lines, i));
            if (line == NULL) {
                PyErr_Clear();
                continue;
            }
            platform_log("%s: %s", tag, line);
        }
    }

    pyhost_dict_bool(check_result, "ok", &reported_ok);
    ok = reported_ok;

done:
    Py_XDECREF(check_result);
    return ok;
}

int pyhost_engine_import_selftest(void)
{
    return pyhost_run_lines_check("run_engine_import", "engine");
}

int pyhost_gl_bridge_selftest(void)
{
    return pyhost_run_lines_check("run_gl_bridge", "gl");
}

int pyhost_boot_fixture_selftest(void)
{
    int ok;

    pyhost_hangwatch_arm(1);
    ok = pyhost_run_lines_check("run_boot_fixture", "boot");
    pyhost_hangwatch_arm(0);
    return ok;
}

int pyhost_boot_game(const char *game_base)
{
    int ok;

    if (game_base == NULL || game_base[0] == '\0') {
        platform_log("game: FAIL no game folder given");
        return 0;
    }
    platform_log("game: starting %s", game_base);
    pyhost_hangwatch_arm(1);
    ok = pyhost_run_lines_call("run_game", "game", game_base);
    pyhost_hangwatch_arm(0);
    platform_log("game: %s RESULT: %s", game_base, ok ? "exited normally" : "FAIL");
    return ok;
}
