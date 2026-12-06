/*
 * The game picker loop on the device; see picker.h.
 */
#include "app/picker.h"

#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "app/deep_prep.h"
#include "app/movie_prep.h"
#include "app/picker_backend.h"
#include "app/playtime.h"
#include "platform/platform.h"
#include "platform/vita/handoff.h"
#include "renderer/renderer.h"

#include <psp2/kernel/processmgr.h>
#include <psp2/power.h>

/* ---- library ---------------------------------------------------------------- */

/* Options > Images (D-064): a game whose images load at full size has this
 * file in its cache folder; vita_launcher.py reads it. */
#define FULL_SIZE_FILE "images-full-size.txt"

static int full_size_path(const GameEntry *g, char *out, size_t cap)
{
    return snprintf(out, cap, "%s/%s/%s", MOVIE_CACHE_ROOT, g->folder, FULL_SIZE_FILE) < (int)cap ? 0 : -1;
}

static int scan(GameEntry *games, uint64_t *playtime)
{
    double t0 = platform_time_seconds();
    int n, i, playable = 0;

    n = game_library_scan(PICKER_GAMES_ROOT, games, GAME_LIBRARY_MAX_GAMES);
    if (n < 0) {
        platform_log("picker: cannot open %s", PICKER_GAMES_ROOT);
        n = 0;
    }
    /* Games moved to ux0:<folder> because they are nested too deep (7cb). */
    i = game_library_scan_root(PICKER_DEVICE_ROOT, games, &n, GAME_LIBRARY_MAX_GAMES);
    if (i > 0) {
        platform_log("picker: %d game%s directly in %s", i, i == 1 ? "" : "s", PICKER_DEVICE_ROOT);
    }
    for (i = 0; i < n; i++) {
        GameEntry *g = &games[i];
        char choice[GAME_PATH_MAX];
        struct stat st;

        g->full_size_images = full_size_path(g, choice, sizeof(choice)) == 0 && stat(choice, &st) == 0;
        playtime[i] = playtime_get(PICKER_PLAYTIME_FILE, g->folder);
        playable += g->status == GAME_PLAYABLE;
        platform_log("picker: [%d] %s | title=\"%s\" (%s) | %s | Ren'Py %s py%d (%s) | rpyc=%d rpy=%d rpa=%d img=%d "
                     "audio=%d video=%d bytes=%llu%s%s depth=%d | exe=%s icon=%s | played %llus%s%s",
                     i, g->folder, g->title,
                     g->title_source == GAME_TITLE_CONFIG ? "config.name"
                     : g->title_source == GAME_TITLE_LAUNCHER ? "launcher" : "folder",
                     game_status_name(g->status), g->engine_version[0] ? g->engine_version : "?",
                     g->python_major, g->detected_by, g->rpyc_files, g->rpy_files, g->rpa_files, g->image_files, g->audio_files,
                     g->video_files, (unsigned long long)g->game_bytes, g->nested ? " nested" : "",
                     g->truncated ? " truncated" : "", g->deepest, g->exe[0] ? "yes" : "no", g->icon[0] ? "yes" : "no",
                     (unsigned long long)playtime[i], g->reason[0] ? " | " : "", g->reason);
        if (g->full_size_images) {
            platform_log("picker: [%d] images at full size (Options; D-064)", i);
        }
    }
    platform_log("picker: %d entries (%d playable) in %.2f s", n, playable, platform_time_seconds() - t0);
    return n;
}

static uint32_t picker_buttons(uint32_t b)
{
    static const struct {
        uint32_t platform, picker;
    } map[] = {
        {PLATFORM_BUTTON_UP, PICKER_UP},         {PLATFORM_BUTTON_DOWN, PICKER_DOWN},
        {PLATFORM_BUTTON_LEFT, PICKER_LEFT},     {PLATFORM_BUTTON_RIGHT, PICKER_RIGHT},
        {PLATFORM_BUTTON_CROSS, PICKER_CROSS},   {PLATFORM_BUTTON_CIRCLE, PICKER_CIRCLE},
        {PLATFORM_BUTTON_TRIANGLE, PICKER_TRIANGLE}, {PLATFORM_BUTTON_SQUARE, PICKER_SQUARE},
        {PLATFORM_BUTTON_L, PICKER_L},           {PLATFORM_BUTTON_R, PICKER_R},
        {PLATFORM_BUTTON_START, PICKER_START},   {PLATFORM_BUTTON_SELECT, PICKER_SELECT},
    };
    uint32_t out = 0;
    size_t i;

    for (i = 0; i < sizeof(map) / sizeof(map[0]); i++) {
        if (b & map[i].platform) {
            out |= map[i].picker;
        }
    }
    return out;
}

#define PICKER_BG RENPYVITA_RGBA(0x4F, 0x70, 0x7F, 255)
#define PICKER_AUTOCONVERT_FILE "ux0:data/RenPy-Vita/autoconvert.txt"

