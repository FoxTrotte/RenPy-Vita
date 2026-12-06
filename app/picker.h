/*
 * The game picker loop on the device (milestone 18, D-039/D-040): scans
 * ux0:data/RenPy-Vita/games, shows picker_view through the renderer, and
 * returns what the user chose. The renderer must be initialised.
 */
#ifndef RENPYVITA_PICKER_H
#define RENPYVITA_PICKER_H

#include "app/game_library.h"
#include "app/picker_view.h"

#define PICKER_GAMES_ROOT "ux0:data/RenPy-Vita/games"
#define PICKER_DEVICE_ROOT "ux0:" /* games moved here when nested too deep (7cb) */
#define PICKER_PLAYTIME_FILE "ux0:data/RenPy-Vita/playtime.txt"
#define PICKER_AUTOSTART_FILE "ux0:data/RenPy-Vita/autostart.txt"

/* Returns PICKER_ACTION_PLAY (with *chosen filled) or
 * PICKER_ACTION_DIAGNOSTICS. Leaves the "Starting" screen on display when a
 * game was chosen; frees every texture it made. */
/* The note under a Ren'Py 7 game's starting screen (R7-3; D-073 when a PC
 * prepared its first start). */
#define PICKER_RENPY7_FIRST_START_NOTE                                                                         \
    "The first start of a Ren'Py 7 game compiles its scripts for this engine: it can take several minutes, "   \
    "once. Later starts are quick. (prepare-games on a PC does it in seconds.)"
#define PICKER_RENPY7_PREPARED_NOTE                                                                            \
    "This game's first start was prepared on a PC: its scripts are already compiled for this engine."

PickerAction picker_run(GameEntry *chosen);

/* Unattended Ren'Py 7 runs (Vita3K, D-068): when autostart.txt says
 * "renpy7-selftest" (the self-test and the Ren'Py 7 test game) or
 * "renpy7-request:<words>" (any renpy7.bin request, e.g. "game <folder>"),
 * removes it and hands over to renpy7.bin. Called before VitaGL starts:
 * under Vita3K's in-process relaunch, renpy7.bin crashes the emulator in
 * vglInit when this process had VitaGL running (TEST_REPORT 7co), and the
 * pinned VitaGL cannot be shut down. Returns only when nothing was asked
 * or the switch failed. */
void picker_autostart_renpy7(void);

#endif
