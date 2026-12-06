/*
 * renpy7.bin: the Ren'Py 7 runtime of RenPy-Vita (D-068, docs/RENPY7_PLAN.md).
 *
 * A second executable in the same VPK, with CPython 2.7.18 and the Ren'Py
 * 7.8.7 engine instead of 3.12 and 8.5.3: the picker in eboot.bin switches
 * to it with sceAppMgrLoadExec, and it switches back when done
 * (platform/vita/handoff.c).
 *
 * The request (ux0:data/RenPy-Vita/handoff-to-renpy7.txt) is a list of words:
 *   selftest       the Python 2 self-test (app0:/renpy7_selftest.py, R7-1/2)
 *   fixture        boot the Ren'Py 7 test game (tests/fixtures/boot_game7)
 *   game <base>    play the game whose Ren'Py base folder is <base> (the rest
 *                  of the first line); a second line "folder <name>" names
 *                  its entry in the games folder, for the starting screen
 * Each step that ran adds a line to the result the picker reads:
 *   "<step> <PASS|FAIL> <seconds>", and "game ..." ends with the folder.
 * The fixture runs after a self-test only when the self-test passed. One
 * game per process (upstream's import_all() is not idempotent, D-038).
 *
 * Before Python: game clocks, VitaGL (the SDL GL bridge serves Ren'Py's
 * context from it; eboot.bin's picker has it up already), the image cache
 * size from VitaGL's free memory, SDL hints, as app.c's run_chosen_game.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <SDL2/SDL.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2/power.h>

#include "app/game_library.h"
#include "app/memory_budget.h"
#include "app/movie_prep.h"
#include "app/picker.h"
#include "app/picker_backend.h"
#include "app/picker_view.h"
#include "app/playtime.h"
#include "platform/platform.h"
#include "platform/vita/handoff.h"
#include "renderer/renderer.h"
#include "runtime/python2/pyhost2.h"

#define SELFTEST_SCRIPT "app0:/renpy7_selftest.py"

unsigned int _get_vita_heap_size(void); /* platform/vita/heap.c */

/* The main thread runs Ren'Py. Python 2, unlike 3.12, recurses on the C
 * stack for every Python call (PyEval_EvalFrameEx), up to the recursion
 * limit of 1000, and Ren'Py recurses deeply (script analysis, pickling
 * saves); the loader's default main stack is far smaller. Read by the SCE
 * loader (vita-elf-create's process parameters; SDK samples). */
const SceSize sceUserMainThreadStackSize = 4 * 1024 * 1024;
/* Read by the loader only: the compiler folds the value where main() logs
 * it, so the symbol is kept by -Wl,--undefined in CMakeLists.txt. */
#define SCREEN_W 960
#define SCREEN_H 544

/* renpy7.bin runs games, so it runs at the game clocks (CPU 444 MHz, GPU
 * 222 MHz; app.c run_chosen_game, D-044) and gives the picker its default
 * clocks back before returning, as app.c's relaunch_to_picker does. Device
 * run A ran the self-test at the picker's 333 MHz. */
static void game_clocks(void)
{
    int r = scePowerSetArmClockFrequency(444);

    scePowerSetBusClockFrequency(222);
    scePowerSetGpuClockFrequency(222);
    scePowerSetGpuXbarClockFrequency(166);
    platform_log("renpy7: clocks CPU %d MHz, GPU %d MHz (set returned 0x%08x)", scePowerGetArmClockFrequency(),
                 scePowerGetGpuClockFrequency(), (unsigned)r);
}

static void picker_clocks(void)
{
    scePowerSetArmClockFrequency(333);
    scePowerSetBusClockFrequency(222);
    scePowerSetGpuClockFrequency(111);
    scePowerSetGpuXbarClockFrequency(111);
}

/* The launcher's starting screen for the game (its icon and title), drawn
 * once: it stays on the display until Ren'Py's first frame (or its
 * presplash), which for a Ren'Py 7 game that compiles its scripts on its
 * first start can be minutes (TEST_REPORT 7cq). */