static void draw_frame(PickerView *view, const PickerStatus *status)
{
    renderer_begin_frame(PICKER_BG);
    picker_view_draw(view, status);
    renderer_end_frame();
}

static void format_duration(double s, char *out, size_t cap)
{
    int t = (int)(s + 0.5);

    if (t >= 3600) {
        snprintf(out, cap, "%d h %d min", t / 3600, (t / 60) % 60);
    } else if (t >= 60) {
        snprintf(out, cap, "%d min %d s", t / 60, t % 60);
    } else {
        snprintf(out, cap, "%d s", t);
    }
}

/* "vp9, mpeg4" -> "VP9, MPEG-4": FFmpeg's codec names as players know them. */
static void pretty_codecs(const char *in, char *out, size_t cap)
{
    static const struct {
        const char *ffmpeg, *shown;
    } names[] = {{"vp9", "VP9"}, {"vp8", "VP8"}, {"mpeg4", "MPEG-4"}, {"theora", "Theora"}, {"h264", "H.264"},
                 {"hevc", "HEVC"}, {"av1", "AV1"}, {"mpeg2video", "MPEG-2"}, {"mpeg1video", "MPEG-1"}};
    char word[32];
    size_t used = 0, i;

    out[0] = '\0';
    while (*in) {
        size_t len = strcspn(in, ", ");
        const char *shown = word;

        snprintf(word, sizeof(word), "%.*s", (int)(len < sizeof(word) ? len : sizeof(word) - 1), in);
        for (i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
            if (strcmp(word, names[i].ffmpeg) == 0) {
                shown = names[i].shown;
            }
        }
        if (len > 0) {
            used += (size_t)snprintf(out + used, used < cap ? cap - used : 0, "%s%s", used ? ", " : "", shown);
        }
        in += len;
        while (*in == ',' || *in == ' ') {
            in++;
        }
    }
}

/* The question's text (owner's wording, 7ca). */
static void movies_question(const MoviePlan *plan, char *body, size_t cap)
{
    char total[32], codecs[96];

    format_duration(plan->todo_seconds, total, sizeof(total));
    pretty_codecs(plan->todo_codecs, codecs, sizeof(codecs));
    snprintf(body, cap,
             "This game has %d movie%s (%s, %s), which the Vita cannot play smoothly. Converting them would make the "
             "game much smoother.\n"
             "You can also use your PC to convert these videos much quicker, with prepare-games.bat or prepare-games.sh.",
             plan->todo, plan->todo == 1 ? "" : "s", codecs, total);
}

/* Waits for a dialog choice (Circle = the last option). */
static int dialog_choice(PickerView *view, const PickerStatus *status)
{
    uint32_t prev = ~0u; /* ignore buttons still held from the list */

    for (;;) {
        PlatformInput in;
        uint32_t held;

        platform_poll_input(&in);
        held = picker_buttons(in.buttons);
        if (picker_view_input(view, held & ~prev, held, platform_time_seconds()) == PICKER_ACTION_DIALOG) {
            return picker_view_dialog_choice(view);
        }
        prev = held;
        draw_frame(view, status);
    }
}

/* Converts on the Vita with a progress card; returns 1 when it ran to the
 * end, 0 when the player stopped it. */
static int convert_with_progress(PickerView *view, MoviePlan *plan, const PickerStatus *status)
{
    static MovieProgress prog;
    uint32_t prev = ~0u;
    double last_tick = 0;
    int stopped = 0;

    scePowerSetArmClockFrequency(444);
    if (movie_prep_start(plan, &prog) != 0) {
        return 1; /* nothing converted; the game still starts */
    }
    while (!prog.finished) {
        PlatformInput in;
        uint32_t held;
        double now = platform_time_seconds(), done = prog.done_seconds + prog.file_done;
        double elapsed = now - prog.started;
        char line1[200], line2[200], a[32], b[32], c[32];

        platform_poll_input(&in);
        held = picker_buttons(in.buttons);
        if (picker_view_input(view, held & ~prev, held, now) == PICKER_ACTION_CANCEL && !stopped) {
            stopped = 1;
            prog.cancel = 1;
            platform_log("movies: Stop pressed");
        }
        prev = held;
        if (now - last_tick >= 1.0) {
            sceKernelPowerTick(SCE_KERNEL_POWER_TICK_DEFAULT); /* no dimming or sleep while it works */
            last_tick = now;
        }
        snprintf(line1, sizeof(line1), "Movie %d of %d: %s", prog.index + 1, prog.total, prog.current);
        format_duration(done, a, sizeof(a));
        format_duration(prog.total_seconds, b, sizeof(b));
        if (stopped) {
            snprintf(line2, sizeof(line2), "Stopping\xE2\x80\xA6 (the movies already converted are kept)");
        } else if (done > 1.0 && elapsed > 10.0) {
            format_duration((prog.total_seconds - done) * elapsed / done, c, sizeof(c));
            snprintf(line2, sizeof(line2), "%s of %s done \xC2\xB7 about %s left", a, b, c);
        } else {
            snprintf(line2, sizeof(line2), "%s of %s done \xC2\xB7 estimating the time left\xE2\x80\xA6", a, b);
        }
        picker_view_show_progress(view, stopped ? "Stopping" : "Converting movies", line1, line2,
                                  prog.total_seconds > 0 ? done / prog.total_seconds : 0.0);
        draw_frame(view, status);
    }
    movie_prep_join();
    platform_log("movies: %d converted, %d failed, %s after %.0f s", prog.converted, prog.failed,
                 stopped ? "stopped" : "finished", platform_time_seconds() - prog.started);
    if (!stopped && prog.failed > 0) {
        static const char *const ok[] = {"Start the game"};
        char body[400];

        snprintf(body, sizeof(body), "%d movie%s could not be converted and will play as %s (slowly). Last error: %s",
                 prog.failed, prog.failed == 1 ? "" : "s", prog.failed == 1 ? "it is" : "they are", prog.last_error);
        picker_view_open_dialog(view, "Some movies were not converted", body, ok, 1);
        dialog_choice(view, status);
    }
    if (stopped) {
        scePowerSetArmClockFrequency(333);
    }
    return !stopped;
}

