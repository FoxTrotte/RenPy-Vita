# Device test runbook — CPython / Cython probes

This is the Phase 4 execution gate. Two small Vita programs must run on a
device and report whether CPython 3.12 can initialise and import a statically
linked Ren'Py Cython module.

**Start with Part 0.** It is one install, one launch and one log, and it answers
most of the questions the other parts were built to answer separately.

The first Vita3K session (2026-11-09, v0.2.1 4278-295d4abf) passed the CPython
probe and imported `renpy.pydict` in the Cython probe, but the Cython probe's
own checks failed because of a driver bug (`Py_eval_input` used for
statements). The driver is fixed; its exact source now passes on the host.
The fixed VPK still needs a device run. See `docs/TEST_REPORT.md` §6.

Run the probes in this order:

1. **CPython probe** — proves `Py_InitializeFromConfig`, Python execution,
   two built-in C extensions and the allocator.
2. **Cython probe** — proves a real Ren'Py Cython module (`renpy.pydict`) can
   be registered and imported.

If probe 1 fails, probe 2's result is not meaningful; fix probe 1 first.

---

## Part 0 — the single self-test app

`RenPyVita-diagnostics.vpk` (`RPVT00001`) replaces the renderer VPK and runs
everything that does not have to be linked differently:

- C constructors (`S1`/`S2`), `main()` reached (`S3`);
- rebase detector (`S0`), `__init_array` bounds (`S5`);
- module segments (`S6`), firmware (`S7`), memory pools (`S8`);
- VitaGL init, four texture uploads, alpha blending;
- a 1/10/30/60/100-layer benchmark plus opaque/large-texture/animated variants;
- a summary table;
- phase 9: CPython 3.12 initialises in-process, imports `renpy.pydict`,
  verifies an 8 MiB allocation;
- phase 10: the `.rpyc` container reader parses a fixture and must reject a
  corrupt one;
- phase 11: the real upstream `renpy` package imports from `renpy.zip`,
  `renpy.ast.Say`/`Menu` load, and a whitelisted unpickler must refuse an
  `os.system` payload;
- phase 12: upstream `renpy.script` parses whole `.rpyc` containers and loads
  the script slot through a whitelisted subclass of
  `renpy.compat.pickle.Unpickler`; the hostile container must be refused;
- phase 13: a `.rpyc` compiled by the pinned upstream parser itself is read
  with the bounded C reader; slots 2 and 1 must both describe the fixture
  (`TranslateSay` vs `Say`), and a 2 MiB decompression bomb must be rejected
  at a 1 MiB cap.
- phase 14: upstream `renpy.import_all()` imports the whole engine and
  creates the `store`, then every upstream native module (60, from upstream
  `setup.py`) is confirmed loaded. Expected: `engine: renpy.import_all(): ok`,
  `engine: native modules: 60/60 loaded`, `engine: phase 14 RESULT: PASS`.
  Every failure is logged as `engine: FAIL ...`. See TEST_REPORT §7ad/§7ae.
- phase 15: Ren'Py's display layer opens a GL window through the SDL GL
  bridge (VitaGL), resolves its GL functions, shows **red, green, blue
  full-screen frames for about half a second each** (watch the screen), and
  compiles upstream's built-in shaders. Expected:
  `gl: uguu: ... missing 0`, `gl: shaders: 12/12 compiled`,
  `gl: phase 15 RESULT: PASS`. See TEST_REPORT §7af.
- phase 16 (default builds; replaces 14/15 in the same launch, D-038): a
  synthetic game boots with upstream start-up. **On screen:** blue
  background, an orange "RenPy-Vita" card fading in, one line of dialogue
  for 3 s, then the app exits. Expected: `boot: mark: BOOT-FIXTURE: dialogue
  shown`, `boot: phase 16 RESULT: PASS`; Ren'Py's own log.txt follows the
  `boot: ---- log.txt` line. See TEST_REPORT §7ag.