static void draw_starting_screen(const char *folder, const char *extra)
{
    const char *k_note = game_library_prepared_on_pc(MOVIE_CACHE_ROOT, folder) ? PICKER_RENPY7_PREPARED_NOTE
                                                           : PICKER_RENPY7_FIRST_START_NOTE;
    PickerPaths paths = {"app0:fonts/Montserrat-ExtraBold.ttf", "app0:fonts/Montserrat-Bold.ttf",
                         "app0:renpy/common/DejaVuSans-Bold.ttf", PICKER_GAMES_ROOT};
    UiBackend be = picker_backend();
    GameEntry *g = (GameEntry *)calloc(1, sizeof(GameEntry));
    PickerView *v = NULL;
    int i;

    if (g == NULL || folder == NULL || game_library_inspect(PICKER_GAMES_ROOT, folder, g) != 0 ||
        (v = picker_view_new(&be, &paths)) == NULL) {
        platform_log("renpy7: no starting screen for \"%s\"", folder ? folder : "(no folder)");
        free(g);
        return;
    }
    picker_view_set_games(v, g, 1, NULL);
    picker_view_set_starting_note(v, k_note);
    picker_view_set_starting_warning(v, extra);
    for (i = 0; i < 2; i++) {
        renderer_begin_frame(RENPYVITA_RGBA(0x4F, 0x70, 0x7F, 255));
        picker_view_draw_starting(v);
        renderer_end_frame();
    }
    picker_view_free(v);
    free(g);
    platform_log("renpy7: starting screen shown for %s%s", folder, extra != NULL ? " (with a note)" : "");
}

/* The game being started, for starting_note. */
static const char *g_folder = NULL;

/* The request as received, for relaunch (big-heap mode, 7cy). */
static char g_request_copy[1024];

static void relaunch_self(void)
{
    platform_log("renpy7: starting again with the same request (big-heap mode for this game, TEST_REPORT 7cy)");
    handoff_exec(HANDOFF_RENPY7, HANDOFF_TO_RENPY7, g_request_copy);
    platform_log("renpy7: could not start again; carrying on with the normal heap");
}

/* _renpyvita.starting_note(text) (script paging's warning, TEST_REPORT
 * 7cw): the launcher calls it while Ren'Py loads the scripts, before Ren'Py
 * opens its display, so the app's renderer can draw once more. */
static void starting_note(const char *text)
{
    if (g_folder == NULL || renderer_resume() != 0) {
        platform_log("renpy7: starting screen note not drawn: %s", text);
        return;
    }
    draw_starting_screen(g_folder, text);
    renderer_shutdown();
}

/* VitaGL up, the app's own renderer state released (the textures and
 * shaders Ren'Py does not use), and Ren'Py's settings that depend on it. */
static int prepare_engine(const char *folder)
{
    const char *shacccg = platform_check_shader_compiler();

    if (shacccg == NULL) {
        platform_log("renpy7: FAIL libshacccg.suprx not found in ur0:data or ux0:data");
        return -1;
    }
    /* Always started from the menu: VitaGL's logo was shown there (7cu). */
    renderer_set_boot_logo(0);
    if (renderer_init(SCREEN_W, SCREEN_H) != 0) {
        platform_log("renpy7: FAIL VitaGL did not start");
        return -1;
    }
    if (folder != NULL) {
        char cache[GAME_PATH_MAX];

        draw_starting_screen(folder, NULL);
        g_folder = folder;
        pyhost2_set_note_callback(starting_note);
        /* Converted movies of this game (app/movie_prep.c, D-059), as app.c
         * does for Ren'Py 8; vita_launcher.py maps Ren'Py's movie files to
         * them. Before Python starts: os.environ is read once. */
        snprintf(cache, sizeof(cache), "%s/%s", MOVIE_CACHE_ROOT, folder);
        setenv("RENPY_VITA_MOVIE_CACHE", cache, 1);
    }
    renderer_shutdown();
    {
        size_t vram = 0, glram = 0;
        char mb[16];

        renderer_vitagl_pool_free(&vram, &glram);
        snprintf(mb, sizeof(mb), "%d", image_cache_budget_mb(vram, glram));
        setenv("RENPY_VITA_IMAGE_CACHE_MB", mb, 0);
        platform_log("renpy7: image cache %s MB (VitaGL free: vram %.1f MiB, ram %.1f MiB)",
                     getenv("RENPY_VITA_IMAGE_CACHE_MB"), vram / 1048576.0, glram / 1048576.0);
    }
    /* As app.c (milestone 19, D-054): touches act as the mouse on the front
     * panel, and SDL's own screen keyboard stays off. */
    SDL_SetHint(SDL_HINT_VITA_TOUCH_MOUSE_DEVICE, "0");
    SDL_SetHint(SDL_HINT_ENABLE_SCREEN_KEYBOARD, "0");
    return 0;
}

static void add_line(char *out, size_t cap, const char *step, int ok, double secs, const char *extra)
{
    size_t used = strlen(out);

    snprintf(out + used, cap - used, "%s %s %.1f%s%s\n", step, ok ? "PASS" : "FAIL", secs, extra ? " " : "",
             extra ? extra : "");
}