static void info_dialog(PickerView *view, const PickerStatus *status, const char *title, const char *body)
{
    static const char *const ok[] = {"OK"};

    picker_view_open_dialog(view, title, body, ok, 1);
    dialog_choice(view, status);
    picker_view_close_modal(view);
}

/* Options > Images (D-064): half size (the default for games at twice the
 * screen's resolution or more, D-063) or full size, per game, after a
 * warning about memory and loading time. */
static void images_from_options(PickerView *view, GameEntry *g, const PickerStatus *status)
{
    static const char *const opts[] = {PICKER_FULL_SIZE_YES, PICKER_FULL_SIZE_NO};
    char path[GAME_PATH_MAX], dir[GAME_PATH_MAX];
    FILE *f;

    if (full_size_path(g, path, sizeof(path)) != 0 ||
        snprintf(dir, sizeof(dir), "%s/%s", MOVIE_CACHE_ROOT, g->folder) >= (int)sizeof(dir)) {
        return;
    }
    if (g->full_size_images) {
        if (remove(path) != 0) {
            platform_log("images: %s: cannot remove %s", g->folder, path);
            info_dialog(view, status, "Images", "The setting could not be changed on the memory card.");
            return;
        }
        g->full_size_images = 0;
        platform_log("images: %s: half size again (Options; D-064)", g->folder);
        info_dialog(view, status, "Images at half size", "This game's images load at half size again.");
        return;
    }
    picker_view_open_dialog(view, PICKER_FULL_SIZE_TITLE, PICKER_FULL_SIZE_BODY, opts, 2);
    if (dialog_choice(view, status) != 0) {
        picker_view_close_modal(view);
        return;
    }
    picker_view_close_modal(view);
    mkdir("ux0:data/RenPy-Vita", 0777);
    mkdir(MOVIE_CACHE_ROOT, 0777);
    mkdir(dir, 0777);
    f = fopen(path, "w");
    if (f == NULL || fputs("Images at full size, chosen in Options (D-064). Delete to go back to half size.\n", f) < 0) {
        if (f != NULL) {
            fclose(f);
        }
        platform_log("images: %s: cannot write %s", g->folder, path);
        info_dialog(view, status, "Images", "The setting could not be saved on the memory card.");
        return;
    }
    fclose(f);
    g->full_size_images = 1;
    platform_log("images: %s: full size (Options; D-064)", g->folder);
}

/* Game files nested deeper than the Vita opens (D-061, TEST_REPORT 7cc):
 * copied into the game's cache once (app/deep_prep.c); Ren'Py gets them from
 * there (vita_launcher.py). Returns 1 to start the game, 0 to go back. */