Phases 9 and 11 log `renpy.__file__`. It must end in `.pyc`:
the zip ships precompiled bytecode beside the source, and that line is the
only observable proof the bytecode is being used rather than the `.py`.

Then it exits by itself (~40 s).

One log: `ux0:data/RenPy-Vita/log.txt`. `Select` aborts into manual control,
`Start` exits early; neither is needed.

Delete `log.txt` and `startup.log` before launching — see the stale-log hazard
below. Then copy `log.txt` back.

The two genuine link-mode experiments (`stage_small_noq`, `stage_big`) cannot be
folded in: their whole point is that they are linked differently, so no single
binary can stand in for them. They are now only needed if Part 0 fails.

---

## Artifacts

| File | Purpose | Title ID |
|---|---|---|
| `RenPyVita-diagnostics.vpk` | **start here**: self-test app, one log, auto-exit | `RPVT00001` |
| `cpython_probe_RPVT00002.vpk` | CPython 3.12 embedding probe, **rebuilt 2026-11-17** with 152,473 relocations | `RPVT00002` |
| `cython_probe_RPVT00003.vpk` | `renpy.pydict` Cython module probe, **rebuilt 2026-11-17** with 154,016 relocations | `RPVT00003` |
| `stage_small_RPVT00006.vpk` | stage probe, official link flags | `RPVT00006` |
| `stage_small_noq_RPVT00004.vpk` | stage probe, the probes' old link flags | `RPVT00004` |
| `stage_big_RPVT00007.vpk` | stage probe, 5.5 MB image, official flags | `RPVT00007` |
| `superseded/RenPyVita-renderer.vpk` | the previous renderer spike; superseded by the self-test app | `RPVT00001` |
| `superseded/*.vpk` | the crashing 2026-11-15 probes and their `-na` repacks; kept for reference only | — |

The diagnostics VPK already contains `python312.zip` and `renpy.zip` at
`app0:/`, so no manual file copy is required. If you install a bare `.self` instead, copy
`python312.zip` to `ux0:data/RenPy-Vita/python312.zip`.

On this machine the copies for Windows live at:

```text
C:\Users\<you>\Desktop\RenPy-Vita-Probes\
```

Rebuild them any time (see the end of this document).

---

## Part A — Vita3K (Windows)

Vita3K is a functional smoke test only. A Vita3K pass does **not** prove the
probe runs on hardware, and a Vita3K failure does not prove it fails on
hardware. Label results accordingly.

Prerequisite: Vita3K must already have PS Vita firmware installed (Vita3K asks
for it on first launch). If the emulator cannot boot any title, fix that before
running these probes.

### A1. Install

1. Open Vita3K.
2. **File → Install .vpk**, choose
   `C:\Users\<you>\Desktop\RenPy-Vita-Probes\cpython_probe.vpk`.
3. Accept the default install location (`ux0:app/RPVT00002`).
4. Repeat for `cython_probe.vpk` (`RPVT00003`).

If drag-and-drop install works in your Vita3K version, that is equivalent.

### A2. Launch and capture

1. In the Vita3K app list, select **RenPy-Vita CPython Probe** and launch.
2. Watch the Vita3K **Log** window (or `Vita3K.log`). The probe also prints to
   stdout, so the lines appear there even before the log file is read.
3. Wait for the process to exit. It exits by itself after `PASS`/`FAIL`.
4. Repeat for **RenPy-Vita Cython Probe**.

### A3. Read the probe log

The probe writes a file, which is more reliable than the emulator log. The
`ux0` data root depends on how Vita3K was installed:

