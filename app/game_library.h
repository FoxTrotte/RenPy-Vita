/*
 * Game library: finds the user's Ren'Py games under one folder
 * (ux0:data/RenPy-Vita/games on the Vita) and describes each one for the
 * game picker (milestone 18, D-039).
 *
 * Inspection only: files are listed and a few small text files are read as
 * text (the game's renpy/vc_version.py, renpy/__init__.py and
 * game/options.rpy). Nothing is executed, imported, unpickled or modified
 * (CLAUDE.md rule 12, D-036).
 *
 * Portable C (opendir/readdir/stat) so tests/host/test_game_library.py runs it
 * on the PC against synthetic game folders.
 */
#ifndef RENPYVITA_GAME_LIBRARY_H
#define RENPYVITA_GAME_LIBRARY_H

#include <stdint.h>

#define GAME_LIBRARY_MAX_GAMES 128
#define GAME_PATH_MAX 512
#define GAME_TEXT_MAX 128
/* The PS Vita opens nothing more than 10 path components below a device
 * root ("ux0:1/2/.../10"): deeper files are listed by readdir but stat and
 * open fail with 0x80010016 (TEST_REPORT 7cb, measured on the console). */
#define GAME_PATH_DEPTH_MAX 10

typedef enum {
    GAME_PLAYABLE = 0,     /* a Ren'Py 8 game, or a Ren'Py 7 one (python_major 2, engine_major 7:
                            * runs on renpy7.bin, D-068) */
    GAME_UNSUPPORTED = 1,  /* recognised, but cannot run (e.g. Ren'Py 7 / Python 2) */
    GAME_NOT_A_GAME = 2,   /* no game/ folder with scripts */
} GameStatus;

typedef enum {
    GAME_TITLE_FOLDER = 0,  /* the folder name */
    GAME_TITLE_LAUNCHER,    /* the Windows/Linux launcher name (Game.exe) */
    GAME_TITLE_CONFIG,      /* define config.name in game/options.rpy */
} GameTitleSource;

typedef struct {
    char folder[GAME_TEXT_MAX];    /* entry name under the library root */
    char base[GAME_PATH_MAX];      /* Ren'Py "base" dir (contains game/) */
    char title[GAME_TEXT_MAX];     /* UTF-8 display title */
    GameTitleSource title_source;
    char engine_version[32];       /* "8.3.4.24120703", "7.4.11", or "" */
    int engine_major;              /* 0 = unknown */
    int engine_minor;
    int python_major;              /* 2, 3, or 0 = unknown */
    char detected_by[96];          /* which files gave the version and the
                                    * Python (logged; docs/VERSION_DETECTION.md) */
    int rpyc_files, rpy_files, rpa_files;
    int image_files, audio_files, video_files;
    uint64_t game_bytes;           /* bytes under game/ */
    int truncated;                 /* file walk stopped at its safety cap */
    int nested;                    /* base is one folder deeper than folder/ */
    int deepest;                   /* most path components of an entry below the
                                    * device root ("ux0:a/b" = 2); see
                                    * GAME_PATH_DEPTH_MAX */
    char exe[GAME_PATH_MAX];       /* Windows launcher (icon source, D-040), or "" */
    char icon[GAME_PATH_MAX];      /* loose game/gui/window_icon.png etc., or "" */
    char banner[GAME_PATH_MAX];    /* loose game/gui/main_menu.png etc., or "" */
    GameStatus status;
    char reason[GAME_TEXT_MAX];    /* why not playable, or a warning; "" if none */
    int full_size_images;          /* Options > Images: full size chosen for this
                                    * game (D-064); set by the picker, not the scan */
} GameEntry;

/*
 * Inspects root/folder. Returns 0 and fills *out (status included) when the
 * entry is a directory, -1 otherwise.
 */
int game_library_inspect(const char *root, const char *folder, GameEntry *out);

/*
 * Inspects every directory under root (hidden ones skipped), sorted by
 * title (case-insensitive ASCII), playable games first. Returns the number
 * stored in out (at most max), or -1 when root cannot be opened.
 */
int game_library_scan(const char *root, GameEntry *out, int max);

const char *game_status_name(GameStatus status);

/* Path components below the device root ("ux0:a/b" = 2). */
int game_path_depth(const char *path);

/* Games placed directly in a device root (ux0:<game>/game/...), where games
 * nested too deep for ux0:data/RenPy-Vita/games still fit (TEST_REPORT
 * 7cb): only folders with a game/ folder are inspected (a cheap check first,
 * so ux0:app and the like are not walked). Appends to out[*n] while *n < max
 * and sorts out[0..*n) again. Returns how many were added. */
int game_library_scan_root(const char *device_root, GameEntry *out, int *n, int max);

/* Files a PC prepared for this game's first start (prepare-games.bat / .sh,
 * D-073): <cache_root>/<folder>/prepared/manifest.json exists (cache_root:
 * MOVIE_CACHE_ROOT). The game's launcher (vita_launcher.py) checks and
 * copies them. */
int game_library_prepared_on_pc(const char *cache_root, const char *folder);

#endif
