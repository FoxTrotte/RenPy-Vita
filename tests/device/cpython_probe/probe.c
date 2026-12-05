/*
 * CPython 3.12 embedding probe for the PlayStation Vita.
 *
 * This is a feasibility spike, not the game runtime. It answers one
 * question: can a VitaSDK program link libpython3.12.a, initialise the
 * interpreter, execute Python, import a statically built C extension,
 * allocate/free memory and call a VitaSDK function?
 *
 * Build: see build.sh in this directory. Requires an out-of-tree CPython
 * 3.12.8 cross-build (docs/CPYTHON_VITA_PROBE.md).
 *
 * Execution on hardware is NOT verified by this file alone. The probe
 * writes progress to the log file so a device run can be diagnosed.
 */

#include <stdio.h>
#include <stdarg.h>
#include <string.h>

#include <Python.h>

#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/clib.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>

#define LOG_PATH "ux0:data/RenPy-Vita/cpython-probe.log"

static SceUID log_fd = -1;

static void probe_log(const char *text)
{
    if (log_fd >= 0) {
        sceIoWrite(log_fd, text, strlen(text));
    }
    sceClibPrintf("%s", text);
}

static void probe_logf(const char *fmt, ...)
{
    char buffer[512];
    va_list args;

    va_start(args, fmt);
    sceClibVsnprintf(buffer, sizeof(buffer), fmt, args);
    va_end(args);

    probe_log(buffer);
}

/* Step 1: prove the program is a Vita binary and can call VitaSDK. */
static int probe_vitasdk(void)
{
    if (sceKernelGetProcessTimeWide() <= 0) {
        probe_log("[FAIL] sceKernelGetProcessTimeWide returned <= 0\n");
        return 0;
    }

    if (sceKernelGetSystemTimeWide() <= 0) {
        probe_log("[FAIL] sceKernelGetSystemTimeWide returned <= 0\n");
        return 0;
    }

    probe_logf("[ OK ] VitaSDK calls: process time %lld us\n",
               (long long)sceKernelGetProcessTimeWide());
    return 1;
}

/* Step 2: initialise CPython and report the version it reports.
 *
 * A bare interpreter needs the pure-Python standard library (at minimum the
 * ``encodings`` package). Ren'Py ships it as ``lib/python3.12/`` loose files,
 * so the runtime will point module_search_paths at an on-device directory or
 * zip. This probe looks in the two documented locations and reports exactly
 * what is missing instead of dying with an opaque fatal error.
 */
static int probe_path_exists(const char *path)
{
    SceUID fd = sceIoOpen(path, SCE_O_RDONLY, 0);

    if (fd < 0) {
        return 0;
    }
    sceIoClose(fd);
    return 1;
}

static int probe_add_search_path(PyConfig *config, const wchar_t *path)
{
    PyStatus status = PyWideStringList_Append(&config->module_search_paths, path);

    if (PyStatus_Exception(status)) {
        probe_logf("[FAIL] PyWideStringList_Append: %s\n",
                   status.err_msg ? status.err_msg : "unknown");
        return 0;
    }
    return 1;
}

/* Locations checked for the pure-Python standard library, in priority order.
 *
 * app0:/ is the installed VPK's own directory, so a packaged probe needs no
 * manual file copy. ux0:data/RenPy-Vita/ is the documented shared location
 * for a standalone install or for a future game runtime. */
struct probe_stdlib_candidate {
    const char *narrow;
    const wchar_t *wide;
};

static const struct probe_stdlib_candidate probe_stdlib_candidates[] = {
    { "app0:/python312.zip",               L"app0:/python312.zip" },
    { "ux0:data/RenPy-Vita/python312.zip", L"ux0:data/RenPy-Vita/python312.zip" },
    { "app0:/python3.12",                  L"app0:/python3.12" },
    { "ux0:data/RenPy-Vita/python3.12",    L"ux0:data/RenPy-Vita/python3.12" },
};