- Portable Windows build: `<Vita3K folder>\ux0\data\RenPy-Vita\`
- Per-user Windows install: `%APPDATA%\Vita3K\ux0\data\RenPy-Vita\`
- Linux build: `~/.local/share/Vita3K/ux0/data/RenPy-Vita/`

Files:

- `cpython-probe.log`
- `cython-probe.log`

Vita3K's **File → Open ux0** menu (if present) takes you straight to the right
folder. The emulator also writes its own `Vita3K.log`, which is useful when the
probe crashes before it can write anything.

---

## Part B — Physical PS Vita

### B1. Prerequisites

- Hacked Vita running VitaShell (or equivalent).
- USB or FTP access from the PC.
- For the **renderer** VPK only: `libshacccg.suprx` must already be on the
  console. It is **not** bundled. The CPython/Cython probes do not use VitaGL
  and do not need it.

### B2. Copy and install

1. Connect the Vita by USB and open VitaShell.
2. Press **Select** to enable USB mass storage (or use FTP).
3. Copy `cpython_probe.vpk` and `cython_probe.vpk` to `ux0:` (any folder is
   fine, e.g. `ux0:/`).
4. On the Vita, in VitaShell, highlight `cpython_probe.vpk` and press **X** to
   install. Confirm.
5. Repeat for `cython_probe.vpk`.

The VPKs are self-contained: the stdlib is installed to
`ux0:app/RPVT00002/python312.zip` and `ux0:app/RPVT00003/python312.zip`.

LiveArea artwork must be an 8-bit indexed, non-interlaced PNG; anything else
aborts installation with `0x8010113D`. The bundled `icon0.png` meets that
requirement (128×128, colour type 3, 1,761 bytes). If you rebuild the VPKs,
run `python3 -m tools.vita_icon <src.png> assets/vita/sce_sys/icon0.png`
rather than dropping in a truecolour PNG.

### B3. Launch and read the log

1. Return to the LiveArea and launch **RenPy-Vita CPython Probe**.
2. The screen may stay black; the probe runs headless and exits on its own.
3. Open VitaShell and navigate to `ux0:data/RenPy-Vita/`.
4. Copy `cpython-probe.log` and `cython-probe.log` back to the PC (USB/FTP).
5. Repeat the launch for the Cython probe.

If `ux0:data/RenPy-Vita/` does not appear, the program did not reach the log
open — report that as the result and capture the on-screen error code (the
Vita shows `C1-`/`C2-` codes; Vita3K shows a crash dialog and a `Vita3K.log`
entry).

---

## Part C — Startup stage bisect (do this before Part B)

Both probes crash on hardware before `main()` (see `docs/TEST_REPORT.md` §7).
Two tiny apps isolate that without needing CPython:

| VPK | Title ID | Link flags | What it tests |
|---|---|---|---|
| `stage_small_RPVT00006.vpk` | `RPVT00006` | official (`-Wl,-q`, `-s`) | does a tiny app with the official link start? |
| `stage_small_noq_RPVT00004.vpk` | `RPVT00004` | probe (no `-q`, no `-s`) | same source; does the probes' link alone break it? |
| `stage_big_RPVT00007.vpk` | `RPVT00007` | official | 5.5 MB image, i.e. the probes' segment layout |

Then the zero-rebuild fix candidates (§7e of the test report): the original
probes repacked with ASLR disabled.

| VPK | Title ID | What it tests |
|---|---|---|
| `cpython_probe_na_RPVT00008.vpk` | `RPVT00008` | CPython probe with `-na`; needs the bundled `python312.zip` |
| `cython_probe_na_RPVT00009.vpk` | `RPVT00009` | Cython probe with `-na` |

Neither stage app needs `python312.zip`, Ren'Py source or `libshacccg.suprx`.

### C1. Run order

1. `stage_small_RPVT00006.vpk` — official link flags
2. `stage_small_noq_RPVT00004.vpk` — the probes' link flags
3. `cpython_probe_na_RPVT00008.vpk`, then `cython_probe_na_RPVT00009.vpk`
4. optionally `stage_big_RPVT00007.vpk`

The renderer (`RPVT00001`) is already known to run (2026-11-15), so it is no
longer part of the bisect; run it only to collect `ux0:data/RenPy-Vita/log.txt`
for benchmark numbers.

After each launch, copy `ux0:data/RenPy-Vita/stage.log` back to the PC. The
file is appended per line and closed after every line, so whatever ran is
preserved even if the process then dies.

**Delete the log before every launch.** A build that dies before any of its own
code runs cannot truncate the log, so the previous run's file survives and
reads like a fresh success. `stage.log` is truncated by the first constructor
and the two probe logs by `main()`, which is too late for exactly the failure
being investigated. Deleting first makes "file missing" an unambiguous result.
Checking the modification time is an acceptable substitute: an unchanged
timestamp means the run wrote nothing.

### C2. Reading `stage.log`

| Last line seen | Meaning |
|---|---|
| file missing / empty | died before the first C constructor → packaging or start-up |
| `S0` | rebase detector: link-time vs loader-written address, and the delta |
| `S1 ctor101-reached` | first user constructor ran |
| `S2 ctor65535-reached` | both user constructors ran |
| `S3 main-reached` | `__libc_init_array()` completed; C runtime start-up is fine |
| `S9 done` | the whole program ran |

`S4` prints the runtime address of `main`, `log_init` and both constructors;
compare them with the link-time addresses printed by
`tests/device/stage_probe/build.sh`. `S5` prints `.init_array` contents as the
runtime sees them. `S6` prints the module segment addresses the kernel
reports. `S7` prints the firmware string. In the big build `S8` prints a
checksum of a 300 KB `.bss` array — anything other than `0x00000000` means the
loader is not zeroing `.bss`.

### C3. Decision table

- `RPVT00006` reaches `S9` but `RPVT00004` does not → the probes' link flags
  (`-Wl,-q`) are the cause; rebuild them with the official toolchain flags.
- neither reaches `S9` → the fault is in the SELF/VPK pipeline, not the flags.
- both reach `S9` → the fault is specific to the CPython image.
- `S0 delta` non-zero → the kernel relocates the module, confirming the
  mechanism in D-023.
- `S1` but no `S2` → a constructor is at fault.
- `S1`+`S2` but no `S3` → fault between `__libc_init_array()` and `main()`.

### C4. Rebuild

```bash
export PATH="$VITASDK/bin:$PATH"