static int deep_before_play(PickerView *view, const GameEntry *g, const PickerStatus *status)
{
    static const char *const opts[] = {"Play anyway", "Back"};
    char game_dir[GAME_PATH_MAX], cache[GAME_PATH_MAX], err[200], body[480];
    DeepScan scan;
    double t0;
    int r, i, choice;

    if (g->deepest <= GAME_PATH_DEPTH_MAX || snprintf(game_dir, sizeof(game_dir), "%s/game", g->base) >= (int)sizeof(game_dir) ||
        snprintf(cache, sizeof(cache), "%s/%s", MOVIE_CACHE_ROOT, g->folder) >= (int)sizeof(cache)) {
        return 1;
    }
    deep_recover(cache);
    deep_scan(game_dir, GAME_PATH_DEPTH_MAX, &scan);
    platform_log("deep files: %s: %d entries deeper than the Vita opens", g->folder, scan.files);
    if (scan.files == 0) {
        return 1;
    }
    deep_probe(scan.sample);
    if (deep_store_valid(cache, &scan)) {
        platform_log("deep files: the cached copies are up to date");
        return 1;
    }
    picker_view_show_progress(view, "Preparing the game", g->title,
                              "Copying files the Vita cannot open where they are. Done once.", 0.0);
    for (i = 0; i < 2; i++) {
        draw_frame(view, status);
    }
    mkdir(MOVIE_CACHE_ROOT, 0777);
    mkdir(cache, 0777);
    t0 = platform_time_seconds();
    r = deep_build(g->base, cache, GAME_PATH_DEPTH_MAX, &scan, err, sizeof(err));
    picker_view_close_modal(view);
    platform_log("deep files: %s: %s in %.1f s%s%s", g->folder, r >= 0 ? "copied" : "FAILED",
                 platform_time_seconds() - t0, r >= 0 ? "" : ": ", r >= 0 ? "" : err);
    if (r >= 0) {
        platform_log("deep files: %d files copied", r);
        return 1;
    }
    snprintf(body, sizeof(body),
             "Some of this game's files are in folders nested deeper than the Vita can open, and copying them "
             "failed (%.120s). The game will probably stop with errors.", err);
    picker_view_open_dialog(view, "Cannot prepare the game", body, opts, 2);
    choice = dialog_choice(view, status);
    picker_view_close_modal(view);
    return choice == 0;
}

/* Undoes preparations a power cut or crash interrupted (their journals). */
static void deep_recover_all(void)
{
    DIR *d = opendir(MOVIE_CACHE_ROOT);
    struct dirent *de;

    while (d != NULL && (de = readdir(d)) != NULL) {
        char cache[GAME_PATH_MAX];

        if (de->d_name[0] != '.' &&
            snprintf(cache, sizeof(cache), "%s/%s", MOVIE_CACHE_ROOT, de->d_name) < (int)sizeof(cache)) {
            deep_recover(cache);
        }
    }
    if (d != NULL) {
        closedir(d);
    }
}

/* Options > Convert movies (D-059): the same question and progress as
 * before a first start, also when "play without converting" was chosen
 * then; back to the list afterwards. */
static void movies_from_options(PickerView *view, const GameEntry *g, const PickerStatus *status)
{
    static const char *const opts[] = {"Convert on the Vita", "Back"};
    static MoviePlan plan;
    char body[720];

    platform_log("movies: Options > Convert movies for %s", g->folder);
    if (g->status != GAME_PLAYABLE) {
        info_dialog(view, status, "Convert movies", "This game cannot be started, so its movies are not converted.");
        return;
    }
    if (g->video_files == 0) {
        info_dialog(view, status, "Convert movies",
                    "This game has no movie files in its game folder. (Movies inside .rpa archives are not "
                    "converted yet.)");
        return;
    }
    picker_view_show_progress(view, "Checking movies", g->title, "Done once per movie; then remembered.", 0.0);
    draw_frame(view, status);
    if (movie_prep_plan(g, &plan) != 0) {
        picker_view_close_modal(view);
        movie_prep_free(&plan);
        info_dialog(view, status, "Convert movies", "The game's movies could not be listed.");
        return;
    }
    if (plan.todo == 0) {
        snprintf(body, sizeof(body), "All %d movie%s of this game already play smoothly: %d converted, %d play as "
                 "they are%s.", plan.count, plan.count == 1 ? "" : "s", plan.conv, plan.hw,
                 plan.fail ? " (some could not be read)" : "");
        movie_prep_free(&plan);
        picker_view_close_modal(view);
        info_dialog(view, status, "Convert movies", body);
        return;
    }
    movies_question(&plan, body, sizeof(body));
    picker_view_open_dialog(view, "Convert movies?", body, opts, 2);
    if (dialog_choice(view, status) == 0) {
        convert_with_progress(view, &plan, status);
        scePowerSetArmClockFrequency(333); /* back to the list, not into the game */
    }
    picker_view_close_modal(view);
    movie_prep_free(&plan);
}

/* Before a game starts (D-059): its movies that the Vita cannot play
 * smoothly can be converted. Returns 1 to start the game, 0 to go back to
 * the list. */
