# Plan: Ren'Py 7 games on RenPy-Vita

**Status:** proposed 2026-11-27, awaiting the owner's approval. Nothing here is
implemented yet. When approved, the decisions below are recorded as D-068 in
`docs/DECISIONS.md` and the phases are tracked in `docs/TEST_REPORT.md`.

**Owner's request (2026-11-27):** many popular games use Ren'Py 7, so the app should support Ren'Py 7 as well as 8; Ren'Py 6 may follow later but is not a priority.

**Also requested:** "(Recommended)" next to the half-size choice of the
launcher's image-size option, shipped with the first VPK built under this plan.

---

## 1. Facts this plan rests on (checked 2026-11-27)

| Fact | Source |
|---|---|
| The last Ren'Py 7 release is **7.8.7**, released with 8.3.7. No 7.x follows 8.3. | renpy.org changelog: release headings "8.3.7 / 7.8.7" ... "8.0 / 7.5"; none after |
| Since 7.5/8.0 there is **one source tree** for both lines. Run under Python 2 it reports 7.x; under Python 3, 8.x. | `renpy/versions.py` at tag `8.3.7.25031702`: `Version("fix", 3, "8.3.7", ...)` and `Version("fix", 2, "7.8.7", "Straight on Till Morning")` |
| No `7.8.x` tags exist; the 7.8.7 source is tag **`8.3.7.25031702`** of renpy/renpy (`982f4ea9`). | `git ls-remote --tags` of renpy/renpy |
| `pygame_sdl2` is a **separate** repository for that tree: tag `renpy-8.3.7.25031702` (`ad7f0f5e`). In our pinned 8.5.3 it is inside Ren'Py (`renpy/pygame/`). | `git ls-remote` of renpy/pygame_sdl2; 8.3.7 tree has no `renpy/pygame` |
| Upstream builds 7.8.7 with **CPython 2.7.18**, **Cython 0.29.32**, and these Python 2 packages: `future 0.18.3`, `six 1.12.0`, `rsa 3.4.2`, `ecdsa 0.18.0`, `typing 3.10.0.0` (pefile is for builds only). | renpy-build tag `renpy-8.3.7.25031702` (`1c408bcb`): `tasks/python2.py`, `requirements.txt` |
| Games made before 7.4.5 get `config.gl2 = False`, but Ren'Py still **tries the gl2 renderers first** (`renderers = gl2_renderers + renderers`). The legacy renderer (`renpy/gl`) is only a fallback, so our gl2/VitaGL work applies. | `renpy/common/00compat.rpy` and `renpy/display/core.py` at `8.3.7.25031702` |
| Python 2.7 has run on the Vita before: SonicMastr/renpy-vita (MIT) and cpython-vita (2.7.18 branch). That port used SDL2's PVR_PSP2 GLES driver (not VitaGL), had no video, and is a per-game installer. Its README lists long loads, memory trouble and a crash on quit. | github.com/SonicMastr/renpy-vita, github.com/SonicMastr/cpython-vita |
| `sceAppMgrLoadExec(path, argv, opt)` is in the SDK's user stubs: "SELF file must be located in app0: partition". | `$VITASDK/arm-vita-eabi/include/psp2/appmgr.h:330`, `libSceAppMgr_stub.a` |

What we already have and can reuse: VitaGL with patches 0001-0003, the SDL GL
bridge, FFmpeg 9.0.2 with hardware H.264 (`h264_vita`), the heap, I/O and
freeze diagnostics, the picker, the movie and deep-file caches, the
build-script patterns (`build_cpython.sh`, `build_renpy_native.sh`), and the
host twin approach.