# official link flags + safe authid (the renderer's packaging)
./tests/device/stage_probe/build.sh small /tmp/opencode/stage   # stage_small
./tests/device/stage_probe/build.sh big   /tmp/opencode/stage   # stage_big

# the probes' link: no -Wl,-q, no -s
PROBE_NO_RELOCS=1 FSELF_SAFE="" ./tests/device/stage_probe/build.sh small /tmp/opencode/stage

./tests/device/make_probe_vpk.sh \
    /tmp/opencode/stage/stage_small.self RPVT00006 "RenPy-Vita Stage Small" \
    /tmp/opencode/vpk
./tests/device/make_probe_vpk.sh \
    /tmp/opencode/stage/stage_small_noq_nosafe.self RPVT00004 "RenPy-Vita Stage NoQ" \
    /tmp/opencode/vpk
./tests/device/make_probe_vpk.sh \
    /tmp/opencode/stage/stage_big.self   RPVT00007 "RenPy-Vita Stage Big" \
    /tmp/opencode/vpk

# repack the real probes with ASLR disabled, without rebuilding CPython
./tests/device/repack_self.sh cpython_probe.self /tmp/opencode/cpython_probe_na.self -na
./tests/device/repack_self.sh cython_probe.self  /tmp/opencode/cython_probe_na.self  -na
./tests/device/make_probe_vpk.sh \
    /tmp/opencode/cpython_probe_na.self RPVT00008 "RenPy-Vita CPython NoASLR" \
    /tmp/opencode/vpk python312.zip