static int movies_before_play(PickerView *view, const GameEntry *g, const PickerStatus *status)
{
    static const char *const opts[] = {"Convert on the Vita", "Play without converting", "Back"};
    static MoviePlan plan;
    char body[720];
    FILE *f;
    int choice, go = 1;

    if (g->video_files == 0) {
        return 1;
    }
    picker_view_show_progress(view, "Checking movies", g->title, "Done once per movie; then remembered.", 0.0);
    draw_frame(view, status);
    if (movie_prep_plan(g, &plan) != 0) {
        picker_view_close_modal(view);
        movie_prep_free(&plan);
        return 1;
    }
    picker_view_close_modal(view);
    if (plan.todo == 0 || plan.declined) {
        movie_prep_free(&plan);
        return 1;
    }
    movies_question(&plan, body, sizeof(body));
    f = fopen(PICKER_AUTOCONVERT_FILE, "r"); /* unattended test runs (Vita3K) */
    if (f != NULL) {
        fclose(f);
        choice = 0;
        platform_log("movies: autoconvert.txt: converting without asking");
    } else {
        picker_view_open_dialog(view, "Convert movies?", body, opts, 3);
        choice = dialog_choice(view, status);
    }
    platform_log("movies: player chose \"%s\"", opts[choice]);
    if (choice == 0) {
        go = convert_with_progress(view, &plan, status);
    } else if (choice == 1) {
        movie_prep_decline(&plan);
    } else {
        go = 0;
    }
    picker_view_close_modal(view);
    movie_prep_free(&plan);
    return go;
}

/* Back from renpy7.bin (D-068): its result, if it sent one. One line per
 * step it ran (app/renpy7_main.c): "<step> <PASS|FAIL> <seconds>[ <folder>]"
 * for selftest, fixture and game, and "reason <sentence>" when a game could
 * not run for a known reason (scripts too large, R7-5). The tests get a
 * dialog; a game is selected again in the list, with a dialog only when it
 * stopped with an error. */
static void renpy7_result(PickerView *view, const PickerStatus *status, const GameEntry *games, int n)
{
    char result[1400], body[600] = "", *line, *save = NULL;
    char game_title[GAME_TEXT_MAX] = "", game_reason[400] = "";
    int tested = 0, all_passed = 1, game_failed = 0;

    if (handoff_take(HANDOFF_TO_PICKER, result, sizeof(result)) < 0) {
        return;
    }
    for (line = strtok_r(result, "\n", &save); line != NULL; line = strtok_r(NULL, "\n", &save)) {
        char step[16], verdict[16];
        double secs = 0.0;
        int off = 0, pass;
        size_t used = strlen(body);

        platform_log("picker: back from renpy7.bin: \"%s\"", line);
        if (strncmp(line, "reason ", 7) == 0) {
            snprintf(game_reason, sizeof(game_reason), "%s", line + 7);
            continue;
        }
        if (sscanf(line, "%15s %15s %lf %n", step, verdict, &secs, &off) < 3) {
            continue;
        }
        pass = strcmp(verdict, "PASS") == 0;
        if (strcmp(step, "selftest") == 0) {
            tested = 1;
            all_passed &= pass;
            snprintf(body + used, sizeof(body) - used, "The Python 2 runtime %s its self-test (%.1f s). ",
                     pass ? "passed" : "failed", secs);
        } else if (strcmp(step, "fixture") == 0) {
            tested = 1;
            all_passed &= pass;
            snprintf(body + used, sizeof(body) - used, "The Ren'Py 7 engine %s its test game (%.1f s). ",
                     pass ? "ran" : "failed to run", secs);
        } else if (strcmp(step, "game") == 0) {
            const char *base = off > 0 ? line + off : "";
            int i;

            game_title[0] = '\0';
            for (i = 0; i < n; i++) {
                if (strcmp(games[i].base, base) == 0) {
                    picker_view_select(view, i);
                    snprintf(game_title, sizeof(game_title), "%s", games[i].title);
                    break;
                }
            }
            if (game_title[0] == '\0') {
                snprintf(game_title, sizeof(game_title), "%s", base);
            }
            game_failed = !pass;
        }
    }
    if (game_failed) {
        char msg[700];

        if (game_reason[0] != '\0') {
            snprintf(msg, sizeof(msg), "%s: %s", game_title, game_reason);
            info_dialog(view, status, "This game cannot run on the Vita", msg);
        } else {
            snprintf(msg, sizeof(msg), "%s stopped with an error on the Ren'Py 7 engine. Ren'Py's messages are in "
                     "ux0:data/RenPy-Vita/log.txt; please send it.", game_title);
            info_dialog(view, status, "The game stopped with an error", msg);
        }
    }
    if (tested) {
        size_t used = strlen(body);

        snprintf(body + used, sizeof(body) - used, "%s", all_passed ? "Please send log.txt."
                                                                    : "Please send log.txt: it says what failed.");
        info_dialog(view, status, "Ren'Py 7 engine test", body);
    }
}

/* A Ren'Py 7 game (Python 2, engine 7.x) runs on renpy7.bin (D-068). */
static int is_renpy7_game(const GameEntry *g)
{
    return g->python_major == 2 && g->engine_major == 7;
}

/* Starts a Ren'Py 7 game (R7-5): the movie question of Ren'Py 8 games
 * (D-059; renpy7.bin plays the converted copies since TEST_REPORT 7dr), the
 * starting screen, then renpy7.bin, which does not return here when the
 * switch works. The deep-file preparation is still skipped: the Ren'Py 7
 * launcher does not use it yet (R7-4). */
