# HANDOFF — RenPy-Vita

**Audience:** an AI coding agent (Claude Code) picking this project up with no
memory of the previous sessions. Read this file first, then `CLAUDE.md`
(the same rules as `AGENTS.md`), then the docs listed in §11.

**Written:** 2026-11-21, after commit `d583b1a` (phase 13).
**Updated:** 2026-11-21 by a Claude Code session: prior-art survey, display
bridge decided (D-033), full native module set built and linked (D-034,
D-035), phase 14 built. See §0. **Updated again 2026-11-21 (commit after
`47c5834`): phase 16 PASS on device - the upstream engine boots a synthetic
game and draws its scene with text (TEST_REPORT §7aq). See §0 item 6.**
**Owner:** the repository owner, who builds and runs on a physical Vita and returns logs.
They do not want to debug toolchains; they want a VPK to install and a log to
send back.

---

## 0. What changed in the 2026-11-21 Claude Code session (read this first)

1. **Prior art exists and was never surveyed.** SonicMastr/renpy-vita
   (Ren'Py 7) and Grimiku/RenPy-Vita-8 (Ren'Py 8, Python 3.11, VitaGL branch,
   pushed 2026-04) run the real engine on hardware with exactly HANDOFF's
   "option A": CPython + every Ren'Py Cython module + SDL2 + VitaGL under
   unmodified `renpy.display`/`renpy.gl2`. They are per-game installers, not
   runners, and older engines. D-033 records them and **closes §8: option A.**
2. **All 60 upstream native modules now build and link** (D-034,
   `docs/NATIVE_BUILD.md`), from upstream's own `setup.py` in `RENPY_STATIC`
   mode. Vita differences go through three audited mechanisms (D-035):
   C patches, Python overlays for unbuilt `.pyx`, stdlib stand-ins.
3. **Phase 14** (all native modules + `renpy.import_all()`) is built into the
   self-test VPK together with phase 13. One device run settles both
   (§7ac, §7ad).
4. **D-036 accepted by the owner:** running a game means executing the
   game's Python; the whitelist applies to inspection (scan/cache), not to
   running games. §2 rule 2 is narrowed accordingly.
6. **Phase 16 PASS on hardware (§7ag-§7aq).** Getting there took eight
   device runs, each with one root cause (all in §7 below and in
   TEST_REPORT): CPython thread stacks, FBO colour renderbuffers, broken
   timed waits, a HarfBuzz 14.5.0 self-deadlock, and texture uploads
   (pixel-unpack buffers). Diagnostics that stay in the app: a GIL-safe
   Python stack watchdog (`boot_stacks.txt`), a native hang watchdog that
   crashes deliberately after 45 s without a heartbeat (so a core dump
   exists), and Ren'Py's log mirrored live into `log.txt`.