```

Check `.sce.rel` after any build: a 16 KB program linked with the official
flags has ~1,248 entries; without `-Wl,-q` it has ~85. Both probe build scripts
enforce this and abort if `.sce.rel` is under 12,000 bytes, so a link that lost
`-Wl,-q` cannot be packaged by accident.

---

## Before a device run: host driver check

Run the exact probe driver on the host first. A device failure should mean a
Vita/runtime problem, not a bug in the probe:

```bash
cd $HOME/APP_DEV/Vita/RenPy
B=$HOME/APP_DEV/Vita/build-cpython
RENPY_SRC=$B/renpy-src \
HOST_PYTHON=$B/host-python/bin/python3.12 \
HOST_PYTHON_BUILD=$B/host-build \
CYTHON=$B/cyvenv/bin/cython \
  ./tests/device/cython_probe/host_probe.sh $B/cython-host-probe
```

Expected: `=== RESULT: PASS ===`. If this fails, fix the driver before
blaming the device.

`HOST_PYTHON_BUILD` points at the CPython *build* tree; the helper archives
(`libmpdec.a`, `libexpat.a`, `libHacl_Hash_SHA2.a`) are not installed with the
interpreter, and a `--disable-shared` build's static `libpython3.12.a` needs
them, plus `-lz -lbz2 -llzma -lcrypt` (added conditionally by the script).

---

## What a passing run looks like

### CPython probe (`cpython-probe.log`)

```text
=== RenPy-Vita CPython 3.12 probe ===
[ OK ] VitaSDK calls: process time <n> us
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (...)
[ OK ] executed Python, text=renpy-332833500 (15 bytes utf-8)
[ OK ] imported extension module zlib
[ OK ] imported extension module _struct
[ OK ] PyMem_RawMalloc/Free 8388608 bytes
=== RESULT: PASS ===
```

Key checks:

- `Py_InitializeFromConfig` succeeded (the interpreter started and imported
  `encodings`/`site` from the zip).
- `executed Python` printed the correct sum: `sum(i*i for i in range(1000))`
  = `332833500`, so `text` is `renpy-332833500`.
- `zlib` and `_struct` are the statically linked extensions.
- 8 MiB raw allocation succeeded and freed.

### Cython probe (`cython-probe.log`)

```text
=== RenPy-Vita Cython module probe ===
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (...)
[ OK ] imported renpy.pydict
[INFO] (old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})
[ OK ] renpy.pydict DictItems/find_changes
=== RESULT: PASS ===
```

The `[INFO]` line is the observed store delta. If it differs from the
expected value, that is a real module-semantics failure; include the line in
the report. The Cython probe is the decisive result: it shows a real Ren'Py
engine module importing and executing on the Vita.

---

## Failure signatures and what they mean

| Log line | Meaning | Next action |
|---|---|---|
| `[WARN] no stdlib found` | Neither `app0:/python312.zip` nor the `ux0:data` copies exist. | Confirm the VPK was installed (not just the `.self`) or copy the zip. |
| `[FAIL] Py_InitializeFromConfig: ...` | The interpreter could not start. The message is the valuable part. | Capture the exact message; likely newlib `getpath`/filesystem/`locale` gap. |
| `[FAIL] import zlib failed` | Static extension registration/link problem. | Capture the traceback (the probe logs it). |
| `[FAIL] import renpy.pydict failed` | Inittab registration or module ABI problem. | Capture the logged exception type/message and traceback. |
| `[FAIL] running pydict checks failed: <Type>: <message>` | The module imported but the Python checks raised. The message and traceback name the cause. | Capture the full block; check the host driver result for comparison. |
| `[FAIL] renpy.pydict DictItems/find_changes` | The checks ran but returned false. | Capture the `[INFO]` line: it shows the actual delta. |
| `[FAIL] PyMem_RawMalloc(8 MiB)` | Allocator or memory limit. | Record free-memory context. |
| Process exits before any log | Crash during startup. | Record the Vita error code / Vita3K crash text. |
| VitaShell install: `0x8010113D` | LiveArea artwork is not an 8-bit indexed PNG (or is interlaced / over Sony's size limit). Emulators do not check this. | Repackage with the indexed `icon0.png` (`python3 -m tools.vita_icon`); the 2026-11-15 VPKs are fixed. |
| LiveArea shows the system's default background and the icon on the start button, though the VPK has `sce_sys/livearea/` | The console keeps the LiveArea it stored when the app was first installed; installing a newer VPK over it may not replace it (TEST_REPORT 7cb, 7cf). | Delete the app's bubble (hold it, Delete) and install the VPK again. Games, saves, settings and converted movies are in `ux0:data/RenPy-Vita` and are kept. |
| Hangs | Likely threading or filesystem blocking. | Note where it stopped; capture Vita3K log. |

---

## Reporting the result

Send back, for each probe and each environment (Vita3K, hardware):

1. The **complete** probe log file.
2. The Vita3K version, or the Vita model, firmware version and whether it is
   overclocked.
3. Whether the app exited on its own or had to be killed.
4. For Vita3K: the relevant tail of `Vita3K.log`.
5. Any on-screen error code.

I will record it in `docs/TEST_REPORT.md` §6/§7 and update
`docs/feature_matrix.md`. Do not mark anything `tested on Vita` until this
result is in.

---

## Rebuild

```bash
cd $HOME/APP_DEV/Vita/RenPy
export VITASDK=/usr/local/vitasdk

