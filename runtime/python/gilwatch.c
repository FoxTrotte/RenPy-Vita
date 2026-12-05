/*
 * Who holds the GIL, read from a native thread (TEST_REPORT 7bk).
 *
 * In device run 18l every Python thread stopped for 10-24 s at a time while
 * native threads kept running: one thread held the GIL inside C. The hang
 * watchdog (pyhost.c) samples the interpreter's GIL state once a second
 * through this file and logs when the same thread has held it, with no
 * switch, for several seconds: that names the thread (the ident matches the
 * one in boot_stacks.txt) and, with the bridge's busy marker, the GL call.
 *
 * It reads three words of CPython's internal GIL state without taking any
 * lock: a torn read can only misreport one sample. Nothing is dereferenced
 * except the holder's PyThreadState, which stays valid while that thread is
 * alive. Compiled with Py_BUILD_CORE for the internal headers (this file
 * only).
 */
#define Py_BUILD_CORE 1
#include <Python.h>
#include "internal/pycore_interp.h"

#include "runtime/python/gilwatch.h"

int gilwatch_sample(GilSample *out)
{
    PyInterpreterState *interp = PyInterpreterState_Main();
    struct _gil_runtime_state *gil;
    PyThreadState *holder;

    if (interp == NULL || out == NULL) {
        return 0;
    }
    gil = interp->ceval.gil;
    if (gil == NULL) {
        return 0;
    }
    out->locked = _Py_atomic_load_relaxed(&gil->locked) > 0;
    out->switch_number = gil->switch_number;
    holder = (PyThreadState *)_Py_atomic_load_relaxed(&gil->last_holder);
    out->holder_ident = holder != NULL ? (unsigned long)holder->thread_id : 0;
    return 1;
}