The owner's Ren'Py 7 games on the Vita: Echo 1.01 (7.2.2, 49 `.rpyc` + 48
`.rpy`) and Summertime Saga 0.20.16 (7.3.5, 5 `.rpa`); PC copies of both are
in `RenPy-Vita-Probes/games/` for the host twin. (Corrected 2026-11-28,
TEST_REPORT §7co: Twofold 1.0, listed here first as 7.5.3, is Ren'Py 8.0.3
on Python 3.9 and runs on the Ren'Py 8 side.)

## 2. Decisions (proposed as D-068)

### 2.1 Run Ren'Py 7 games on the real Ren'Py 7.8.7 engine under Python 2.7.18

Ren'Py 7 games contain Python 2 code: `print` statements, `unicode()`,
`dict.iteritems()`, integer `/`, and `except E, e` in `.rpy` python blocks,
inside `.rpyc` files and `.rpa` archives. Ren'Py 8 is Python 3 only and
upstream expects games to be ported. Translating game code would break CLAUDE.md
rule 1 (no reimplementing Ren'Py) and make results unpredictable.

7.8.7 is the newest 7.x. Ren'Py runs older games on newer engines through
`config.script_version` and `00compat.rpy`, which goes back to the 6.x
series. So one pinned engine covers 7.0-7.8 games, as the one 8.5.3 engine
covers 8.0-8.5. The game's own bundled `renpy/` copy is not used, as with 8.x:
our native modules must match the Python package exactly.

Rejected alternatives:

- **Running 7.x games on our Ren'Py 8.5.3.** Fails on Python 2 code.
- **The game's own `renpy/` with our native modules.** Cython modules are
  specific to their Ren'Py version.
- **Adopting renpy-vita.** It uses a different GPU path, has no video, and an
  unknown 7.x version. We may borrow its Python 2.7 lessons (license
  permitting), not its code.

### 2.2 A second executable for the Ren'Py 7 engine

Python 2.7 and 3.12 cannot be linked into one binary: both static libraries
define `Py_Initialize`, `PyObject_*` and so on. Even if symbol renaming made
it possible, both engines would always occupy RAM (about 15-20 MB of code
and data) that 1080p games need.

- `eboot.bin` stays as it is: the picker plus the Python 3.12 / Ren'Py 8.5.3
  runtime, unchanged for 8.x games.
- **`renpy7.bin`**, a new SELF in the same VPK, holds Python 2.7.18 and Ren'Py
  7.8.7. It links the same platform, renderer, FFmpeg and diagnostics code
  through a shared CMake library.
- For a Ren'Py 7 game, the picker calls
  `sceAppMgrLoadExec("app0:/renpy7.bin", {game folder, options})`. When the game
  quits, `renpy7.bin` calls `sceAppMgrLoadExec("app0:/eboot.bin",
  {"--return", folder})`, and the picker reopens on that game.
- One log: `renpy7.bin` appends to `ux0:data/RenPy-Vita/log.txt` and does not
  rotate it, so a session is still one file.

### 2.3 One launcher script for both Pythons

`runtime/python/vita_launcher.py` (2,178 lines) runs inside the game's
interpreter. It becomes Python 2.7 and 3 compatible: there are four
f-strings, `time.monotonic` (14 uses), one `threading.main_thread` use,
`bytes`/`str` handling, and an optional fallback for missing modules.
Each engine hook is checked against the 8.3.7 tree. These are the code blocks
compiled into Ren'Py modules: `TOLERANT_WALKDIR`, `DEEP_LOADER`,
`FONTGROUP_RANGES`, `IMAGE_HALF` (a copy of upstream `Cache.get`), `MOVIE_SCALE`,
`MOVIE_STATS` and `PRESPLASH_THROTTLE`, plus the overlay. Where 8.3.7 differs,
a second variant is kept, selected by `renpy.version_tuple`. The host tests
that compare copied functions with upstream run against both pinned trees.

The C host becomes `pyhost2.c`: the Python 2 API (`Py_SetPythonHome`,
`Py_InitModule`) and the same `_renpyvita` functions (log, heartbeat,
keyboard, video_stats, frame_age).

### 2.4 Native patches per engine

Our Ren'Py patches 0001-0008 target 8.5.3 files. They get a second series,
`runtime/renpy/native_patches_7/`, regenerated with `diff -u` against the
8.3.7 tree. Same purposes, different file paths: `pygame_sdl2` is separate,
and `gl2texture.pyx` and `render.pyx` differ. Each patch must pass `patch
--dry-run`. The audio-mixer crash (0006) is in the 8.3.7 tree too. FFmpeg,
VitaGL and x264 stay shared. `ffmedia.c` from 8.3.7 is checked against
FFmpeg 9.0.2's API and patched where needed.

## 3. Phases

Each phase ends buildable, with host tests and docs. Device runs are
collapsed to the minimum (rule: one VPK, one launch, one log). Most iteration
happens on a **Python 2 host twin**: the same 7.8.7 engine and native
modules built for the PC, as for 8.x.

### R7-0. Pin and audit (no device run)

- Fetch and checksum, into `build-cpython/`, never into the repo:
  - Ren'Py `8.3.7.25031702`;
  - pygame_sdl2 `renpy-8.3.7.25031702`;
  - renpy-build `renpy-8.3.7.25031702` (reference only, never run: CLAUDE.md);
  - Python-2.7.18.tgz;
  - Cython 0.29.32 and the Python 2 packages above (wheels or sdists,
    sha256-checked).
- `docs/UPSTREAM_BASELINE.md`: the 7.x pins.
- `docs/UPSTREAM_AUDIT.md`, a new section: the native module list from 8.3.7's
  `setup.py` and pygame_sdl2's, compared with 8.5.3's 60. Also every file that
  one of our patches or launcher hooks touches, with its 8.3.7 counterpart and
  whether it changed.
- License notes: PSF for Python 2.7, MIT for Ren'Py and pygame_sdl2, and any
  borrowed Vita patch.
- **Exit:** the audit names every porting task below with its file list.

### R7-1. Python 2.7.18 on the Vita, and the second executable

- `tests/device/cpython_probe/build_cpython2.sh`: a host Python 2.7.18 (also
  used for the host twin, bytecode and Cython) and a static Vita cross-build
  with threads on.
- Port our CPython 3.12 patches where the same problem exists in 2.7:
  - 1 MiB thread stacks (the 4 KiB pthread-embedded default);
  - the `pthread_condattr_setclock` trap;
  - missing posix functions, sockets and subprocess;
  - `-Wl,-q` and non-PIC helper libraries (D-024);
  - a UTF-8 filesystem encoding.

  Python 2's timed lock waits poll with sleeps in Python code
  (`threading.Condition.wait`), so they are measured, not assumed.
- `python27.zip` stdlib with the packages above, as bytecode.
- `renpy7.bin`: a minimal SELF in the VPK. It starts Python 2 and runs a
  self-test: threads start and join, Condition.wait timing, an 8 MiB
  allocation checked byte for byte, zlib, hashlib without OpenSSL, unicode
  paths. Then it returns to the picker through `sceAppMgrLoadExec`.
- The picker gets a diagnostics entry that launches it. The
  "(Recommended)" label goes into this VPK.
- **Device run A:** the picker launches `renpy7.bin`, the self-test passes, and
  the picker comes back with the log intact.
- **Exit:** LoadExec in both directions and Python 2 threads verified on the
  device.

### R7-2. The Ren'Py 7 native layer

- Cython 0.29.32 in a Python 2 venv. `build_renpy7_native.sh` builds
  pygame_sdl2 (`PYGAME_SDL2_STATIC=1`) and every module of the 8.3.7 tree
  (`RENPY_STATIC`), driven by upstream's own `setup.py` as for 8.x (D-034),
  into `librenpy7_native.a`.
- `native_patches_7/`: 0001 (libhydrogen RNG), 0002, 0003-0005 and 0007 (GL2
  texture paths), 0006 (mixer lock) and 0008 (half-size canvas). Also the SDL GL
  bridge wraps for pygame_sdl2's GL calls, and the ffmedia / FFmpeg 9.0.2 API
  fixes.
- Host twin for Python 2: the same modules for x86-64, plus a `run_engine_import`
  check (`renpy.import_all()` completes, every module imports).
- Host tests: the patch series applies to the 8.3.7 tree, and the existing patch
  tests (mixer race with AddressSanitizer, premultiply bytes, canvas) also run
  against the 7.x build.
- **Exit:** every 7.x native module builds for the Vita and imports on the host
  twin.

### R7-3. Engine data and booting a game

- `renpy7.zip`: the 8.3.7 tree's pure-Python package plus our overlays, as
  Python 2 bytecode. `renpy/common` compiled to `.rpyc` by the 7.8.7 compiler,
  plus fonts.
- `renpy7.bin` runs upstream start-up on the boot fixture (scene, dialogue,
  dissolve) through `pyhost2.c` and the launcher's `boot_game`.
- `tests/fixtures/boot_game` compiled by 7.8.7 for a `.rpyc`-only variant.
- On the host twin: the fixture, then Echo (7.2.2, PC copy) played for a
  few screens. (Twofold, first named here, is Ren'Py 8.0.3: TEST_REPORT
  §7co.)
- **Device run B:** the boot fixture and Echo on `renpy7.bin`, launched
  from the picker (Options test entry; Cross on Echo, "Try it").
- **Exit:** a real Ren'Py 7 game reaches its main menu and plays on the
  device.

### R7-4. Feature parity in the launcher

- `vita_launcher.py` compatible with Python 2 and 3, the hook variants for
  8.3.7, and host tests run under both host Pythons.
- Enabled for 7.x games:
  - controller map and Select overlay;
  - system keyboard for text input;
  - half-size images and canvases (D-063, D-067);
  - converted movies and hardware H.264 with the YUV self-test;
  - deep-file cache;
  - presplash throttle;
  - FontGroup ranges;
  - freeze watch;
  - image-cache sizing, 444 MHz clocks, and the VitaGL pool sizes.
- Python 2's GIL (100-tick check interval, a known multicore weakness) is
  measured against the 8.x numbers on the same fixture: frame times and
  freeze stacks. It gets tuned only from evidence.
- **Exit:** host twin plays the fixtures with every hook active. No device run
  of its own; it goes with R7-5.

### R7-5. The picker launches Ren'Py 7 games

- `game_library.c`: Python 2 / engine 7.x games become playable on the 7.8.7
  engine, with the reason line "made with Ren'Py 7.x: runs on this app's
  Ren'Py 7.8.7". Newer-than-7.8 Python 2 versions are flagged.
- Ren'Py 6.x games stay "not supported yet" (§4).
- Launching hands off through LoadExec, and the game's exit returns to the
  picker on its entry. Options (images, movies, deep files) apply to 7.x games.
- **Device run C:** Echo and Summertime Saga, each launched from the picker
  and played for a while (Twofold, Ren'Py 8.0.3, on the Ren'Py 8 side).
  Summertime Saga turned out too large for the Vita's memory under Ren'Py 7
  (about 541 MB of Python objects at 32-bit sizes, TEST_REPORT §7cq); it
  stays as a "too large" case for the picker to recognise, and another
  7.x game takes its place in run C.
- **Exit:** the games start, show images, play audio, save and load, and
  return to the picker. `docs/feature_matrix.md` gets a Ren'Py 7 column.

### R7-6. Hardening (as device runs show)

Start-up time, memory high-water and long sessions in the biggest game
(Summertime Saga has 5 archives, 1.18 GB), rollback, movies in 7.x games,
and Python 2 performance hot spots found by the freeze watch.

## 4. Ren'Py 6 later (not in this plan)

The 7.8.7 engine keeps compatibility code for 6.x scripts (`00compat.rpy`
version checks go back to the 6.x series), so many 6.99 games may run on it
unchanged. After R7-5, a 6.99 game can be tried behind an "experimental"
label without new native work. Games older than 6.99 (pygame 1.x era) are a
separate question.

## 5. Risks and how each is checked

| Risk | Check |
|---|---|
| Python 2.7 on newlib / pthread-embedded: threads, timed waits, signals | R7-1 self-test on the device before any Ren'Py work; prior art shows it can be done |
| `sceAppMgrLoadExec` argv or return-path quirks | R7-1, device run A, first thing tested |
| Python 2's GIL stalls on three cores | R7-4 measurements; the freeze watch names any stall |
| `ffmedia.c` of 8.3.7 against FFmpeg 9.0.2 | R7-2 compile, then the host twin's video fixture |
| Hooks that copy upstream functions drifting from 8.3.7 | Host tests against both pinned trees (they already fail on drift for 8.5.3) |
| VPK size: about +25 MB (second SELF ~20 MB, python27.zip, renpy7.zip) | Measured at R7-3; acceptable for a VPK |
| Python 2 is slower than 3.12 in Python-heavy code | Measured on the same fixtures; no claim before device numbers |
| A game relying on its own modified `renpy/` copy | Reported as unsupported with the reason, as for 8.x |

## 6. Cost to the owner

Three planned device runs (A, B, C), one VPK each, each with a short test
list. R7-6 adds runs only when a log asks for them. Optional: copying Echo and
Summertime Saga to `RenPy-Vita-Probes/games/` lets the host twin play them on
the PC before device run C.