# 1. CPython probe
B=$HOME/APP_DEV/Vita/build-cpython
CPYTHON_BUILD=$B/cross ./tests/device/cpython_probe/build.sh $B/probe-build

# 2. Cython probe
CPYTHON_BUILD=$B/cross \
RENPY_SRC=$B/renpy-src \
CYTHON=$B/cyvenv/bin/cython \
  ./tests/device/cython_probe/build.sh $B/cython-probe-build

# 3. stdlib zip
$B/host-python/bin/python3.12 \
  ./tests/device/make_stdlib_zip.py \
  $B/host-python/lib/python3.12 \
  $B/python312.zip

# 3b. renpy.zip: pinned source plus 3.12 bytecode (needs the pinned host
#     python3.12; the packer refuses any other minor version). --no-bytecode
#     builds the slow source-only archive for A/B measurements.
python3 tools/pack_renpy_zip.py

# 4. VPKs
./tests/device/make_probe_vpk.sh \
  $B/probe-build/cpython_probe.self \
  RPVT00002 "RenPy-Vita CPython Probe" $B/vpk $B/python312.zip
./tests/device/make_probe_vpk.sh \
  $B/cython-probe-build/cython_probe.self \
  RPVT00003 "RenPy-Vita Cython Probe" $B/vpk $B/python312.zip

# 5. Copy to the desktop folder the owner reads
cp -f $B/vpk/cpython_probe.vpk "/mnt/c/Users/<you>/Desktop/RenPy-Vita-Probes/cpython_probe_RPVT00002.vpk"
cp -f $B/vpk/cython_probe.vpk "/mnt/c/Users/<you>/Desktop/RenPy-Vita-Probes/cython_probe_RPVT00003.vpk"
```

`tests/device/make_stdlib_zip.py` walks the host `lib/python3.12`, excludes
`test/`, `tkinter/`, `idlelib/`, `lib2to3/`, `ensurepip/`, `venv/`,
`site-packages/`, `lib-dynload/`, `__pycache__/`, `config-3.12-*` and
`*.so`/`*.pyc`, and writes a deterministic deflated archive with a fixed
timestamp.

### Rebuilding the self-test app

This one is the ordinary CMake build — no CPython, no extra inputs:

```bash
cd $HOME/APP_DEV/Vita/RenPy
cmake --build build-vita --parallel
python3 tools/vita_self.py info build-vita/RenPyVita.self   # expect ~183,000 relocations
cp build-vita/RenPyVita.vpk \
   "/mnt/c/Users/<you>/Desktop/RenPy-Vita-Probes/RenPyVita-diagnostics.vpk"
```

If the relocation count is small (hundreds, not thousands), the link is wrong —
stop and read §7c of the test report.
