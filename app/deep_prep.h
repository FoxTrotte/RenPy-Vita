/*
 * Game files nested deeper than the Vita opens (D-061, TEST_REPORT 7cc).
 *
 * The Vita opens nothing more than GAME_PATH_DEPTH_MAX path components below
 * a device root (7cb): readdir lists deeper entries, stat and open fail with
 * 0x80010016. Some games nest their files deeper than that once they sit in
 * ux0:data/RenPy-Vita/games/<folder>/game.
 *
 * Before such a game's first start the launcher, inside the game's own
 * folder, renames each non-empty directory that sits exactly `limit`
 * components deep to <base>/.rvlift-N (shallow: its files open), copies its
 * files into <cache>/deep/<FNV-1a 64 of the path under game/>.dat, and
 * renames it back (again inside a lifted tree that is still too deep). The
 * game folder ends as it was. A journal (<cache>/deep-journal.txt, rewritten
 * before every rename) lets deep_recover() undo an interrupted lift.
 * <cache>/deep.txt indexes the copies (path under game/, size, file name) and
 * records a signature of the deep region's listing (names and sizes as
 * readdir gives them), so the copies are rebuilt only when it changes.
 * vita_launcher.py serves them to Ren'Py (a scandirfiles callback and a
 * file-open callback in renpy.loader, as Ren'Py does for Android APK files).
 *
 * The decisions use component counts only, so tests/host/test_deep_prep.py
 * runs this on a PC with a small limit.
 */
#ifndef RENPYVITA_DEEP_PREP_H
#define RENPYVITA_DEEP_PREP_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    int files;            /* entries listed below the limit (the signature's input) */
    uint64_t signature;   /* FNV-1a 64 of their paths and sizes */
    char sample[512];     /* one such file's path, for the probe; "" if none */
} DeepScan;

/* Path components below the device root ("ux0:a/b" and "/a/b" are 2). */
int deep_path_depth(const char *path);

/* Lists what lies deeper than `limit` under game_dir, without opening it. */
int deep_scan(const char *game_dir, int limit, DeepScan *out);

/* 1 when <cache>/deep.txt describes exactly this scan. */
int deep_store_valid(const char *cache_dir, const DeepScan *scan);

/* Lifts, copies and restores as described above; writes deep.txt. base
 * holds game/. Returns the number of files copied, or < 0 with err set
 * (the game folder is restored, or the journal records what to undo). */
int deep_build(const char *base, const char *cache_dir, int limit, const DeepScan *scan, char *err, size_t err_len);

/* Undoes lifts an interrupted deep_build left (its journal); returns how
 * many folders were put back, < 0 when one could not be. */
int deep_recover(const char *cache_dir);

/* Vita only: logs whether other ways of opening `path` (a file deeper than
 * the limit) work: the "ux0:/" spelling and the SceIofilemgr syscalls
 * (D-061 A). No-op on the PC. */
void deep_probe(const char *path);

#endif
