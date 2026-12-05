/*
 * Runtime layer: Python host integration (milestones: Phase 2/4 fusion and
 * upstream package import).
 *
 * Links the cross-built CPython 3.12.8 (persistent path, see
 * docs/CPYTHON_VITA_PROBE.md), the Cython objects for the pinned Ren'Py
 * modules (docs/UPSTREAM_BASELINE.md) and the upstream pure-Python tree as
 * app0:/renpy.zip into the main application, and provides two self-checks:
 *
 *   pyhost_selftest()        phase 9 - interpreter, pydict, allocator;
 *   pyhost_renpy_selftest()  phase 11 - real renpy package, renpy.ast
 *                            classes, whitelisted unpickling.
 *
 * Scope: these are feasibility slices inside the app, not the engine. They
 * prove the interpreter and Cython modules coexist with VitaGL in one
 * process, that the pinned upstream package imports on the device, and that
 * a compiled-script payload can be loaded through a class whitelist. No game
 * script is executed and no statement is interpreted.
 */

#ifndef RENPYVITA_PYHOST_H
#define RENPYVITA_PYHOST_H

#include <stddef.h>
#include <stdint.h>

/*
 * Initialise the interpreter, execute Python, import renpy.pydict and
 * exercise the allocator, logging every step through platform_log().
 *
 * Steps:
 *   1. register renpy.pydict / renpy.cslots / renpy.astsupport inittab
 *      entries (before init);
 *   2. PyConfig with module_search_paths = app0:/python312.zip plus
 *      app0:/renpy.zip, with ux0:data/RenPy-Vita fallbacks;
 *   3. Py_InitializeFromConfig, version check;
 *   4. PyRun_SimpleString compute + read the result back;
 *   5. import renpy.pydict and run its DictItems/find_changes check;
 *   6. PyMem_RawMalloc(8 MiB)/touch/free;
 *   7. log Python stats and post-init free memory.
 *
 * Returns 1 when every step passed, 0 on the first failure (after logging
 * which step failed). Blocking; no frames are drawn while it runs. The
 * interpreter is NOT finalised (matching the probes; finalize at process
 * exit is unnecessary and a known crash-avoidance choice on embedded).
 */
int pyhost_selftest(void);

/*
 * Phase 11: import the real upstream package from app0:/renpy.zip, load
 * renpy.object then renpy.ast, and unpickle two synthetic payloads through
 * runtime/python/renpy_check.py (shipped as app0:/renpy_check.py):
 *
 *   payload  - decompressed .rpyc slot referencing renpy.ast.Say/Menu;
 *              must load into those classes with script version 5003000.
 *   hostile  - decompressed .rpyc slot that would call os.system();
 *              must be REFUSED by the class whitelist. Accepting it is a
 *              failure, not a pass.
 *
 * Must be called after pyhost_selftest(): it uses the interpreter that
 * pyhost_selftest initialised. Returns 1 when both payloads behave as
 * required, 0 otherwise (after logging the reason).
 */
int pyhost_renpy_selftest(const uint8_t *payload, size_t payload_size,
                          const uint8_t *hostile, size_t hostile_size);

/*
 * Phase 12: parse whole .rpyc containers with the engine's own parser and
 * load their script slots.
 *
 *   ast_rpyc     - a valid .rpyc; upstream renpy.script.Script.read_rpyc_data
 *                  must find a script slot and the slot must unpickle into
 *                  renpy.ast.Say/Menu through the whitelist.
 *   hostile_rpyc - a valid container whose slot would call os.system(); it
 *                  must be REFUSED.
 *
 * Uses runtime/python/renpy_check.py (app0:/renpy_check.py) function
 * run_script(). Nothing is executed and no engine state is created. Must be
 * called after pyhost_selftest(). Returns 1 only if both fixtures behave as
 * required.
 */
int pyhost_script_selftest(const uint8_t *ast_rpyc, size_t ast_size,
                           const uint8_t *hostile_rpyc, size_t hostile_size);

/*
 * Phase 13: inspect a script slot compiled by the pinned upstream parser.
 *
 *   payload      - decompressed slot from assets/generated/fixture_game.rpyc,
 *                  which tools/gen_real_rpyc_fixture.py compiles from
 *                  tests/fixtures/game/script.rpy with the real parser.
 *   slot         - 1 (raw statements) or 2 (after static transforms, where
 *                  dialogue is wrapped in TranslateSay). Both must describe
 *                  the same labels, dialogue and menu.
 *
 * Uses runtime/python/renpy_check.py function run_game_script(). Nothing is
 * executed. Must be called after pyhost_selftest(). Returns 1 only when the
 * tree matches the compiled fixture.
 */
int pyhost_game_script_selftest(const uint8_t *payload, size_t payload_size,
                                int slot);

/*
 * Phase 14: import the complete upstream engine.
 *
 * Imports every statically linked upstream native module one by one, then
 * calls upstream renpy.import_all() (which also creates the store). Logs one
 * "engine: ..." line per finding so every failure is visible in one run.
 * Uses runtime/python/renpy_check.py function run_engine_import(). No SDL
 * video, GL or game directory is involved. Must be called after
 * pyhost_selftest(). Returns 1 only when every module imported and
 * import_all() completed.
 */
int pyhost_engine_import_selftest(void);

/*
 * Phase 15: Ren'Py's own display layer on a VitaGL context.
 *
 * renpy.pygame.display opens a GL window through the SDL GL bridge
 * (renderer/vitagl/sdl_gl_bridge.c), renpy.uguu.gl resolves the GL entry
 * points (checked against upstream's required list), three colour frames are
 * swapped through Ren'Py's flip(), and upstream's built-in shaders (from
 * app0:/assets/_shaders.rpym) are compiled with upstream's ShaderCache and
 * Program. Uses renpy_check.py run_gl_bridge(). Requires VitaGL initialised
 * (the renderer self-test does that) and phase 14's import_all(). Returns 1
 * only when every step passed.
 */
int pyhost_gl_bridge_selftest(void);

/*
 * Phase 16: boot the synthetic fixture game with upstream Ren'Py start-up
 * (renpy.py main() -> renpy.bootstrap) on VitaGL through the SDL GL bridge.
 * Uses renpy_check.py run_boot_fixture() and app0:/vita_launcher.py. Must be
 * the first renpy.import_all() in the process (D-038): phases 14 and 15 are
 * not run in the same launch. Returns 1 when the game reached its dialogue
 * line and quit with status 0.
 */
int pyhost_boot_fixture_selftest(void);

/*
 * Milestone 18: run the user's game whose Ren'Py base folder (the one that
 * contains game/) is game_base, as chosen in the picker (D-039). Uses
 * renpy_check.py run_game() and app0:/vita_launcher.py, with the hang
 * watchdog armed. Same D-038 rule as the fixture: one game per process.
 * Returns 1 when the game quit with status 0.
 */
int pyhost_boot_game(const char *game_base);

#endif /* RENPYVITA_PYHOST_H */