static void start_renpy7(PickerView *view, const PickerStatus *status, const GameEntry *g)
{
    char request[GAME_PATH_MAX + GAME_TEXT_MAX + 16];
    int i;

    if (!movies_before_play(view, g, status)) {
        return; /* "Back": stay in the list */
    }

    platform_log("picker: chose %s (%s, Ren'Py %s): renpy7.bin", g->folder, g->base, g->engine_version);
    picker_view_set_starting_note(view, game_library_prepared_on_pc(MOVIE_CACHE_ROOT, g->folder) ? PICKER_RENPY7_PREPARED_NOTE
                                                                             : PICKER_RENPY7_FIRST_START_NOTE);
    for (i = 0; i < 2; i++) {
        renderer_begin_frame(RENPYVITA_RGBA(0x4F, 0x70, 0x7F, 255));
        picker_view_draw_starting(view);
        renderer_end_frame();
    }
    /* The folder lets renpy7.bin show the game's starting screen too. */
    snprintf(request, sizeof(request), "game %s\nfolder %s\n", g->base, g->folder);
    handoff_exec(HANDOFF_RENPY7, HANDOFF_TO_RENPY7, request);
    picker_view_set_starting_note(view, NULL);
    info_dialog(view, status, "Ren'Py 7 engine", "renpy7.bin could not be started. The log says why.");
}

/* Big-heap mode for Ren'Py 8 games (TEST_REPORT 7dl): a game whose cache
 * holds the marker the launcher writes when the Python heap ran nearly full
 * (runtime/python/vita_launcher.py, BIG_HEAP_MARKER) is played after
 * eboot.bin restarts itself with HANDOFF_EBOOT_GAME, which makes
 * platform/vita/heap.c reserve 40 MiB less outside the heap. Returns only
 * when no restart is needed or it failed (the game then plays here). */
/* Set when this start of eboot.bin is that restart: never restart twice,
 * even when the bigger heap was not granted. */
static int g_big_heap_restarted;

static void big_heap_before_play(PickerView *view, const GameEntry *g)
{
    char marker[GAME_PATH_MAX + 48], request[GAME_PATH_MAX + GAME_TEXT_MAX + 16];
    struct stat st;
    extern int renpyvita_big_heap;
    int i;

    if (renpyvita_big_heap == 2 || g_big_heap_restarted) {
        return;
    }
    snprintf(marker, sizeof(marker), "%s/game/cache/renpyvita-bigheap.txt", g->base);
    if (stat(marker, &st) != 0) {
        return;
    }
    platform_log("picker: %s needs the bigger Python heap (%s): restarting eboot.bin for it (TEST_REPORT 7dl)",
                 g->folder, marker);
    picker_view_set_starting_note(view, "Restarting with more memory for this game.");
    for (i = 0; i < 2; i++) {
        renderer_begin_frame(RENPYVITA_RGBA(0x4F, 0x70, 0x7F, 255));
        picker_view_draw_starting(view);
        renderer_end_frame();
    }
    snprintf(request, sizeof(request), "game %s\nfolder %s\n", g->base, g->folder);
    handoff_exec(HANDOFF_EBOOT, HANDOFF_EBOOT_GAME, request);
    picker_view_set_starting_note(view, NULL);
    platform_log("picker: restart for the bigger heap failed; playing with the normal heap");
}

/* After big_heap_before_play's restart: the game to play, by base, or -1. */
static int big_heap_requested_game(const GameEntry *games, int n)
{
    char request[GAME_PATH_MAX + GAME_TEXT_MAX + 16];
    extern int renpyvita_big_heap;
    size_t len;
    int i;

    if (handoff_take(HANDOFF_EBOOT_GAME, request, sizeof(request)) < 0) {
        return -1;
    }
    g_big_heap_restarted = 1;
    platform_log("picker: started for \"%.*s\" (%s)", (int)strcspn(request, "\n"), request,
                 renpyvita_big_heap == 2 ? "big-heap mode, TEST_REPORT 7dl" : "big-heap mode not granted");
    if (strncmp(request, "game ", 5) != 0) {
        return -1;
    }
    len = strcspn(request + 5, "\n");
    for (i = 0; i < n; i++) {
        if (strlen(games[i].base) == len && strncmp(games[i].base, request + 5, len) == 0 &&
            games[i].status == GAME_PLAYABLE && !is_renpy7_game(&games[i])) {
            return i;
        }
    }
    platform_log("picker: that game is no longer in the list");
    return -1;
}

