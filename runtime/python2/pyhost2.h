/*
 * CPython 2.7.18 embedded in renpy7.bin, the Ren'Py 7 runtime (D-068).
 * The Python 2 counterpart of runtime/python/pyhost.c, which embeds 3.12 in
 * eboot.bin; the two never share a process.
 */
#ifndef RENPYVITA_PYHOST2_H
#define RENPYVITA_PYHOST2_H

#include <stddef.h>

/* Starts Python 2 (UTF-8 file names; sys.path = app0:/renpy7.zip,
 * app0:/python27.zip; our site module) with the _renpyvita module and the
 * Ren'Py 7 native modules. Returns 0 on success. */
int pyhost2_init(void);

/* Runs the Python file at path in a fresh __main__-like namespace, as data
 * (it is not importable). The script reports through _renpyvita.log and
 * sets RESULT to True when it passed. Returns 1 for RESULT True, 0 for a
 * failure or an uncaught exception (logged with its traceback). */
int pyhost2_run_file(const char *path);

/* Calls fn_name() (or fn_name(arg), arg passed as unicode) from
 * app0:/renpy7_check.py, which returns {"ok": bool, "lines": [...]} and
 * maybe "reason" (a sentence for the player); logs every line as
 * "<tag>: <line>", copies the reason (UTF-8, "" if none) when reason is not
 * NULL, and returns ok. The hang watchdog is armed while it runs. */
int pyhost2_run_check(const char *fn_name, const char *tag, const char *arg, char *reason, size_t reason_cap);

/* What _renpyvita.starting_note(text) calls (UTF-8 text): renpy7.bin
 * redraws its starting screen with the note (script paging's warning,
 * TEST_REPORT 7cw). Without one the call does nothing. */
void pyhost2_set_note_callback(void (*cb)(const char *text));

/* What _renpyvita.relaunch() calls: renpy7.bin starts itself again with the
 * same request (big-heap mode, TEST_REPORT 7cy). Returns only on failure;
 * without a callback the call returns False. */
void pyhost2_set_relaunch_callback(void (*cb)(void));

#endif
