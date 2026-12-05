/*
 * Time played per game (D-040), shown by the picker.
 *
 * Stored in one text file (ux0:data/RenPy-Vita/playtime.txt), one line per
 * game folder: "<seconds>\t<folder>\n". While a game runs, a background
 * thread adds the elapsed time every interval, so closing the app with the
 * PS button loses at most one interval.
 */
#ifndef RENPYVITA_PLAYTIME_H
#define RENPYVITA_PLAYTIME_H

#include <stddef.h>
#include <stdint.h>

/* Seconds recorded for folder (0 when none). */
uint64_t playtime_get(const char *file, const char *folder);

/* Adds seconds to folder's total; 0 on success. Writes file.tmp, then
 * replaces file (a leftover .tmp is read when file is missing). */
int playtime_add(const char *file, const char *folder, uint64_t seconds);

/* "NOT PLAYED YET", "LESS THAN A MINUTE", "1 MINUTE", "45 MINUTES",
 * "1 HOUR", "2 HOURS 5 MINUTES" (minutes shown below 10 hours), "12 HOURS". */
void playtime_format(uint64_t seconds, char *out, size_t cap);

/* Starts the session thread for folder (flushes every interval_s seconds);
 * playtime_session_stop() flushes the remainder and joins it. */
int playtime_session_start(const char *file, const char *folder, unsigned interval_s);
void playtime_session_stop(void);

#endif