int main(int argc, char **argv)
{
    char request[1024], result[1400] = "";
    const char *game = NULL, *folder = NULL;
    int i, n, python = -1, want_selftest, want_fixture, selftest_ok = 1;

    platform_init();
    platform_log("renpy7: Ren'Py 7 runtime with CPython 2.7.18 and Ren'Py 7.8.7 (D-068); argc %d; main stack %u KiB",
                 argc, (unsigned)(sceUserMainThreadStackSize / 1024));
    for (i = 0; i < argc && i < 4; i++) {
        platform_log("renpy7: argv[%d] = %s", i, argv[i] != NULL ? argv[i] : "(null)");
    }
    n = handoff_take(HANDOFF_TO_RENPY7, request, sizeof(request));
    platform_log("renpy7: request \"%s\"", n >= 0 ? request : "(none: started without the picker)");
    if (n < 0) {
        request[0] = '\0';
    }
    snprintf(g_request_copy, sizeof(g_request_copy), "%s\n", request);
    {
        extern int renpyvita_big_heap;

        if (renpyvita_big_heap) {
            setenv("RENPY_VITA_BIG_HEAP", "1", 1);
        }
        platform_log("renpy7: Python heap %u MiB%s", _get_vita_heap_size() >> 20,
                     renpyvita_big_heap ? " (big-heap mode: this game's scripts need it, TEST_REPORT 7cy)" : "");
    }
    pyhost2_set_relaunch_callback(relaunch_self);
    want_selftest = strstr(request, "selftest") != NULL;
    want_fixture = strstr(request, "fixture") != NULL;
    if (strncmp(request, "game ", 5) == 0 && request[5] != '\0') {
        char *nl = strchr(request, '\n');

        game = request + 5;
        want_selftest = want_fixture = 0;
        if (nl != NULL) {
            *nl = '\0';
            if (strncmp(nl + 1, "folder ", 7) == 0) {
                nl[8 + strcspn(nl + 8, "\r\n")] = '\0';
                folder = nl + 8;
            }
        }
    }

    /* VitaGL starts at the default clocks, then the game clocks, in
     * eboot.bin's order (app.c: renderer_init at start-up, clocks in
     * run_chosen_game). */
    if (want_fixture || game != NULL) {
        if (prepare_engine(folder) != 0) {
            add_line(result, sizeof(result), game ? "game" : "fixture", 0, 0.0, game);
            want_fixture = 0;
            game = NULL;
            want_selftest = 0;
        }
    }
    game_clocks();
    if (want_selftest || want_fixture || game != NULL) {
        /* The Python heap, for the launcher's script size check (R7-5). */
        char mb[16];

        snprintf(mb, sizeof(mb), "%u", _get_vita_heap_size() >> 20);
        setenv("RENPY_VITA_SCRIPT_LIMIT_MB", mb, 1);
        python = pyhost2_init();
    }
    if (want_selftest) {
        double t0 = platform_time_seconds();

        selftest_ok = python == 0 && pyhost2_run_file(SELFTEST_SCRIPT);
        add_line(result, sizeof(result), "selftest", selftest_ok, platform_time_seconds() - t0, NULL);
        platform_log("renpy7: self-test %s", selftest_ok ? "PASS" : "FAIL");
    }
    if (want_fixture && selftest_ok) {
        double t0 = platform_time_seconds();
        int ok = python == 0 && pyhost2_run_check("run_boot_fixture", "boot", NULL, NULL, 0);

        add_line(result, sizeof(result), "fixture", ok, platform_time_seconds() - t0, NULL);
        platform_log("renpy7: Ren'Py 7 test game %s", ok ? "PASS" : "FAIL");
    }
    if (game != NULL) {
        double t0 = platform_time_seconds();
        char reason[400] = "";
        int ok, timing = folder != NULL && playtime_session_start(PICKER_PLAYTIME_FILE, folder, 60) == 0;

        ok = python == 0 && pyhost2_run_check("run_game", "game", game, reason, sizeof(reason));
        if (timing) {
            playtime_session_stop();
        }
        add_line(result, sizeof(result), "game", ok, platform_time_seconds() - t0, game);
        if (!ok && reason[0] != '\0') {
            /* A sentence for the player (e.g. scripts too large, R7-5). */
            size_t used = strlen(result);

            reason[strcspn(reason, "\r\n")] = '\0';
            snprintf(result + used, sizeof(result) - used, "reason %s\n", reason);
        }
        platform_log("renpy7: %s RESULT: %s%s%s", game, ok ? "exited normally" : "FAIL", reason[0] ? ": " : "", reason);
    }
    if (result[0] == '\0') {
        snprintf(result, sizeof(result), "none FAIL 0.0\n");
    }

    platform_log("renpy7: back to the picker");
    picker_clocks();
    handoff_exec(HANDOFF_EBOOT, HANDOFF_TO_PICKER, result);
    platform_log("renpy7: could not return to the picker; exiting");
    platform_shutdown();
    sceKernelExitProcess(0);
    return 0;
}
