/*
 * Hand-off between the app's two executables (D-068, docs/RENPY7_PLAN.md):
 * eboot.bin (the picker, Python 3.12, Ren'Py 8.5.3) and renpy7.bin (Python
 * 2.7.18, Ren'Py 7.8.7). Python 2 and 3 cannot be linked into one binary,
 * so the picker switches to renpy7.bin with sceAppMgrLoadExec and renpy7.bin
 * switches back the same way.
 *
 * The request and the result travel in small files in ux0:data/RenPy-Vita/,
 * not in argv, so nothing depends on how LoadExec passes arguments (argv is
 * logged for evidence). A pending hand-off file at start-up also tells
 * platform_init() to append to log.txt instead of starting a new one: one
 * session, one log, across both executables.
 */
#ifndef RENPYVITA_HANDOFF_H
#define RENPYVITA_HANDOFF_H

#include <stddef.h>

#define HANDOFF_EBOOT "app0:/eboot.bin"
#define HANDOFF_RENPY7 "app0:/renpy7.bin"
#define HANDOFF_TO_RENPY7 "ux0:data/RenPy-Vita/handoff-to-renpy7.txt"
#define HANDOFF_TO_PICKER "ux0:data/RenPy-Vita/handoff-to-picker.txt"
/* Written by eboot.bin just before it restarts itself after a Ren'Py 8
 * game (app.c relaunch_to_picker); only says "this start is a return". */
#define HANDOFF_RELAUNCH "ux0:data/RenPy-Vita/relaunch.txt"
/* Written by eboot.bin's picker before it restarts itself to play a Ren'Py 8
 * game with the bigger heap ("game <base>\nfolder <folder>\n", TEST_REPORT
 * 7dl); platform/vita/heap.c reads it before main, the picker takes it. */
#define HANDOFF_EBOOT_GAME "ux0:data/RenPy-Vita/handoff-eboot-game.txt"

/* Non-zero when either hand-off file exists (checked before the log opens). */
int handoff_pending(void);

/* Non-zero when this start of eboot.bin is a return to the menu from inside
 * the app (renpy7.bin's result is waiting, or the relaunch marker, which this
 * deletes), not the owner opening the app: VitaGL's logo is then not shown
 * (TEST_REPORT 7cu). Call once, before renderer_init. */
int handoff_is_return(void);

/* Writes the relaunch marker (see HANDOFF_RELAUNCH). */
void handoff_mark_relaunch(void);

/* Reads the file into buf (NUL-terminated, trailing newlines removed) and
 * deletes it. Returns the length, or -1 when there is no such file. */
int handoff_take(const char *path, char *buf, size_t size);

/* Writes text to path, logs, flushes the log and replaces this process with
 * self_path. Returns only on failure (negative SCE error), with path
 * deleted again. */
int handoff_exec(const char *self_path, const char *path, const char *text);

#endif