void picker_autostart_renpy7(void)
{
    FILE *f = fopen(PICKER_AUTOSTART_FILE, "r");
    char want[GAME_PATH_MAX] = "", more[2 * GAME_PATH_MAX] = "", line[GAME_PATH_MAX];
    char request[3 * GAME_PATH_MAX + 2];

    if (f == NULL) {
        return;
    }
    if (fgets(want, sizeof(want), f) != NULL) {
        want[strcspn(want, "\r\n")] = '\0';
    }
    /* Further lines go with a request as they are (e.g. "folder <name>":
     * the game's cache folder, D-073). */
    while (fgets(line, sizeof(line), f) != NULL) {
        line[strcspn(line, "\r\n")] = '\0';
        if (line[0] != '\0' && strlen(more) + strlen(line) + 2 < sizeof(more)) {
            strcat(more, line);
            strcat(more, "\n");
        }
    }
    fclose(f);
    if (strcmp(want, "renpy7-selftest") == 0) {
        snprintf(request, sizeof(request), "selftest fixture\n");
    } else if (strncmp(want, "renpy7-request:", 15) == 0) {
        snprintf(request, sizeof(request), "%s\n%s", want + 15, more);
    } else {
        return; /* a Ren'Py 8 game: picker_run() starts it */
    }
    /* One-shot: removed first, so the return here does not start it again. */
    remove(PICKER_AUTOSTART_FILE);
    platform_log("picker: autostart: renpy7.bin request \"%.*s\" (before VitaGL starts)",
                 (int)strcspn(request, "\n"), request);
    handoff_exec(HANDOFF_RENPY7, HANDOFF_TO_RENPY7, request);
}