5. The texture cache stays in scope (owner's idea, D-003/D-004 still apply):
   downscale, then load through upstream's own `oversample` support so the
   layout keeps the original virtual size. See D-038 when written.

## 1. The project in thirty seconds

RenPy-Vita is a PlayStation Vita homebrew application that runs **already
published, user-supplied Ren'Py games** — extracted Windows builds. It does
not reimplement Ren'Py; it embeds **CPython 3.12.8** and the **real upstream
Ren'Py 8.5.3 package**, with VitaGL as the graphics backend and the Windows
engine binaries replaced, never emulated.

Today the **real engine boots a synthetic game on the Vita** and draws its
scene: background, a card with text, a dialogue line, a dissolve, then quits
(§7aq). It has not run a real game yet, it takes ≈ 87 s from launch to the
first scene, and there is no game picker; §9 breaks down what is left.

The single most important cultural rule: **never claim something works
without a device log in `docs/logs/` and a matching section in
`docs/TEST_REPORT.md`.** Host tests, Vita3K and the physical Vita are three
separate columns of evidence and must never be conflated.

---

## 2. Non-negotiable constraints

These come from the owner and from hard experience. Violating one of them has
already cost days at least once.

1. **Reuse upstream Ren'Py.** Never write a "small Ren'Py-compatible parser"
   and call it progress. `.rpyc` is mandatory for real games (many ship with
   no `.rpy` source at all).
2. **Never execute game content while inspecting it.** Scanning, caching
   and asset preparation go through the `renpy.*`-only whitelist. Launching
   a game is the user's choice to run it, and then upstream's own loaders run
   unmodified (D-036).
3. **Preserve the user's game files.** All caching is non-destructive and
   lives outside the game folder.
4. **Never bundle `libshacccg.suprx`.** It is firmware, extracted by the user.
   Show a diagnostic if it is missing.
5. **No VitaGL speedhack flags** (`DRAW_SPEEDHACK`, `TEXTURE_UPLOADS_SPEEDHACK`,
   `MATH_SPEEDHACK`, …). Upstream warns they crash or glitch. Correctness
   first; measure each optimisation separately.
6. **One app, one VPK, one launch, one log.** The owner's time is the scarce
   resource. Do not ask them to run six probes when one self-test app will do.
7. **Logs are deleted before every launch** and there is exactly one:
   `ux0:data/RenPy-Vita/log.txt` (plus `startup.log` for pre-main faults).

---

## 3. Current state — what actually works

### Proven on the physical Vita (logs archived)

| Phase | Capability | Evidence |
|---|---|---|
| 0–8 | Boot, rebasing, firmware read, memory pools, VitaGL init, error screen | §7a–§7o |
| 2 | Renderer: 100 layers @ 59.9 FPS, 15 draw calls/frame, alpha, rotate, crop, animation, overlay text | §7p |
| 9 | CPython 3.12.8 in-process, builtin C extensions, byte-verified 8 MiB allocation | §7l, §7t |
| 10 | C `.rpyc` container reader; corrupt file rejected | §7w |
| 11 | Upstream `renpy` package imports from `renpy.zip`; `renpy.ast` loads; whitelisted unpickler refuses `os.system` | §7z |
| 11b | Precompiled `.pyc` bytecode is actually used (`renpy.__file__` ends `.pyc`) | §7aa |
| 12 | Upstream `renpy.script` parses containers; slot unpickles into real `Say`/`Menu`; hostile slot refused | §7ab |
| 13 | Fixture compiled by the **real upstream parser** loads, both slots; 2 MiB bomb rejected at 1 MiB cap | **PASS — §7ac** |
| 14 | All 60 upstream native modules import; `renpy.import_all()` completes | **PASS — §7ae** (`import_all()` 10.84 s, `import renpy` 1.81 s, 12.3 MiB heap) |
| 15 | Ren'Py display layer on VitaGL via the SDL GL bridge (D-037): window, GL functions, visible frames, upstream shaders | **PASS — §7af** (owner saw the frames; 12/12 shaders, ~0.5 s each) |
| 16 | Boot a synthetic game with upstream start-up (D-038): scene, dissolve, dialogue, auto-quit | **PASS — §7aq** (owner saw scene + text; exit 0; launch→scene ≈ 87 s, script load 26 s, 35.6 MiB heap high-water) |

### Measured facts worth remembering

- 93 MiB of user RAM free after init with explicit VitaGL pools (D-027).
  The naive `vglInit()` leaves 15 MiB and starves the app.
- `import renpy` costs **8.3 s** on device at stock clocks. Bytecode removes
  the compile cost but not the module-body cost. This is the main startup
  risk. No CPU clock is set by the app; 444 MHz would be ~25 % faster but
  breaks benchmark comparability.
- `import renpy.script` costs ~1.93 s, mostly `hashlib`/`difflib`/`shutil`.
- `libshacccg.suprx` is present at `ur0:data/libshacccg.suprx` on the owner's
  console.

### Host-only (works, but not on the Vita yet)

- Game scanner / asset-prep CLI: Windows-build inventory, PE header
  classification, image memory estimates, cache manifest generation.
- `.rpa` reader: RPA-1/2/3, zlib+pickle index, XOR obfuscation, multi-segment
  entries — without unpickling. Synthetic fixtures only.
- Virtual filesystem: loose files + archive members, upstream lookup order,
  NFC folding. **Not ported to the Vita.**
- 585/585 official SDK `.rpyc` files parse and rebuild into inert object
  graphs.

### Not started / not yet exercised on device

Real games, file images, menus and controller input inside a game, screens
from `screens.rpy`, audio, save/load, rollback, movies, the game picker.

---

## 4. Repository map

```
app/                    Vita entry point, self-test phases, diagnostics UI
  app.c                 phase 1..13 wiring; run_*_phase() functions
  main.c, diagnostics.c
platform/vita/          filesystem, log, timer, memory queries, error screen
renderer/               renderer.h (backend-neutral interface)
renderer/vitagl/        the only place VitaGL is called
runtime/python/         pyhost.c/.h — embeds CPython; renpy_check.py — the
                        whitelist + structural checks, shipped as data
runtime/renpy/rpyc/     bounded C .rpyc container reader (RPYC_ERR_* codes)
assets/                 stb_image, asset loader
tools/                  host-only Python: asset_prep, rpa, rpyc, vfs,
                        gen_real_rpyc_fixture.py, pack_renpy_zip.py, ...
tests/host/             257 tests, no VitaSDK needed
tests/device/           cross-build scripts for CPython, Cython modules,
                        probes
tests/fixtures/         synthetic game sources (script.rpy)
assets/generated/       committed fixtures incl. fixture_game.rpyc
docs/                   see §11 — TEST_REPORT.md is the evidence ledger
```

Tracked files: 143. Commits: 41.

### How a self-test phase is added

1. Add the C entry point in `app/app.c` (`run_<name>_phase()`), log
   `game: phase N ...` lines and a final `RESULT: PASS|FAIL`.
2. If Python is involved, add the function to `runtime/python/renpy_check.py`
   and a wrapper in `pyhost.c`; the C side logs and decides PASS/FAIL.
3. Wire it into the summary line and the exit status at the end of `app.c`.
4. Add the phase to `docs/DEVICE_TEST_RUNBOOK.md` with the exact expected
   log lines.
5. Add host tests that run the same Python source.
6. Build the VPK, copy it to the desktop, and ask the owner for one run.

---

## 5. Environment and build

Host: WSL2 Ubuntu. `VITASDK=/usr/local/vitasdk`, `arm-vita-eabi-gcc` 15.2.0,
CMake 4.2.3, VitaSDK 2026.08.1-1, VitaGL
`e119b3ec158067725659a25b650ebb8f537d1e8f` built with
`LOG_ERRORS=1 HAVE_PROFILING=1`.

### Critical: the CPython cross-build is outside the repo

`$HOME/APP_DEV/Vita/build-cpython/` (≈400 MB) is **not in git** and is
required for every Vita build. If it is missing, recreate it:

```bash
export VITASDK=/usr/local/vitasdk
export PATH="$VITASDK/bin:$PATH"
B=$HOME/APP_DEV/Vita/build-cpython

tests/device/cpython_probe/build_cpython.sh          # CPython 3.12.8, host+cross
                                                     # also builds cyvenv and
                                                     # python312.zip

CPYTHON_BUILD=$B/cross \
RENPY_SRC=$B/renpy-src \
CYTHON=$B/cyvenv/bin/cython \
  tests/device/renpy_modules/build_renpy_modules.sh  # cslots.o, astsupport.o

python3 tools/pack_renpy_zip.py                      # renpy.zip with .pyc

# since 2026-11-21: the complete native layer (replaces build_renpy_modules.sh)
CPYTHON_BUILD=$B tests/device/renpy_native/build_renpy_native.sh
```

One-time dependencies for the native layer (vdpm packages, fribidi,
Cython 3.2.4 venv) are in `docs/NATIVE_BUILD.md`.

Contents that matter:

| Path | Purpose |
|---|---|
| `cross/libpython3.12.a` | static interpreter |
| `cross/Modules/...` | libmpdec, HACL SHA2, libexpat (must stay non-PIC, D-024) |
| `cython-probe-build/pydict.o` | `renpy.pydict` |
| `renpy-modules/{cslots,astsupport}.o` | superseded by `renpy-native/` (kept for the old probes) |
| `renpy-native/librenpy_native.a`, `renpy_native_inittab.c` | all 60 upstream native modules |
| `cyvenv-3.2.4/` | Cython pinned to upstream `uv.lock` |
| `wheels/` | sha256-checked `six`/`ecdsa` wheels |
| `deps/fribidi-1.0.16/` | fribidi source (installed into `$VITASDK`) |
| `python312.zip` | stdlib |
| `renpy.zip` | upstream package + 3.12 `.pyc` |
| `host-python/bin/python3.12` | pinned 3.12.8 for bytecode and fixtures |
| `host-modules/*.so` | host builds of pydict/cslots/astsupport/lexersupport |
| `renpy-src/` | pinned upstream source |

`host-modules/lexersupport.so` exists only for host-side `.rpy` parsing (the
fixture generator). It is never shipped.

### Commands

```bash
# Host tests — must pass without VitaSDK
RENPY_VITA_BUILD=$HOME/APP_DEV/Vita/build-cpython \
PYTHONPATH="$PWD" python3 -m unittest discover -s tests/host -p "test_*.py"
# expected: Ran 287 tests, OK (skipped=1)

# Vita build
cmake --build build-vita --parallel
# output: build-vita/RenPyVita.vpk

# Regenerate the committed fixtures (only when the fixture source changes)
RENPY_VITA_BUILD=$HOME/APP_DEV/Vita/build-cpython \
  $HOME/APP_DEV/Vita/build-cpython/host-python/bin/python3.12 \
  tools/gen_real_rpyc_fixture.py
```

Current VPK: **20,475,622 bytes**, sha256
`062e3a6b07fda7b57f7e947738c92ca481741e754f064439c8a98958300fa433`.
Copied to `/mnt/c/Users/<you>/Desktop/RenPy-Vita-Probes/RenPyVita-phase14b.vpk`.

The host twin (`docs/NATIVE_BUILD.md`) runs the same engine on the PC:
use it before every device run.

---

## 6. The device loop

1. Build the VPK and copy it to the Windows desktop path above.
2. Ask the owner to delete `ux0:data/RenPy-Vita/log.txt` and `startup.log`,
   install, and launch once. **The app exits by itself** (~40 s).
   `Select` aborts to manual control, `Start` exits early — neither is needed.
3. The owner returns `log.txt`. Archive it as `docs/logs/YYYY-MM-DD/<name>-log.txt`
   **unmodified**.
4. Write the result into `docs/TEST_REPORT.md` as a new §7xx section with the
   VPK size, sha256, run date, the relevant log excerpt, and an explicit
   "what this does not prove" paragraph.
5. Commit the log and the docs, separately from the code if the code was
   already committed.

Never mark a row `tested on Vita` in `docs/feature_matrix.md` before step 4.

---

## 7. Hard-won knowledge — do not relearn these

These are all in `docs/DECISIONS.md` with reasoning; this is the short list of
things that will bite you.

**Linker / packaging**
- `-Wl,-q` is mandatory; without it the app crashes *before* `main()` and
  you get a core dump with no useful stack. Guards exist in CMake.
- libmpdec/libexpat must be non-PIC. Never run `vita-elf-create -s` before
  the `.sce.rel` guard (D-024).

**VitaGL**
- `vglInit()`'s return value is **"resolution was clamped"**, not success.
  Verify by observable effect (D-025).
- GL errors are **queued**. Drain `glGetError()` before trusting any status
  check, and log the error name (D-026). `glPixelStorei(GL_UNPACK_ALIGNMENT)`
  is unsupported and was silently failing every texture upload.
- Size the pools explicitly with `vglInitWithCustomSizes` (D-027): legacy 1,
  ram 12, CDRAM 96, phycont 2, cdlg 1 MiB, MSAA 4X. Default `vglInit`
  leaves 15 MiB; explicit pools leave 93 MiB.

- VitaGL renderbuffers are depth/stencil only and it has no pixel-unpack
  buffers; `glTexImage2D` ignores `GL_UNPACK_ROW_LENGTH`. Ren'Py needs all
  three, so the SDL GL bridge emulates them (`renderer/vitagl/sdl_gl_bridge.c`,
  `gl_unpack_emul.c`; D-037 addenda). New GL gaps go there, with a host
  stub-GL test, not into Ren'Py or VitaGL.
- `vgl_log` goes to `sceClibPrintf`, not our log: VitaGL errors are invisible
  on device. Read the pinned VitaGL source (clone it) instead of guessing.

**Threads / libraries on device**
- pthread-embedded: a 0 attr stack size becomes 4 KiB, the default is
  32 KiB. CPython is patched to 1 MiB thread stacks.
- `pthread_condattr_setclock(CLOCK_MONOTONIC)` is accepted and ignored;
  timed waits use the realtime clock. CPython is patched not to ask for the
  monotonic clock (otherwise every timed wait returns immediately).
- The Vita scheduler does not time-slice equal-priority threads.
- `faulthandler.dump_traceback_later` crashes the Vita (reads frames without
  the GIL). Use the launcher's stack watchdog instead.
- vdpm HarfBuzz 14.5.0 self-deadlocks freeing stream-backed fonts (every
  Ren'Py font). We link our own patched build from
  `tests/device/renpy_native/build_harfbuzz.sh`; never relink the SDK's.
- Core dumps: `tools/vita_core/thread_stack.py` with a Python-3 port of
  xyzz/vita-parse-core; ELF address = 0x81000000 + module offset.

**Python on device**
- `config.site_import = 0` (`-S`), then re-assert `sys.path` and clear
  `sys.path_importer_cache` after init. Otherwise `site.main()` rewrites
  `app0:/x.zip` to `app0:/app0:/x.zip` because cwd is `app0:` and
  `posixpath.isabs("app0:/x")` is **False** (D-029). Never "fix" device paths
  by prefixing `/`.
- Error loggers must not import anything — they may run when imports are
  already broken.
- Import order is `renpy.object` → `renpy.ast` → `renpy.script`. `renpy.ast`
  fails without `renpy.object` in `sys.modules`.
- The device has `_files` on `zipimporter` (3.12.8); host Python 3.14 does
  not. Don't rely on it in shared code.
- Builtin on the cross-build: `_md5`, `_sha1`, `_sha2`, `_sha3`, `_blake2`,
  `zlib`, `_struct`, `_json`, `_bisect`, `_heapq`. **No `_hashlib`/OpenSSL.**
- `renpy_check.py` is executed as **data** in a private namespace and is not
  on `sys.path`. Keep it that way.

**Memory / verification**
- Verify memory by comparing bytes, not aggregates. An XOR checksum of a
  buffer that was never written passes trivially (D-028).

**Fixtures**
- `assets/generated/fixture_game.rpyc` is produced by the *real* parser via
  `tools/gen_real_rpyc_fixture.py`, and is byte-reproducible because
  `time.time()` is pinned during name assignment. If you regenerate it, the
  committed hash changes — update `docs/TEST_REPORT.md` §7ac and the
  `test_real_fixture.py` expectations only after checking the tree is
  unchanged.
- Slot 2 = after static transforms (`TranslateSay`), slot 1 = raw (`Say`).
  The engine prefers slot 2.

---

## 8. The display bridge — DECIDED: option A (D-033)

Upstream `renpy.display` / `renpy.gl2` / `renpy.pygame` run unmodified on
SDL2, with VitaGL providing the GL context. Proven by public prior art
(D-033). Option B (our own display layer) is rejected.

What is still open is *how SDL2 gets a GL context* (the vdpm SDL2 has none):

- **(A1)** build an SDL2 with a VitaGL video backend (Northfear's fork is the
  prior-art choice, pinned at an old commit there), or
- **(A2)** keep the stock vdpm SDL2 for events/audio/input and provide the
  ~15 `SDL_GL_*` entry points Ren'Py uses (`renpy/pygame/display.pyx`,
  `renpy/uguu/gl.pyx`) as a small shim over VitaGL (`vglGetProcAddress`
  exists), keeping our pinned VitaGL and explicit pools (D-027).

**Chosen: A2 (D-037)**, `renderer/vitagl/sdl_gl_bridge.c`.

## 9. Next milestones (re-planned 2026-11-21)

| # | Milestone | Testable outcome |
|---|---|---|
| ~~16~~ | Ship `renpy/common` (`.rpy` → precompiled `.rpyc`, fonts, images) | **done** (§7ak) |
| ~~17~~ | **Boot a game**: upstream start-up on a fixture game on `ux0:` | **done** (§7aq) |
| 18 | Launcher: pick a game folder under `ux0:data/RenPy-Vita/games/`, run it | any user-copied Windows build starts |
| 19 | Performance: 444 MHz clocks during games, heap sizing (newlib default is 128 MiB), import-time reduction | measured startup and frame time |

The old milestones 14 ("load .rpyc through our VFS") and 15 ("start
`renpy.game.context` headless") are dropped: once the engine boots, upstream's
own `renpy.loader` handles loose files and `.rpa`, and the engine drives its
own context. Our host VFS/RPA tools remain useful for the asset-prep cache.

**Done (2026-11-21):** a *host twin* - the same 60 modules built for
Linux x86-64 against host SDL2/FFmpeg/harfbuzz/fribidi dev packages, run
with `SDL_VIDEODRIVER=dummy`. It finds Python-level boot problems in seconds
instead of one device run each. Needs `sudo apt install libsdl2-dev
libsdl2-image-dev libavformat-dev libavcodec-dev libswscale-dev
libswresample-dev libharfbuzz-dev libfreetype-dev libfribidi-dev` from the
owner.

## 10. Working conventions

- One milestone per commit series. Small, buildable, testable.
- Host tests first, device run second, docs third, commit each separately.
- Update `docs/feature_matrix.md` honestly: `prototype` is not `implemented`,
  `implemented` is not `tested on Vita`.
- When a device run fails, find the root cause before changing code. Every
  failure so far has had a single identifiable cause; guess-fixing has cost
  more time than it saved.
- If you cannot verify something, say exactly what failed and paste the log.
  Never write "tested on Vita" for a host or Vita3K run.
- Ask the owner only when a decision genuinely blocks progress. Otherwise
  choose a reversible, documented default and record it in `docs/DECISIONS.md`.
- `/tmp` is tmpfs and gets wiped. Keep build artefacts under
  `$HOME/APP_DEV/Vita/build-cpython/`.

---

**Compatibility audit (2026-11-21):** `docs/COMPAT_AUDIT.md` lists every
GL/SDL call Ren'Py makes and its VitaGL / Vita SDL status. Check it before
debugging a new device failure; update it when a device run settles an item.

## 11. Where to read more

| File | What it is |
|---|---|
| `CLAUDE.md` | the standing rules (same content as `AGENTS.md`) |
| `docs/TEST_REPORT.md` | **the evidence ledger.** Every claim traces to a section here. Start at §7ab/§7ac for current state. |
| `docs/DECISIONS.md` | D-001 … D-032 with reasoning. Read before changing anything structural. |
| `docs/UPSTREAM_BASELINE.md` | pinned versions, commits, checksums |
| `docs/UPSTREAM_AUDIT.md` | how the real engine loads scripts, what needs shimming |
| `docs/feature_matrix.md` | per-feature status |
| `docs/DEVICE_TEST_RUNBOOK.md` | phases, expected log lines, run procedure |
| `docs/EXECUTION_STRATEGY.md` | interpreter strategy and fallback ladder |
| `docs/architecture.md` | module boundaries |
| `docs/VFS.md`, `docs/RPA_FORMAT.md`, `docs/RPYC_VALIDATION.md` | the host readers |
| `docs/benchmarks/renderer-baseline.md` | hardware numbers |
| `docs/logs/` | raw owner-supplied logs, never edited |

---

## 12. Immediate next action

Phase 16 passed on hardware (§7aq). Next, in order, unless the owner says
otherwise:

1. **Milestone 18, game picker.** Built from the owner's mockup
   (`docs/design/picker-mockup.jpg`, D-040): `app/picker.c` (device loop),
   `app/picker_view.c` (layout/draw/input through a 3-call backend),
   `ui_canvas.c` + `ui_font.c` (CPU-drawn shapes/text, Montserrat), 
   `exe_icon.c` (icons from Game.exe), `playtime.c`. Self-tests now sit
   behind Options > Run diagnostics. Preview any layout change on the PC:
   `PICKER_PREVIEW_DIR=<dir> python3 -m unittest tests.host.test_picker`
   writes the rendered PNGs. **First device run §7at: works, ~2 s lag fixed (fonts in RAM); re-run pending §7au.** Trap: the Vita FreeType reads font files per glyph through stdio - always use memory faces.
2. A second fixture covering what §7aq did not: file images (PNG with
   alpha, JPEG), a `menu` with controller input, a `Character` name,
   music. Same one-VPK/one-log loop.
3. Milestone 19, start-up time: script load 26 s on device vs 0.6 s on the
   host twin; the fixture dir is recreated every run, so the bytecode cache
   is lost; I/O shows up in stacks (`sceIoLseek32`).

Note D-038: never call `renpy.import_all()` before `bootstrap()` in the same
process (phases 14/15 only in `RENPYVITA_ENGINE_PHASES` builds).
