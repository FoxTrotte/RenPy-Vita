#ifndef RENPYVITA_DIAGNOSTICS_H
#define RENPYVITA_DIAGNOSTICS_H

/*
 * Startup diagnostics.
 *
 * The problem this solves: when a Vita program dies before main(), it cannot
 * write anything through the normal logger, because the logger's file handle
 * is opened by main(). Historically that meant a crash produced no evidence
 * at all, and a stale log from an earlier run looked like a fresh success.
 *
 * So this module writes a fixed set of markers with raw sceIo* calls from C
 * constructors, which run before main() and before the C library is fully
 * initialised:
 *
 *   ux0:data/RenPy-Vita/startup.log   S1, S2   (constructors)
 *   ux0:data/RenPy-Vita/log.txt       everything else
 *
 * startup.log is truncated by the first constructor, so a run that gets that
 * far can never leave the previous run's file behind. diagnostics_log_startup()
 * then copies those lines into log.txt, so the ordinary single log file is
 * complete whenever main() is reached.
 *
 * It also reports the environment that the two Phase 4 probes could only
 * guess at: whether the kernel relocated the module, where the segments
 * landed, the firmware, and the memory pools.
 */

/* Called once from app_run(), after platform_init() has opened log.txt. */
void diagnostics_log_startup(void);

/* Non-zero when both constructors ran. Only meaningful after main() starts. */
int diagnostics_startup_markers_ok(void);

#endif