PickerAction picker_run(GameEntry *chosen)
{
    UiBackend be = picker_backend();
    PickerPaths paths = {"app0:fonts/Montserrat-ExtraBold.ttf", "app0:fonts/Montserrat-Bold.ttf",
                         "app0:renpy/common/DejaVuSans-Bold.ttf", PICKER_GAMES_ROOT};
    GameEntry *games = (GameEntry *)calloc(GAME_LIBRARY_MAX_GAMES, sizeof(GameEntry));
    uint64_t *playtime = (uint64_t *)calloc(GAME_LIBRARY_MAX_GAMES, sizeof(uint64_t));
    PickerView *view;
    PickerAction action = PICKER_ACTION_NONE;
    PickerStatus status = {-1, 0, -1, 0};
    uint32_t prev = 0;
    double last_status = -10.0;
    double stats_start = platform_time_seconds(), frame_sum = 0.0, frame_max = 0.0;
    int frames = 0;
    int n;

    if (games == NULL || playtime == NULL) {
        platform_log("picker: out of memory; running diagnostics instead");
        free(games);
        free(playtime);
        return PICKER_ACTION_DIAGNOSTICS;
    }
    mkdir("ux0:data/RenPy-Vita", 0777);
    mkdir(PICKER_GAMES_ROOT, 0777);

    renderer_set_texture_logging(0);
    view = picker_view_new(&be, &paths);
    if (view == NULL) {
        platform_log("picker: FAIL cannot open the launcher fonts in app0:fonts; running diagnostics instead");
        renderer_set_texture_logging(1);
        free(games);
        free(playtime);
        return PICKER_ACTION_DIAGNOSTICS;
    }
    deep_recover_all();
    n = scan(games, playtime);
    picker_view_set_games(view, games, n, playtime);
    platform_log("picker: ready (D-040); X play, Triangle options");
    renpy7_result(view, &status, games, n);

    /* Restarted for a Ren'Py 8 game's bigger heap (7dl): play it now; its
     * movies and deep files were prepared before the restart. */
    {
        int i = big_heap_requested_game(games, n);

        if (i >= 0) {
            picker_view_select(view, i);
            action = PICKER_ACTION_PLAY;
        }
    }

    /* Unattended test runs (Vita3K, D-043): ux0:data/RenPy-Vita/autostart.txt
     * naming a game folder starts that game after one picker frame. Absent on
     * a normal install, so nothing changes for users. */
    {
        FILE *f = fopen(PICKER_AUTOSTART_FILE, "r");
        char want[GAME_TEXT_MAX] = "";

        if (f != NULL) {
            if (fgets(want, sizeof(want), f) != NULL) {
                want[strcspn(want, "\r\n")] = '\0';
            }
            fclose(f);
        }
        if (want[0] != '\0' && action != PICKER_ACTION_PLAY) {
            int i;
            for (i = 0; i < n; i++) {
                if (strcmp(games[i].folder, want) == 0 && games[i].status == GAME_PLAYABLE) {
                    break;
                }
            }
            platform_log("picker: autostart \"%s\" (%s)", want, i < n ? "found" : "not found or not playable");
            if (i < n) {
                renderer_begin_frame(RENPYVITA_RGBA(0x4F, 0x70, 0x7F, 255));
                picker_view_draw(view, &status);
                renderer_end_frame();
                picker_view_select(view, i);
                if (is_renpy7_game(&games[i])) {
                    start_renpy7(view, &status, &games[i]);
                    action = PICKER_ACTION_NONE;
                } else {
                    action = deep_before_play(view, &games[i], &status) && movies_before_play(view, &games[i], &status)
                                 ? PICKER_ACTION_PLAY
                                 : PICKER_ACTION_NONE;
                    if (action == PICKER_ACTION_PLAY) {
                        big_heap_before_play(view, &games[i]);
                    }
                }
            }
        }
    }

    while (action != PICKER_ACTION_PLAY && action != PICKER_ACTION_DIAGNOSTICS) {
        PlatformInput in;
        double now;
        uint32_t held;

        platform_poll_input(&in);
        now = platform_time_seconds();
        held = picker_buttons(in.buttons);
        action = picker_view_input(view, held & ~prev, held, now);
        prev = held;
        if (action == PICKER_ACTION_PLAY && is_renpy7_game(&games[picker_view_selected(view)])) {
            start_renpy7(view, &status, &games[picker_view_selected(view)]);
            action = PICKER_ACTION_NONE;
            prev = ~0u;
        }
        if (action == PICKER_ACTION_PLAY &&
            (!deep_before_play(view, &games[picker_view_selected(view)], &status) ||
             !movies_before_play(view, &games[picker_view_selected(view)], &status))) {
            action = PICKER_ACTION_NONE;
            prev = ~0u; /* the dialog's last button is still down */
        }
        if (action == PICKER_ACTION_PLAY) {
            big_heap_before_play(view, &games[picker_view_selected(view)]);
        }

        if (action == PICKER_ACTION_CONVERT_MOVIES) {
            movies_from_options(view, &games[picker_view_selected(view)], &status);
            action = PICKER_ACTION_NONE;
            prev = ~0u; /* the dialog's last button is still down */
        }
        if (action == PICKER_ACTION_IMAGE_SIZE) {
            images_from_options(view, &games[picker_view_selected(view)], &status);
            action = PICKER_ACTION_NONE;
            prev = ~0u;
        }
        if (action == PICKER_ACTION_RENPY7_TEST) {
            /* D-068, R7-1: renpy7.bin runs its Python 2 self-test and
             * switches back here; renpy7_result() shows what it found. */
            handoff_exec(HANDOFF_RENPY7, HANDOFF_TO_RENPY7, "selftest fixture\n");
            info_dialog(view, &status, "Ren'Py 7 engine", "renpy7.bin could not be started. The log says why.");
            action = PICKER_ACTION_NONE;
            prev = ~0u;
        }
        if (action == PICKER_ACTION_RESCAN) {
            n = scan(games, playtime);
            picker_view_set_games(view, games, n, playtime);
            action = PICKER_ACTION_NONE;
        }
        if (now - last_status >= 1.0) {
            if (platform_local_time(&status.hour, &status.minute) != 0) {
                status.hour = -1;
            }
            if (platform_battery(&status.battery_percent, &status.charging) != 0) {
                status.battery_percent = -1;
            }
            last_status = now;
        }

        renderer_begin_frame(RENPYVITA_RGBA(0x4F, 0x70, 0x7F, 255));
        picker_view_draw(view, &status);
        renderer_end_frame();

        /* Responsiveness evidence (TEST_REPORT 7at): every slow frame, and
         * a summary every 10 s. A frame is input + draw + swap (vsync). */
        {
            double ms = (platform_time_seconds() - now) * 1000.0;

            frames++;
            frame_sum += ms;
            if (ms > frame_max) {
                frame_max = ms;
            }
            if (ms > 50.0) {
                platform_log("picker: slow frame %.0f ms (buttons 0x%03x)", ms, (unsigned)held);
            }
            if (now - stats_start >= 10.0) {
                platform_log("picker: %d frames in %.1f s, mean %.1f ms, max %.0f ms", frames, now - stats_start,
                             frame_sum / frames, frame_max);
                frames = 0;
                frame_sum = 0.0;
                frame_max = 0.0;
                stats_start = now;
            }
        }
    }

    if (action == PICKER_ACTION_PLAY) {
        int i = picker_view_selected(view);

        *chosen = games[i];
        platform_log("picker: chose [%d] %s (%s)", i, chosen->folder, chosen->base);
        /* Two frames so the "Starting" screen is the one left on display
         * while Python and Ren'Py come up. */
        for (i = 0; i < 2; i++) {
            renderer_begin_frame(RENPYVITA_RGBA(0x4F, 0x70, 0x7F, 255));
            picker_view_draw_starting(view);
            renderer_end_frame();
        }
    } else {
        platform_log("picker: diagnostics chosen");
    }
    {
        RendererStats rs = renderer_get_stats();
        platform_log("picker: textures live=%u bytes=%u before release", rs.texture_count, (unsigned)rs.texture_bytes);
    }
    picker_view_free(view);
    renderer_set_texture_logging(1);
    free(games);
    free(playtime);
    return action;
}