static int probe_initialize(void)
{
    PyConfig config;
    PyStatus status;
    int have_stdlib = 0;
    size_t i;

    PyConfig_InitPythonConfig(&config);

    /* No argv parsing, no signal handlers, no environment probing: a
     * game runtime supplies its own configuration. */
    config.parse_argv = 0;
    config.install_signal_handlers = 0;
    config.use_environment = 0;
    config.write_bytecode = 0;
    config.module_search_paths_set = 1;

    for (i = 0;
         i < sizeof(probe_stdlib_candidates) / sizeof(probe_stdlib_candidates[0]);
         i++) {
        const struct probe_stdlib_candidate *candidate = &probe_stdlib_candidates[i];

        if (!probe_path_exists(candidate->narrow)) {
            continue;
        }
        probe_logf("[ OK ] found stdlib %s\n", candidate->narrow);
        have_stdlib |= probe_add_search_path(&config, candidate->wide);
    }

    if (!have_stdlib) {
        probe_log("[WARN] no stdlib found; init will fail unless the image is\n"
                  "       frozen. Bundle python312.zip next to eboot.bin, or\n"
                  "       copy it to ux0:data/RenPy-Vita/python312.zip.\n");
    }

    status = PyConfig_SetString(&config, &config.program_name,
                                L"renpy-vita-probe");
    if (PyStatus_Exception(status)) {
        probe_logf("[FAIL] PyConfig_SetString: %s\n",
                   status.err_msg ? status.err_msg : "unknown");
        PyConfig_Clear(&config);
        return 0;
    }

    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        probe_logf("[FAIL] Py_InitializeFromConfig: %s\n",
                   status.err_msg ? status.err_msg : "unknown");
        if (!have_stdlib) {
            probe_log("       cause: stdlib missing (see WARN above)\n");
        }
        return 0;
    }

    probe_logf("[ OK ] Py_InitializeFromConfig, Python %s\n",
               Py_GetVersion());
    return 1;
}

/* Step 3: execute Python source and read a value back out. */
static int probe_execute(void)
{
    PyObject *main_module = NULL;
    PyObject *globals = NULL;
    PyObject *result = NULL;

    if (PyRun_SimpleString(
            "import sys\n"
            "sys.stdout = sys.stderr\n"
            "value = sum(i * i for i in range(1000))\n"
            "text = 'renpy-' + str(value)\n") != 0) {
        probe_log("[FAIL] PyRun_SimpleString returned non-zero\n");
        PyErr_Print();
        return 0;
    }

    /* PyEval_GetGlobals() can return NULL when no Python frame is active, so
     * use the __main__ module dict explicitly. */
    main_module = PyImport_AddModule("__main__");
    if (main_module == NULL) {
        probe_log("[FAIL] cannot access __main__\n");
        PyErr_Print();
        return 0;
    }

    globals = PyModule_GetDict(main_module); /* borrowed */
    if (globals == NULL) {
        probe_log("[FAIL] __main__ has no dict\n");
        PyErr_Print();
        return 0;
    }

    result = PyRun_String("text", Py_eval_input, globals, globals);
    if (result == NULL) {
        probe_log("[FAIL] PyRun_String returned NULL\n");
        PyErr_Print();
        return 0;
    }

    if (PyUnicode_Check(result)) {
        Py_ssize_t length = 0;
        const char *utf8 = PyUnicode_AsUTF8AndSize(result, &length);
        probe_logf("[ OK ] executed Python, text=%s (%ld bytes utf-8)\n",
                   utf8 ? utf8 : "<null>", (long)length);
    } else {
        probe_log("[FAIL] expression did not produce a str\n");
        Py_DECREF(result);
        return 0;
    }

    Py_DECREF(result);
    return 1;
}

/* Step 4: import a statically linked C extension module. */
static int probe_import(const char *name)
{
    PyObject *module = PyImport_ImportModule(name);

    if (module == NULL) {
        probe_logf("[FAIL] import %s failed\n", name);
        PyErr_Print();
        return 0;
    }

    probe_logf("[ OK ] imported extension module %s\n", name);
    Py_DECREF(module);
    return 1;
}

/* Step 5: exercise the allocator. */
static int probe_memory(void)
{
    const size_t size = 8u * 1024u * 1024u;
    void *block = PyMem_RawMalloc(size);

    if (block == NULL) {
        probe_log("[FAIL] PyMem_RawMalloc(8 MiB) returned NULL\n");
        return 0;
    }

    memset(block, 0xA5, size);
    PyMem_RawFree(block);
    probe_logf("[ OK ] PyMem_RawMalloc/Free %u bytes\n", (unsigned)size);
    return 1;
}

int main(void)
{
    int ok = 1;

    sceIoMkdir("ux0:data", 0777);
    sceIoMkdir("ux0:data/RenPy-Vita", 0777);

    log_fd = sceIoOpen(LOG_PATH,
                       SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0777);
    probe_log("=== RenPy-Vita CPython 3.12 probe ===\n");

    ok &= probe_vitasdk();

    if (!probe_initialize()) {
        probe_log("=== RESULT: FAIL (initialise) ===\n");
        if (log_fd >= 0) sceIoClose(log_fd);
        sceKernelExitProcess(1);
        return 1;
    }

    ok &= probe_execute();
    ok &= probe_import("zlib");
    ok &= probe_import("_struct");
    ok &= probe_memory();

    if (Py_FinalizeEx() < 0) {
        probe_log("[WARN] Py_FinalizeEx reported an error\n");
    }

    probe_logf("=== RESULT: %s ===\n", ok ? "PASS" : "FAIL");
    if (log_fd >= 0) {
        sceIoClose(log_fd);
    }

    sceKernelExitProcess(ok ? 0 : 1);
    return ok ? 0 : 1;
}
