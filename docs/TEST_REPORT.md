# Test report

Date: 2026-11-10. Results below were produced in this environment, except
§6, which is a Vita3K (emulator) run. Nothing in this report is a
physical-Vita result.

## Environment

| Item | Value |
|---|---|
| Host | WSL2 Ubuntu, Linux `6.18.33.2-microsoft-standard-WSL2`, x86_64 |
| Host Python | 3.14.4 (host tools/tests only) |
| CMake | 4.2.3 |
| Vita compiler | `arm-vita-eabi-gcc` 15.2.0 |
| VitaSDK | 2026.08.1-1 (`vdpm` sequence 2026102473) |
| VitaGL | `e119b3ec158067725659a25b650ebb8f537d1e8f` |
| VitaGL build flags | `LOG_ERRORS=1 HAVE_PROFILING=1` (no speedhacks) |
| Ren'Py audited | 8.5.3.26051504, `39895c1e017f0b36ffea2447d97eccd69d76ee1c` |
| Cython (host) | 3.3.1 |

## 1. Host unit tests — PASS

Command:

```bash
PYTHONPATH=. python3 -m unittest discover -s tests/host -p 'test_*.py' -v
```

Result: **173 tests, 0 failures, 0 errors, 1 skipped** (the skipped test needs
`RENPY_RPYC_FIXTURE`).

| File | Tests | Coverage |
|---|---:|---|
| `tests/host/test_image_meta.py` | 16 | PNG (RGBA/RGB/tRNS/animated/truncated), JPEG SOF, GIF frames/transparency, WebP VP8X, BMP (32-bit/negative height), AVIF recognition, unknown input. |
| `tests/host/test_cache_key.py` | 8 | Determinism, profile/source/metadata sensitivity, digest validation, path-traversal rejection, manifest entry/totals. |
| `tests/host/test_cli.py` | 15 | Manifest creation, source immutability, script exclusion, `--json`, cache-inside-game rejection, scan-root escape rejection, corrupt-file handling, cross-process default-cache stability, symlink-escape rejection, Windows-layout requirement, native-binary reporting, `--inspect-scripts`, `--inspect-archives`, and `--scan-archives` (archive members inventoried, loose file wins). |
| `tests/host/test_layout.py` | 4 | Canonical Windows layout, loose asset folder, incomplete `game/` tree, symlink non-traversal. |
| `tests/host/test_native_bin.py` | 9 | PE x64 launcher, x86 engine DLL, ARM game `.pyd`, truncated PE, ARM/x86_64 ELF, scan classification, unrecognised header, symlink skipping. |
| `tests/host/test_rpyc.py` | 19 | RPYC2 slot table/offsets, slot round-trip, slot 2 preference, legacy v1, bounds/duplicate/truncated/corrupt rejection, decompression limit, digest verification, malicious-pickle non-execution, optional real fixture. |
| `tests/host/test_scripts.py` | 7 | Bounded `.rpyc`/`.rpymc` inventory, corrupt-script reporting, truncation, symlink skipping, `renpy.*` class-surface aggregation, mixed-version detection. |
| `tests/host/test_rpa.py` | 33 | RPA-1/2/3 detection, round trips, XOR keys, prefixes, multi-segment entries, bounds/arity/type rejection, zlib corruption and size limits, path-traversal rejection, CLI summary/`--list`/`--show`/`--json`. |
| `tests/host/test_archives.py` | 8 | Bounded `.rpa`/`.rpi` inventory, format counts, failure reporting, size limit, truncation, symlink skipping, JSON readiness. |
| `tests/host/test_vfs.py` | 30 | Path normalisation, NFC case folding, loose/archive precedence, `force_archives`, descending archive order, excluded prefixes, hidden files, symlinks, traversal rejection, size limits, corrupt archives, CLI. |
| `tests/host/test_pickle_graph.py` | 13 | Non-executing `NEWOBJ`/`BUILD` (protocol 2 and 5), `REDUCE`, mapping items, cyclic objects and lists, `__init__`/`__setstate__` never called, `scan_pickle` compatibility, tree formatting (fields, cycles, depth limit), `--tree` CLI. |
| `tests/host/test_vita_icon.py` | 9 | LiveArea icon conversion: pixel-exact RGBA→indexed round trip, deterministic palette/output, `tRNS` for transparency, >256-colour refusal, buffer/interlace/CRC rejection, committed icon is 8-bit indexed and within Sony's limit. |

Bugs found and fixed while writing these tests:

- Animated PNG `acTL` frame count read the `num_plays` field instead of
  `num_frames`. Fixed in `tools/asset_prep/image_meta.py`.
- The AVIF test fixture was shorter than the parser's minimum header length;
  fixture corrected.
- The CLI test initially placed the cache inside the game root, correctly
  triggering the safety rejection. Test layout corrected.
- The default cache directory used Python's salted `hash()`, so it changed
  between processes and defeated cache reuse. Replaced with a SHA-256-derived
  suffix and covered by a cross-process test.
- Directory scanning followed symlinks that resolved outside the game root.
  The CLI now rejects those entries and records them as failures.

## 1a. RPYC2 compiled-script validation — PASS

Corpus: every `.rpyc` entry in the official Ren'Py 8.5.3 SDK
(`renpy-8.5.3-sdk.zip`, not committed).

| Check | Result |
|---|---|
| Files parsed | **585 / 585** |
| Failures | 0 |
| Script versions | `5003000` × 585 |
| Slot layouts | `(1, 2)` × 585 |
| Keys | `unlocked` |
| Source digests verified | 580 |
| Digest mismatches | 1 stale SDK artifact (`launcher/skin/skin.rpyc`) |
| Missing digests | 0 |

The launcher project was also scanned through the asset CLI:

```bash
python3 -m tools.asset_prep /tmp/opencode/sdk-launcher \
  --cache-dir /tmp/opencode/sdk-launcher-cache --inspect-scripts
```

Result: `235/235 parsed, version(s) 5003000 x235`, key `unlocked`.

Details and limitations: `docs/RPYC_VALIDATION.md`.

## 1b. CPython 3.12 cross-build and link — PASS (link only)

Full recipe and patch list: `docs/CPYTHON_VITA_PROBE.md`.

```bash
cd /tmp/opencode/cpython-probe/build-vita
# configure: CONFIGURE_EXIT=0
# make:      MAKE_EXIT=0
file python
```

```text
python: ELF 32-bit LSB executable, ARM, EABI5 version 1 (SYSV),
        statically linked, with debug_info, not stripped
```

| Artifact | Size |
|---|---:|
| `python` unstripped | 34,769,576 B |
| `python` stripped | 6,536,908 B |
| text / data / bss | 5,585,818 / 943,998 / 297,744 B |

Configure: `Checked 110 modules (73 built-in, 0 shared, 1 n/a, 10 disabled,
22 missing, 4 failed on import)`.

The embedding probe (`tests/device/cpython_probe/`) links `libpython3.12.a`
and packages a bootable image:

```text
vita-elf-create -s   -> ok
vita-make-fself -c   -> ok
in-memory image      -> 6,824,390 B (6.5 MiB)
compressed SELF      -> 2,871,328 B
```

It calls `Py_InitializeFromConfig`, runs Python, imports `zlib`/`_struct`,
allocates 8 MiB, finalises, and logs `PASS`/`FAIL`. It compiles warning-free.

**Nothing was executed.** This is a link result, not a runtime result.

## 1c. `.rpa` archive reader — PASS (synthetic fixtures only)

Format and limits: `docs/RPA_FORMAT.md`.

Synthetic Windows-layout game with two archives:

```bash
PYTHONPATH=. python3 -m tools.asset_prep /tmp/opencode/rpa-demo \
  --cache-dir /tmp/opencode/rpa-demo-cache \
  --inspect-archives --require-windows-layout
```

```text
layout    : Windows Ren'Py build (game/=yes, renpy/=yes, lib/=yes)
scripts   : 0 .rpyc, 0 .rpy, 2 .rpa
archive chk: 2/2 parsed, 5 entries, format(s) rpa2 x1, rpa3 x1
```

Single-archive inspection:

```bash
PYTHONPATH=. python3 -m tools.rpa /tmp/opencode/rpa-demo/game/archive.rpa --list
```

```text
format  : rpa3 (version 3)
size    : 812
index   : 695
key     : 3735928559
entries : 4
bytes   : 655
         260  audio/theme.ogg
         153  images/bg.png
         100  images/hero.png
         142  script.rpyc
```

`--show script.rpyc` printed the entry size and SHA-256 and wrote no file.

**Limitation:** no real game archive has been inspected. All fixtures are
generated by the independent writer in `tests/host/fixtures.py`. A real `.rpa`
must be checked with the same tool before archive compatibility is claimed.

## 1d. Virtual game filesystem — PASS (host only)

Semantics and limits: `docs/VFS.md`.

Demo tree: a loose `images/Bg.PNG` and `gui.rpyc`, plus an archive containing
`images/hero.png`, `audio/theme.ogg` and a competing `gui.rpyc`.

```bash
PYTHONPATH=. python3 -m tools.vfs /tmp/opencode/vfs-demo/game --list
```

```text
root    : /tmp/opencode/vfs-demo/game
files   : 4
archives: archive.rpa
         132  [archive.rpa] audio/theme.ogg
          50  [loose] gui.rpyc
          93  [loose] images/Bg.PNG
          82  [archive.rpa] images/hero.png
```

```bash
PYTHONPATH=. python3 -m tools.vfs /tmp/opencode/vfs-demo/game --read IMAGES/bg.png
```

```text
path   : images/Bg.PNG
source : loose
bytes  : 93
sha256 : c54602662b22d4e48804d292f7af307d14f7a054fc8f45c918360fc4fbfa0744
```

This confirms the two rules that matter most: a loose file wins over an
archive member of the same name, and loose lookups are case-insensitive.

## 1e. Compiled-script class surface — PASS

Two synthetic scripts referencing `renpy.ast.*` nodes:

```bash
PYTHONPATH=. python3 -m tools.asset_prep /tmp/opencode/class-demo \
  --cache-dir /tmp/opencode/class-cache --inspect-scripts
```

```text
script chk: 2/2 parsed, version(s) 5003000 x2
  script keys: unlocked
  script classes: Menu x2, Say x2, Init x1, Jump x1, Return x1,
                  Scene x1, Screen x1, Show x1
```

Counts are per script that references a class, not per AST node. This is
factual data extracted from the pickle opcode stream without executing it; it
is not a reconstructed AST.

## 1f. Pickle object graph — PASS

`--tree` rebuilds the object graph without executing it:

```bash
PYTHONPATH=. python3 -m tools.rpyc /tmp/opencode/class-demo/game/script.rpyc --tree
```

```text
  globals=['renpy.ast.Jump', 'renpy.ast.Menu', 'renpy.ast.Return',
           'renpy.ast.Say', 'renpy.ast.Scene', 'renpy.ast.Show']
  tree:
    [2]
      {3}
        'version':
          5003000
        ...
      [7]
        renpy.ast.Say
        renpy.ast.Say
        renpy.ast.Menu
        ...
```

`tests/host/test_pickle_graph.py` asserts that a class whose `__init__` and
`__setstate__` both raise still reconstructs, that cyclic objects and lists
terminate, and that `--tree`/`--json` are mutually exclusive.

## 1g. Ren'Py Cython module — PASS (host execution + Vita link)

Module: `renpy/pydict.pyx` from the pinned Ren'Py tree.

Host check:

```bash
RENPY_SRC=/tmp/opencode/renpy-src/renpy-<commit> \
HOST_PYTHON=/tmp/opencode/cpython-probe/host-python/bin/python3.12 \
CYTHON=/tmp/opencode/cyvenv/bin/cython \
  ./tests/device/cython_probe/host_check.sh /tmp/opencode/cython-host-build
```

```text
HOST_IMPORT_OK {'beta': 2, 'gamma': 3, 'delta': 'DELETED'}
```

Vita cross-build and package:

```bash
CPYTHON_BUILD=/tmp/opencode/cpython-probe/build-vita \
RENPY_SRC=/tmp/opencode/renpy-src/renpy-<commit> \
CYTHON=/tmp/opencode/cyvenv/bin/cython \
  ./tests/device/cython_probe/build.sh /tmp/opencode/cython-probe-build
```

```text
   text	   data	    bss	    dec
5610240	 945166	 298128	6853534
cython_probe.self: 2,886,291 B
```

`vita-elf-create` and `vita-make-fself` both succeeded. The ARM object
compiled warning-free with `-Wall -Wextra`.

A second, stronger host check runs the **exact** probe driver
(`probe.c` with `-DRENPY_VITA_PROBE_HOST` and `host_stubs.c`):

```bash
RENPY_SRC=/tmp/opencode/renpy-src/renpy-<commit> \
HOST_PYTHON=/tmp/opencode/cpython-probe/host-python/bin/python3.12 \
CYTHON=/tmp/opencode/cyvenv/bin/cython \
  ./tests/device/cython_probe/host_probe.sh /tmp/opencode/cython-host-probe
```

Result: `=== RESULT: PASS ===`, with
`(old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})`.
This check was added after the first Vita3K run (see §6b), where the driver
used `Py_eval_input` for statements and raised `SyntaxError`; the original
host check could not catch that because it ran a normal Python script.

Reproducibility note: rebuilding CPython 3.12.8 from the same source and
patches produced exactly the documented sizes (text/data/bss
5,585,818 / 943,998 / 297,744 B, stripped 6,536,908 B).

Interpretation: the Cython toolchain path works end to end as far as
compilation and linking can prove. The CPython probe passes on Vita3K, and the
Cython probe imported `renpy.pydict` there; the checks after the import failed
because of a probe bug that is now fixed (§6b, §6c). Physical hardware remains
unverified.

## 2. Host CMake target — PASS

Commands:

```bash
cmake -S . -B build-host -DCMAKE_BUILD_TYPE=Release
cmake --build build-host --target host_tests
```

Result: configure succeeded as a **host** build, `host_tests` ran the same 149
tests and passed.

Note: the first attempt silently cross-configured because `CMakeLists.txt`
auto-selected the Vita toolchain from `$VITASDK`. That auto-selection was
removed (see `docs/DECISIONS.md` D-012). The Vita toolchain must now be passed
explicitly.

## 3. Asset inventory demo — PASS

Command:

```bash
python3 -m tools.asset_prep assets/generated \
  --cache-dir /tmp/opencode/asset-prep-demo --quiet
```

Result: 4 images inventoried, manifest written outside the source folder.

| Logical path | Format | Dimensions | Source bytes | Estimated decoded RGBA |
|---|---|---:|---:|---:|
| `background.jpg` | JPEG | 960x544 | 21,326 | 2,088,960 |
| `photo.jpg` | JPEG | 512x512 | 10,923 | 1,048,576 |
| `sprite.png` | PNG | 256x256 | 10,230 | 262,144 |
| `sprite_opaque.png` | PNG | 256x256 | 5,344 | 262,144 |

Totals: 47,823 source bytes, 3,661,824 estimated decoded RGBA bytes. No source
file was modified and no conversion was performed.

Layout detection is covered separately: a synthetic canonical Windows tree
(`game/`, `renpy/`, `lib/`, `renpy.exe`) is classified as a Windows build, and
a loose asset folder is rejected when `--require-windows-layout` is used.

Native binary inventory is also covered. A synthetic x64 `renpy.exe`, an x64
engine DLL and an ARM game `.pyd` are read header-only, classified, and the
game-specific `.pyd` is flagged as requiring a Vita rebuild. No binary is
loaded or executed.

## 4. Vita cross-build — PASS (build only)

Commands:

```bash
rm -rf build-vita
cmake -S . -B build-vita \
  -DCMAKE_TOOLCHAIN_FILE="$VITASDK/share/vita.toolchain.cmake" \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build-vita --parallel
```

Result: exit 0, **no compiler warnings**. Targets built:
`RenPyVita`, `RenPyVita-velf`, `RenPyVita.self`, `RenPyVita.vpk`.

| Artifact | Size |
|---|---:|
| `RenPyVita.self` | 504 KiB |
| `RenPyVita.vpk` | 535 KiB |
| `eboot.bin` (in VPK) | 515,885 bytes |
| ELF `text` / `data` / `bss` | 729,512 / 6,696 / 4,428,900 bytes |

Third-party `stb_easy_font.h` warnings are suppressed locally around the
include in the two files that use it; project code still builds with
`-Wall -Wextra`.

## 5. VPK packaging — PASS (structure only)

`RenPyVita.vpk` contains:

```text
sce_sys/param.sfo
eboot.bin
assets/background.jpg
assets/sprite.png
assets/sprite_opaque.png
assets/photo.jpg
sce_sys/icon0.png
```

Title ID `RPVT00001`, version `0.1.0`.

LiveArea artwork: `sce_sys/icon0.png` is 128×128, 8-bit indexed (colour type
3), non-interlaced, 1,761 bytes. The Vita system installer rejects other
formats with 0x8010113D (see §6e); Vita3K does not.

## 6. Vita3K — both probes PASS

Emulator: **Vita3K v0.2.1 4278-295d4abf**, Windows 11 25H2, AMD Ryzen 7 3700X,
**stock settings, no overclock**. Each probe exited on its own. These are
emulator results only; they are not hardware results.

Both probes were installed from the VPKs, so the stdlib resolved from inside
the app directory (`app0:/python312.zip` →
`ux0:/app/RPVT0000X/python312.zip`). Non-fatal getpath warnings about
`<prefix>`/`<exec_prefix>` appeared on the emulated TTY; they did not prevent
initialisation.

### 6a. CPython probe — PASS (2026-11-09)

```text
=== RenPy-Vita CPython 3.12 probe ===
[ OK ] VitaSDK calls: process time 1613434529513472 us
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov  9 2026, 01:59:32) [GCC 15.2.0]
[ OK ] executed Python, text=renpy-332833500 (15 bytes utf-8)
[ OK ] imported extension module zlib
[ OK ] imported extension module _struct
[ OK ] PyMem_RawMalloc/Free 8388608 bytes
=== RESULT: PASS ===
```

This is the Phase 4 execution gate for CPython: the interpreter initialises
from a bundled stdlib, executes Python, imports statically linked C
extensions and allocates/frees memory on the emulated Vita.

### 6b. Cython probe, first build — FAIL (probe driver bug)

The first run (2026-11-09) imported the module and then failed its own checks:

```text
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov  9 2026, 01:59:32) [GCC 15.2.0]
[ OK ] imported renpy.pydict
[FAIL] running pydict checks failed
=== RESULT: FAIL ===
```

`PyImport_AppendInittab` registration, interpreter initialisation **and**
`import renpy.pydict` all succeeded. The failure came after the import.

Root cause: the probe ran its checks with `PyRun_String(..., Py_eval_input,
...)`, but `Py_eval_input` accepts a single expression, not the block of
`import`/assignment statements it was given, so it raised `SyntaxError`.
The host check (`host_check.sh`) used a normal Python script and never
exercised that driver path, so the bug was invisible there.

Fix (`tests/device/cython_probe/probe.c`):

- run the statements with `Py_file_input`, store the boolean in `check_ok`
  and read it back with a second `Py_eval_input` call;
- log `(old_snapshot, changes)` so a real value mismatch is diagnosable;
- add `probe_log_python_error()`, which writes the exception type, message and
  a best-effort `traceback.format_exception` to the probe log instead of
  losing it on `sys.stderr`;
- add a host mode (`-DRENPY_VITA_PROBE_HOST` + `host_stubs.c`) so the exact
  driver source runs on the host.

### 6c. Fixed driver — PASS on host (2026-11-10)

```bash
RENPY_SRC=/tmp/opencode/renpy-src/renpy-<commit> \
HOST_PYTHON=/tmp/opencode/cpython-probe/host-python/bin/python3.12 \
CYTHON=/tmp/opencode/cyvenv/bin/cython \
  ./tests/device/cython_probe/host_probe.sh /tmp/opencode/cython-host-probe
```

```text
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov 10 2026, 08:57:02) [GCC 15.2.0]
[ OK ] imported renpy.pydict
[INFO] (old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})
[ OK ] renpy.pydict DictItems/find_changes
=== RESULT: PASS ===
```

The host run uses the same `probe.c`, the same Cython-generated `pydict.c` and
a static `libpython3.12.a`, so it exercises the identical driver logic.

### 6d. Fixed Cython probe — PASS on Vita3K (2026-11-15)

Reinstalled `RPVT00003` from the rebuilt VPK and launched it. The probe log
(also visible on the emulated TTY):

```text
=== RenPy-Vita Cython module probe ===
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov 10 2026, 09:00:24) [GCC 15.2.0]
[ OK ] imported renpy.pydict
[INFO] (old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})
[ OK ] renpy.pydict DictItems/find_changes
=== RESULT: PASS ===
```

This closes the Cython half of the Phase 4 execution gate on the emulator: a
real Ren'Py engine module, generated by Cython, cross-compiled against the
Vita CPython ABI, registered in the inittab, imported and executed with the
expected store-delta semantics.

Vita3K's log confirms the load path: `app0:eboot.bin` → module
`cython_probe.elf`, `app0:/python312.zip` → `ux0:/app/RPVT00003/python312.zip`,
and the app exited by itself after `=== RESULT: PASS ===`.

### 6e. Physical-Vita install — 0x8010113D (LiveArea image)

Installing either probe VPK through VitaShell on the owner's console failed
with **0x8010113D**. Vita3K does not validate LiveArea artwork, so the same
VPKs installed there.

Cause: `sce_sys/icon0.png` was a 32-bit truecolour RGBA PNG. The Vita system
installer requires LiveArea images to be **8-bit indexed (palette) PNGs**,
non-interlaced, within Sony's size limits; otherwise it aborts with
0x8010113D. This is a packaging defect, not a probe defect.

Fix:

- `tools/vita_icon.py` decodes a PNG and re-encodes it as an 8-bit indexed,
  non-interlaced PNG, with an exact palette when the image has ≤256 colours.
  It refuses to quantize richer images rather than silently degrading them.
- `assets/vita/sce_sys/icon0.png` is now 128×128, colour type 3, 8-bit,
  non-interlaced, 1,761 bytes (51 palette entries). The conversion is
  pixel-identical; `tests/host/test_vita_icon.py` checks it.
- All three VPKs were repackaged with the new icon.

The hardware install has **not** been retried yet. This fix is a reasoned
response to a documented installer rule, not a verified hardware result.

### 6f. Status of the packaged probes

| VPK | Title ID | Emulator status | Hardware status |
|---|---|---|---|
| `cpython_probe.vpk` | `RPVT00002` | **PASS** (2026-11-09) | installs, crashes pre-`main` (see §7) |
| `cython_probe.vpk` | `RPVT00003` | **PASS** (2026-11-15) | installs, crashes pre-`main` (see §7) |
| `RenPyVita-diagnostics.vpk` | `RPVT00001` | not run | not run (§7h); supersedes the renderer VPK |
| `superseded/RenPyVita-renderer.vpk` | `RPVT00001` | not run | **launches and renders** (2026-11-15, §7f) |
| `stage_small_RPVT00006.vpk` | `RPVT00006` | not run | not run |
| `stage_small_noq_RPVT00004.vpk` | `RPVT00004` | not run | not run |
| `stage_big_RPVT00007.vpk` | `RPVT00007` | not run | not run |
| `cpython_probe_na_RPVT00008.vpk` | `RPVT00008` | not run | not run |
| `cython_probe_na_RPVT00009.vpk` | `RPVT00009` | not run | not run |

Current artifacts (repackaged 2026-11-15):

| Item | Value |
|---|---|
| `cython_probe.self` | 2,886,291 B |
| `cython_probe.vpk` | 5,439,961 B |
| `cython_probe.vpk` sha256 | `1d93aeecd879ae8139c04e8aa5b33c30681182002fa15ff492cc2b52ffb2c0ee` |
| `cpython_probe.vpk` | 5,424,927 B |
| `RenPyVita-renderer.vpk` | 544,051 B |
| `RenPyVita-diagnostics.vpk` | 546,313 B, 24,060 relocations, ASLR on |
| bundled stdlib | `python312.zip`, 2,620,291 B |
| icon | 128×128, 8-bit indexed, 1,761 B |

Follow `docs/DEVICE_TEST_RUNBOOK.md` to re-run. Do not infer hardware results
from Vita3K.

## 7. Physical Vita — probes install but crash before `main()`

Install now succeeds (the §6e icon defect is fixed). Both probes launch and
then die immediately. No `ux0:data/RenPy-Vita/` directory is created, so
nothing after the C runtime start-up runs.

### 7a. Crash signature (2026-11-15, core dumps supplied by the owner)

Two `psp2core-*.psp2dmp` files were captured, one per probe. Decompressed they
are 2,871,248 B each (`gzip` → ELF32 ARM `ET_CORE`, 46 program headers, 30
`PT_NOTE` segments).

| Field | `RPVT00003` (Cython probe) | `RPVT00002` (CPython probe) |
|---|---|---|
| stop reason | `0x30003` (prefetch abort) | `0x30003` |
| thread | `0x40010003` (main), status Running | same |
| `PC` | `0x20746920` (ASCII `" it "`) | `0x00000000` |
| `R3` | `0x20746920` | `0x00000000` |
| `LR` | `0x8128c32f` (`.rodata`) | `0x8125d23f` (`.rodata`) |
| `SP` | `0x81780f58` | `0x81780f58` |
| `R5` | `0x81570004` | `0x81570004` |
| `R0/R1/R2/R4/R6/R7/R12` | `0 / 1 / 1 / 1 / 3 / 0 / 0` | same |
| `R8..R11` | `0xdeadbeef` | `0xdeadbeef` |
| `STACK_INFO` | `0xE0` B used of `0x40000` | same |

`PC == R3` in both dumps, which is the signature of `blx r3` / `bx r3`
through a pointer that does not hold a code address.

### 7b. What the dump rules out

- **Not `main()`.** Only `0xE0` bytes of the `0x40000`-byte main-thread stack
  were used, and `sceIoMkdir("ux0:data")` is the first statement of `main()`.
  The fault is in C runtime start-up.
- **Not a rebased image — this claim was withdrawn.** An earlier version of
  this report argued that because the stack holds `0x81570000`, `0x8157000c`
  and `0x81050b9f` (all link-time addresses), the image must be loaded where it
  was linked. That reasoning is wrong: those words are produced by `movw`/
  `movt` immediate pairs, which are baked into the code at link time and read
  identically after any rebase. They are not evidence either way. The stage
  probe now measures the load address directly (see §7d, `S0`/`S6`).
  `MODULE_INFO`'s per-segment `start` fields in the core dump
  (`0x8104f000`, `0x81600000`) are still not load addresses.
- **Not a packaging/relocation loss from `vita-elf-create -s`.** Verified by
  running `vita-elf-create` and `vita-elf-create -s` on the renderer ELF: both
  produce an identical `.sce.rel` (`0x46038` B). Stripping removes section
  headers only.
- **Not a corrupt SELF.** All three segments of both `eboot.bin` files
  decompress to exactly their `p_filesz`, checked from the installed VPKs.
- **`R4 = 1`, `R6 = 3`, `R5 = 0x81570004`** match `__libc_init_array()`'s
  loop after the first of four `.init_array` constructors
  (`0x810018e9, 0x810018d1, 0x81001af9, 0x81001ac9`). The four constructors
  were disassembled and are ordinary `frame_dummy` / `crtbegin` /
  `__libc_init` stubs; none of them contains an indirect call to a value
  loaded from `.rodata`.
- A dead stack slot holds `0x8128c31d`, i.e. the address of the `.rodata`
  string `"unexpected expression"` with the Thumb bit set. A function pointer
  holding a string address is exactly the kind of corruption that produces
  `blx r3` → prefetch abort.

### 7c. The real difference: the probes were linked without `-Wl,-q`

The renderer app is built by CMake, and the official VitaSDK toolchain file
(`$VITASDK/share/vita.toolchain.cmake`) adds two flags to every C/C++ link:

```cmake
set( CMAKE_EXE_LINKER_FLAGS "-Wl,-z,nocopyreloc" ... )
set( CMAKE_C_FLAGS   "${CMAKE_C_FLAGS} -Wl,-q" )
```

`-Wl,-q` is `--emit-relocs`: keep the relocation records in the linked ELF.
`tests/device/*/build.sh` call `arm-vita-eabi-gcc` by hand and pass neither, so
`vita-elf-create` can only describe the handful of relocations that survive
without it. Measured on the same 16 KB probe program, changing nothing but the
link flags:

| Build | `.sce.rel` size | entries (12 B each) |
|---|---|---|
| `stage_small`, official flags | `0x3a80` (14,976 B) | 1,248 |
| `stage_small`, probe flags (no `-q`) | `0x3fc` (1,020 B) | 85 |
| `cython_probe` (no `-q`) | `0x678` (1,656 B) | 138 |
| `cpython_probe` (no `-q`) | `0x684` (1,668 B) | 139 |
| `RenPyVita` renderer (`-q`) | `0x46038` (286,776 B) | 23,898 |

Why that is fatal: a Vita module is an `ET_SCE_RELEXEC` image and the kernel
relocates it when it loads. The relocation table is what tells it which words
and which `movw`/`movt` instruction pairs hold absolute addresses. Without
those records every absolute address in the program still points at the
link-time address, so the first absolute read in C start-up — crt0 asking
`__libc_init_array` for `__init_array_start` — returns whatever happens to live
at that address in the relocated layout, and the first indirect call jumps into
it. That reproduces the observed crash precisely:

- `PC == R3`, an indirect call through a value that is not code;
- `LR = 0x8128c32f` / `0x8125d23f` — inside `.rodata`, i.e. execution was
  already running through string data;
- `0xE0` bytes of stack used, before `main()`;
- identical registers and `SP` in both probes, because both have the same
  `.init_array` shape (`R4=1, R5=0x81570004, R6=3` is the loop after the first
  of four entries);
- the SELF on disk is correct: `seg1` begins with exactly
  `0x810018e9, 0x810018d1, 0x81001af9, 0x81001ac9`, the four constructors.

The authid difference noted earlier (`0x2F00000000000001` vs `...0002`) is now
considered irrelevant: the authid selects a permission set, it does not affect
code execution.

Preventive fix: both `tests/device/cpython_probe/build.sh` and
`tests/device/cython_probe/build.sh` now link with `-Wl,-q -Wl,-z,nocopyreloc`,
package with `vita-make-fself -c -s` (the renderer's packaging), and **fail the
build** if the resulting `.sce.rel` is smaller than 12,000 bytes. A future
rebuild therefore cannot silently reproduce this defect. The guard was checked
against both stage VELFs: 14,976 B accepted, 1,020 B rejected.

### 7d. Stage bisect — built, not yet run

Two tiny apps (no CPython, no Ren'Py source, no extra files) built from one
source in two link modes, so the only difference is the flag under test:

| VPK | Title ID | Link flags | Image |
|---|---|---|---|
| `stage_small_RPVT00006.vpk` | `RPVT00006` | official (`-Wl,-q`, `vita-make-fself -s`) | 16 KB `.text`, `seg1` at `0x81020000` |
| `stage_small_noq_RPVT00004.vpk` | `RPVT00004` | probe (`no -q`, no `-s`) | same source, same size |
| `stage_big_RPVT00007.vpk` | `RPVT00007` | official | 5.5 MB `.text`, `seg1` at `0x81550000` |

Both write one line per stage to `ux0:data/RenPy-Vita/stage.log` using only
`sceIo*` calls and hand-rolled formatting, so they can report from inside the
first C constructor before the C library is up:

| Stage | Meaning |
|---|---|
| `S0` | rebase detector: `imm_main` (link-time address), `reloc_main` (address the loader wrote into `.data`), `delta` |
| `S1 ctor101-reached` | first user constructor ran |
| `S2 ctor65535-reached` | last user constructor ran |
| `S3 main-reached` | `__libc_init_array()` finished and `main()` started |
| `S4` | runtime address of `main`, `log_init`, both constructors, `__init_array` bounds |
| `S5` | contents of `.init_array`, read through the relocated pointer; written last |
| `S6` | `sceKernelGetModuleIdByAddr` + `sceKernelGetModuleInfo` segment addresses |
| `S7` | firmware string |
| `S8` | (big build) checksum of a 300 KB `.bss` array; non-zero means `.bss` is not being zeroed |
| `S9 done` | everything ran |

Decision table:

- `RPVT00006` reaches `S9`, `RPVT00004` does not → the link flags are the cause
- both reach `S9` → the fault is specific to the CPython image, not the flags
- neither reaches `S9` → the fault is in our SELF/VPK pipeline, not the flags
- `S0 delta` non-zero on the official build → the kernel really does relocate
  the module, which is the mechanism above

Procedural hazard, because it can make this test lie: a build that dies before
any of its own code runs cannot truncate the log, so the previous run's file
survives and reads as a fresh success. `stage.log` is truncated in the first
constructor and the two probe logs in `main()` — too late for the failure being
investigated. Every run must therefore delete the log first (or compare its
modification time), so that "file missing" is a real result.

Source: `tests/device/stage_probe/probe.c`; build with
`tests/device/stage_probe/build.sh [small|big] [outdir]`. `PROBE_NO_RELOCS=1`
omits `-Wl,-q` and `FSELF_SAFE=""` omits `vita-make-fself -s`, reproducing the
probes' link. Host-side self-test is not applicable — the probe only reports
what the device does.

**Status: not yet run on hardware or in Vita3K.**

### 7e. Changing packaging flags without rebuilding: SELF → VELF → SELF

Rebuilding the probes to add `-Wl,-q` means rebuilding CPython and every
extension, which takes hours and needs a source tree that is not currently on
disk. `vita-make-fself` flags, however, live in the SELF wrapper, and a SELF
keeps enough of the original ELF to rebuild one:

- `tools/vita_self.py` parses the SELF header, the program headers and the
  per-segment table, decompresses the segments, and rebuilds a VELF that
  `vita-make-fself` accepts;
- `tests/device/repack_self.sh <in.self> <out.self> [flags...]` wraps that.

Validation on the renderer, the one artefact known to run on hardware:
rebuilding its VELF from its SELF and re-running `vita-make-fself -c -s`
reproduces the CMake-produced SELF with **all three segments, the module info
and the entire `.sce.rel` byte-identical**. Only metadata differs:
`elf_filesize` (a SELF does not store section headers), the control-info copies
of the sizes, and `dbg_fingerprint` at module-info `+0x34`, which
`vita-make-fself` recomputes.

`-na` (disable ASLR) changes exactly one byte of the SELF — bit `0x1000` of
`e_flags` (`0x5000000` → `0x5001000`). If the image is loaded at its link
address, the missing relocation records stop mattering, so this is a
zero-rebuild way to test the diagnosis:

| VPK | Title ID | Change |
|---|---|---|
| `cpython_probe_na_RPVT00008.vpk` | `RPVT00008` | original `cpython_probe.self` repacked with `-na` |
| `cython_probe_na_RPVT00009.vpk` | `RPVT00009` | original `cython_probe.self` repacked with `-na` |

Diff against the originals: one header byte (`0xc5`, the ASLR flag) and 3–4
bytes of `dbg_fingerprint`; segments 1 and 2 and the whole relocation table are
identical.

Host tests: `tests/host/test_vita_self.py` (8 tests, synthetic SELF, no
VitaSDK). **Status: the repacked probes have not been run on hardware.**

### 7f. Physical Vita — the renderer app runs (2026-11-15)

`RenPyVita-renderer.vpk` (`RPVT00001`) installs, launches and renders on the
owner's console: the background and the rotating sprite are visible and
animated. Reported by the owner; no log or screenshot has been collected yet.

That clears, on hardware:

- the SELF/VPK packaging path, including the LiveArea icon fix from §6e;
- installing a homebrew VPK and launching it from the LiveArea;
- `libshacccg.suprx` detection (the app exits with a diagnostic screen if it is
  missing, so reaching the render implies it was found);
- VitaGL initialisation, texture upload of a JPEG background and an RGBA
  sprite, alpha blending, and per-frame transform animation.

It does **not** yet clear:

- the debug overlay (`draw_debug_overlay`): it is enabled by default and should
  draw a dark panel plus 10 lines of text (`fps`, frame times, draw calls,
  free RAM/CDRAM/VRAM, scene state and the control list) via `stb_easy_font`.
  The owner reports only the sprite. Either the overlay is not drawn or it was
  not noticed; `ux0:data/RenPy-Vita/log.txt` will settle it because the frame
  loop logs stats every 2 seconds. Treat overlay text rendering as **suspected
  broken until verified**.
- input handling (stick move, L/R scale, Square/Circle opacity, Triangle debug,
  Start exit) — unverified.
- any benchmark numbers. No log has been read back, so
  `docs/benchmarks/renderer-baseline.md` still contains a plan, not
  measurements.

### 7g. Still unverified on hardware (as of 2026-11-15)

- CPython and the Cython module have not run on hardware.
- The stage probes and the `-na` repacked probes have not been run.
- Overlay text rendering and controller input on the renderer app.
- No performance numbers exist.

### 7h. One self-test app instead of six probes (2026-11-17)

The six probe VPKs each answered one question and each needed its own install
and its own log. Only two of them are genuine experiments that cannot be merged
— `stage_small_noq` and `stage_big` exist to be linked *differently*, so no
single binary can stand in for them. Everything else is ordinary code.

`RenPyVita-diagnostics.vpk` (`RPVT00001`, replacing the renderer VPK under the
same title id) therefore folds the rest into one launch:

| Section | Source | Replaces |
|---|---|---|
| `S1`/`S2` constructor markers, `S3` main-reached | `app/diagnostics.c` | the `S1`–`S3` part of `stage.log` |
| `S0` rebase detector, `S5` init-array bounds | `app/diagnostics.c` | the `S0`/`S5` part of `stage.log` |
| `S6` module segments, `S7` firmware, `S8` memory | `app/diagnostics.c` | `S6`–`S8` |
| 1/10/30/60/100-layer benchmark + variants | `app/app.c` | `docs/benchmarks` plan |
| summary table, then exit | `app/app.c` | — |

Design points worth recording:

- The constructors run inside `__libc_init_array()`, i.e. the exact window the
  hardware was dying in. They use only `sceIoMkdir`/`sceIoOpen`/`sceIoWrite`/
  `sceIoClose` and a hand-rolled `strlen`: no stdio, no malloc, no varargs.
- `startup.log` is truncated by the **first** constructor, so a run that reaches
  it cannot inherit the previous run's markers. `diagnostics_log_startup()`
  copies those lines into `log.txt`, so one file is complete once `main()` runs.
- `S5` reports the `__init_array` **bounds** but deliberately does not
  dereference the array. If relocations were missing and the kernel rebased the
  module, both `.data` words would still hold their link-time values and would
  point at unmapped memory; reading them would fault and destroy the evidence
  being collected. The count is a link-time constant and is sufficient.
- Each benchmark phase resets the frame-time window, so the median/p95 belong to
  that phase alone.
- `Select` aborts the sequence into manual control; `Start` exits early; the app
  exits by itself after the last phase (~22 s).

The built SELF has **24,060 relocation entries** (the broken probes had 138) and
ASLR enabled, so it exercises the same loader path the probes failed on.

**Status: not yet run on hardware.** It is built, packaged and verified
statically only.

What a pass would and would not establish:

- It *would* show that a program with proper relocation records starts and runs
  for 25 s on the console, leaving the link flags as the only difference from
  the crashing probes.
- It would *not* show that CPython runs. That still needs the probes rebuilt
  with `-Wl,-q`, which needs the CPython cross-build — the previous one lived in
  `/tmp` and was wiped.

### 7i. Probes rebuilt with correct relocations (2026-11-17) — host only

Rebuilding CPython 3.12.8 at a persistent path
(`$HOME/APP_DEV/Vita/build-cpython`, §1b and D-018) surfaced two more
defects, both now fixed and guarded:

1. **PIC helper archives.** `libmpdec.a` and `libexpat.a` were built with
   `-fPIC` (`$(CCSHARED)`), so their code addresses external symbols through
   the GOT. With `-Wl,-q`, the resolved GOT relocations (`R_ARM_BASE_PREL` 25,
   `R_ARM_GOT_BREL` 26) survive into the final ELF, and `vita-elf-create`
   refuses them: `Invalid relocation type 25!`. The renderer passes only
   because it does not link those archives; its ELF uses types 0/2/10/30/38/
   41/42/47/48 exclusively. Fix: strip `$(CCSHARED)` for the two archive
   targets (`build_cpython.sh`), verified by
   `tests/device/cpython_probe/check_no_got_relocs.sh` (D-024).
2. **`vita-elf-create -s` blinded the relocation guard.** The `-s` flag strips
   the VELF's section headers, so `arm-vita-eabi-readelf -S` saw no
   `.sce.rel` and the guard rejected a correct build. The scripts now use
   plain `vita-elf-create`, matching the stage-probe and CMake paths.

The probes were rebuilt from the same driver sources with the corrected
pipeline:

| Artifact | `.sce.rel` entries | Size | ASLR |
|---|---:|---:|---|
| `cpython_probe_RPVT00002.vpk` | **152,473** | 6,024,659 B | on |
| `cython_probe_RPVT00003.vpk` | **154,016** | 6,046,334 B | on |
| (the crashing 2026-11-15 probes) | 138 | 5.42 MB | — |

Both title IDs and the bundled `python312.zip` verified in the VPKs.

Also re-run after the rebuild, all at persistent paths:

- host driver check for the Cython probe (D-020):
  `RENPY_SRC`, `HOST_PYTHON`, `HOST_PYTHON_BUILD`, `CYTHON` under
  `$HOME/APP_DEV/Vita/build-cpython/…` — `host_probe.sh` **PASS**
  (`=== RESULT: PASS ===`, driver logic + `renpy.pydict` API verified on the
  host). `host_probe.sh` gained `HOST_PYTHON_BUILD` support and conditional
  `-lz -lbz2 -llzma -lcrypt`, needed by a `--disable-shared` host build.
- deterministic stdlib zip regenerated: 2,620,354 B, 518 files.

**Status: host build and host driver PASS. Not run on hardware.** This is now
the Phase 4 gate artifact; the 2026-11-15 crash artefacts (§7a–7f) are
superseded.

### 7l. Physical Vita — both probes PASS (2026-11-18, owner-run)

Logs supplied by the owner, unmodified, from runs on the console the same day.
The stale-log rule (delete before launch) was followed.

**CPython probe (`cpython-probe.log`):**

```text
=== RenPy-Vita CPython 3.12 probe ===
[ OK ] VitaSDK calls: process time 354823 us
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov 17 2026, 02:36:04) [GCC 15.2.0]
[ OK ] executed Python, text=renpy-332833500 (15 bytes utf-8)
[ OK ] imported extension module zlib
[ OK ] imported extension module _struct
[ OK ] PyMem_RawMalloc/Free 8388608 bytes
=== RESULT: PASS ===
```

**Cython probe (`cython-probe.log`):**

```text
=== RenPy-Vita Cython module probe ===
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov 17 2026, 02:36:04) [GCC 15.2.0]
[ OK ] imported renpy.pydict
[INFO] (old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})
[ OK ] renpy.pydict DictItems/find_changes
=== RESULT: PASS ===
```

**Phase 4 is therefore cleared on hardware:** CPython 3.12.8 initialises
(`Py_InitializeFromConfig` + frozen stdlib from the zip), executes Python with
the correct result, imports statically linked built-in extensions, allocates
and frees 8 MiB; and a real Ren'Py Cython module registers through
`PyImport_AppendInittab`, imports and computes the expected `DictItems`/
`find_changes` delta. This matches the Vita3K results from §6a/§6d, so the
emulator was a faithful predictor for this subsystem.

Also captured, but diagnostically misleading at first: the diagnostics app
(`RPVT00001`) did not reach the benchmark and did not exit on its own. Its log:

```text
[    0.006] RenPy-Vita 0.1.0 (RPVT00001) starting
[    0.012] startup: S1 ctor101-reached
[    0.013] startup: S2 ctor65535-reached
[    0.013] S3 main-reached (constructors: first=ran last=ran)
[    0.014] S0 imm_anchor=0x8104DCA9 reloc_anchor=0x8104DCA9 delta=0
[    0.024] S6 modid=0x40010001 name=RenPyVita
[    0.039] S6 seg0 vaddr=0x8104C000 memsz=0x000B3B14
[    0.045] S6 seg1 vaddr=0x81200000 memsz=0x0043AF64
[    0.058] S7 firmware=3.73 code=0x03730000
[    0.067] S8 memory available=1 size=16 ram_free=0x07500000 ...
[    0.090] shader compiler: ur0:data/libshacccg.suprx
[    2.960] renderer: vglInit failed
[  417.007] platform shutdown
```

Startup evidence reads perfectly: constructors ran, rebase delta **0**
(kernel kept the link address; relocations accepted), segments where we asked,
firmware 3.73, ~117 MiB CDRAM and ~27 MiB PHYCONT free, shader compiler found.
Then `vglInit failed` stalled everything.

### 7m. `vglInit` does not return success — root cause and fix

Pinned VitaGL `e119b3ec`, `source/vgl.c`: `vglInitWithCustomSizes` sets
`res_fallback = GL_TRUE` only when the requested resolution had to be clamped
to the display maximum (lines 246–252) and `return res_fallback;` (line 540).
On a normal 960×544 console a fully successful init returns `GL_FALSE`. The
header (`vitaGL.h` line 1204) documents no return semantics; upstream samples
never check it. The only genuine failure path is the double-init early-out
(`vgl.c:206-208`), unreachable because this project calls `vglInit` once.

Hardware evidence that init truly succeeded in the 7l run: the owner saw the
VitaGL splash, and `invoke_splashscreen()` runs only after GXM init, memory
pools, GXM context, display render target and the shader patcher have all
completed. The "failure" was our own success test at
`renderer/vitagl/renderer_vitagl.c`.

Fix (2026-11-18): log the return value with its meaning, proceed, and draw a
proof frame (`glClear` + swap) before anything depends on the pipeline. The
error screen stays reserved for a real inability to render.

This finding also weakens the §7f claim that the renderer app "renders" on
hardware. The old app never auto-exited (by design), and the same code path
would have shown the error screen if `vglInit` had failed there too — so the
November 15 report may describe the VitaGL splash rather than the application
frame. When asked (2026-11-18) whether the sprite had responded to the stick
and triggers at the Nov 15 run, the owner confirmed inputs were never tried —
the run was observed, not interacted with — so that report stays unverified
and the fixed build below is the first real on-device rendering test.

### 7n. Second diagnostics run (2026-11-18): texture upload "failed" — queued-error misattribution

The rebuilt app got past §7m's defect and produced clean evidence:

```text
[    2.947] renderer: vglInit returned 0 (0 = normal full-resolution init, ...)
[    2.958] renderer: VitaGL initialised, 960x544, legacy pool 1 MiB
[    2.968] GL_VENDOR: Rinnegatamante
[    2.978] GL_RENDERER: SGX543MP4+
[    2.990] GL_VERSION: OpenGL ES 2.0 VitaGL
[    3.024] GL_EXTENSIONS: ...
[    4.050] renderer: proof frame drawn (clear + swap)
[    4.238] asset: loaded app0:assets/background.jpg: 960x544, 3 source channel(s), 2088960 decoded bytes
[    4.262] renderer: glTexImage2D(960x544) failed: 0x0500
[    4.274] app: texture upload failed for app0:assets/background.jpg
```

`0x0500` is `GL_INVALID_ENUM` — initially misread as out-of-memory, which is
0x0505; errors are now logged by name in addition to hex. Tracing the pinned
VitaGL source: `glPixelStorei` there supports only `GL_UNPACK_ROW_LENGTH`
(`source/textures.c:1711`) and raises `GL_INVALID_ENUM` for anything else —
and `renderer_init` called `glPixelStorei(GL_UNPACK_ALIGNMENT, 1)`. GL errors
*queue*: `glGetError` pops the oldest, so that stale init error surfaced at
the program's first error check, after `glTexImage2D` in
`renderer_texture_create`, making a healthy upload look broken. The upload
itself (`GL_RGBA` + `GL_UNSIGNED_BYTE`) is a `fast_store` path VitaGL
supports outright.

Every texture-upload "failure" in every build so far, including the "asset
could not be loaded" screen, was this misattribution — not a driver or asset
problem. The owner described the display between proof frame and error
screen as black noise resolving over ~30 s, which is consistent with the
display outputting the freshly-cleared frame while the error screen drew over
it.

Fix (same day): remove the unsupported call, add
`gl_clear_gl_errors()`/`gl_log_pending_errors()` so the queue is drained and
logged before any status check, and name errors in the log.

Also note for the record: the §7f "renderer renders" observation and this
run's visual are now jointly explained — the app most likely never drew an
application frame on hardware before this fix.

### 7p. Physical Vita — diagnostics run COMPLETE, all 8 phases (2026-11-18)

Owner-run after the §7n fix. The full self-test sequence executed and the app
**exited by itself** as designed (26.6 s). Log archived at
`docs/logs/2026-11-18/diagnostics-log.txt`.

Startup evidence (all verified):

- constructors ran (`S1`/`S2`), `main` reached, rebase **delta 0**, segments
  where requested, firmware 3.73, shader compiler found;
- `vglInit` returned 0 (normal full-resolution init — the §7m semantics);
- GL capabilities read: SGX543MP4+, OpenGL ES 2.0 VitaGL, max texture 4096;
- proof frame drawn;
- all four test assets decoded and uploaded: 960x544 JPEG background,
  256x256 RGBA sprite, 256x256 opaque sprite, 512x512 JPEG photo (3.5 MiB
  decoded total), no GL errors pending at any check.

Benchmark results are recorded in `docs/benchmarks/renderer-baseline.md`.
Headlines:

- **Every scene up to 100 layers runs at ~60 FPS, vsync-limited** (median
  16.66 ms = exactly one 60 Hz frame; CPU submit 2.4–3.1 ms; 15 draw calls
  per frame including overlay text). 100 fully animated layers cost the same
  as 1 layer, within measurement noise.
- **100 layers of a 512x512 texture is the first real workload**: exactly 2
  vsync frames median (33.35 ms), p95 50 ms, ~27 FPS — fill-rate bound.
- **Overlay text rendering confirmed working** on hardware (draws=15/frame
  includes ~11 text quads).
- Memory after default `vglInit`: user RAM 15 MiB free (from 122.7 MB),
  CDRAM pool fully consumed by VitaGL (72.9 MiB still free inside it),
  PHYCONT fully consumed. This must be re-tuned before Python shares the
  pool.

Renderer milestone status: **implemented, tested on Vita**.

### 7q. Still unverified on hardware

- Controller input in manual mode (the automatic run never exercised it).
- Sustained/long-session behaviour, memory high-water, suspend/resume — the
  3 s phases are short by design; the 30-minute run is still pending.
- Render-to-texture / framebuffer capability table (AGENTS.md renderer
  requirements beyond this spike).
- Everything downstream of Python init: the interpreter runs, but no Ren'Py
  engine code has executed on the console yet.

### 7r. Physical Vita — pools re-tuned AND Python runs inside the app (2026-11-18)

Owner-run of the fused build (commit 90e7aa1). Log archived at
`docs/logs/2026-11-18/fusion-log.txt`. Two questions were pending; one was
answered completely, one almost:

**1. D-027 pool re-tune: verified, with zero performance cost.**

| Metric | §7p (default init) | §7r (explicit pools) |
|---|---|---|
| user RAM free after init | 15.0 MiB | **93.0 MiB** |
| PHYCONT free after init | 0 B | 24.0 MiB |
| CDRAM pool free (inside VitaGL) | 72.9 MiB | 40.9 MiB (of 96 MiB) |
| benchmark phases 1–8 | all vsync 16.66 ms | **identical** |

Every phase reproduced the §7p baseline exactly (16.66 ms median through 100
layers; large-tex 33.35 ms / p95 50.07 / ~25 FPS). Shrinking the GL pools
cost nothing measurable. The launch `ram_free` is 116.4 MB (vs 122.7) simply
because the image now contains CPython (segments: 6.3 MB text, 5.4 MB data;
init_array count 9).

**2. Phase 2/4 fusion: SUBSTANTIALLY PASSED — one self-check defect (ours).**

```text
[   24.835] selftest: phase 9 python-in-app starting
[   24.841] python: phase 9 start, user ram free=97517568       ← 93.0 MiB claim confirmed
[   24.851] python: [1/7] registered built-in modules renpy, renpy.pydict
[   24.864] python: found stdlib app0:/python312.zip            ← VPK-packaged stdlib works
[   25.566] python: [3/7] initialised, Python 3.12.8 ... [GCC 15.2.0]
[   25.580] python: [4/7] executed Python, text=renpy-vita-332833500   ← real compute, correct value
[   25.602] python: [5/7] imported renpy.pydict
[   25.616] python: [5/7] DictItems/find_changes check passed   ← Cython module works in-process
[   25.647] python: FAIL allocated block did not retain its pattern
[   25.654] app: python phase 9 FAIL; exiting
```

The interpreter and the renderer now demonstrably share one process on
hardware: init took 0.69 s, the executed Python produced exactly the expected
value, and the pinned Ren'Py Cython module imported and computed a store
delta — all after the full 8-phase render benchmark ran and renderer
shutdown. The only failure is the phase-6 verification I added when adapting
the probe: an XOR-of-sampled-pages check, which is mathematically incapable
of passing (XOR over an even count of the same byte value is 0). The 7l
probe it was adapted from does no read-back at all (memset, free, done) and
passed on this hardware. The allocation itself succeeded — NULL was ruled
out one line earlier. Fixed to a per-byte mismatch count; repackaged.

New facts established:

- CPython 3.12.8 in-process init: ~0.69 s on hardware.
- `PyMem_RawMalloc(8 MiB)` succeeds with 93 MiB user RAM free after GL init.
- The stage-1 stats windows show higher medians on phase start (28.2 → 16.18
  ms on the very first window; 22–27 ms on later phase starts) — same
  warm-up pattern as §7p, now seen fresh in each phase's first window.

### 7s. Pending run: phase 9 re-run (check fix only)

Rebuilt and repackaged after the §7r record below (commit 8404c38); the only
changed behaviour was the phase-6 check.

### 7t. Physical Vita — full self-test COMPLETE including phase 9 (2026-11-18)

Owner-run of the fixed build. Log archived at
`docs/logs/2026-11-18/fusion-pass-log.txt`. Result: **every phase PASS,
exit by itself at 25.7 s.**

- Phases 1–8 reproduced the 7p/7r baselines exactly (16.66 ms medians;
  large-tex 33.37 ms / p95 50.06 / 25.1 FPS).
- Phase 9 completed the sequence the §7r run had cut short:

```text
python: [6/7] PyMem_RawMalloc 8 MiB write-read-verified and freed
python: [7/7] done, user ram 97517568 -> 97517568 bytes
python: RESULT: PASS
app: python phase 9 PASS; exiting
```

`[7/7]` reporting identical free user RAM before and after (93.0 MiB) is the
first direct evidence that the in-app interpreter returns its allocations.

**Milestone status: the Phase 2/4 fusion gate is CLEARED on hardware** —
one application runs startup diagnostics + 8-phase renderer benchmark +
CPython init + Python execution + pinned-Ren'Py-Cython-module store check +
allocator verification, in a single process, on a physical Vita. What this
is NOT: the Ren'Py engine; no `.rpyc`/`.rpa` is read on the device yet.

### 7v. Phase 10 build record (device run followed in §7w)

Built and packaged after §7t (commit `3f000a5`). What the phase does:

1. `app0:assets/fixture_script.rpyc` (synthetic, RPYC2, slots 1+2) must
   parse, decompress its script slot (slot 2 preferred, matching upstream),
   and show a protocol-5 pickle header — structural only, never unpickled.
   The C reader is the same code cross-checked on host against
   `tools/rpyc.container` (9 tests, including five table-corruption cases,
   corrupt zlib, truncated stream and a decompression-bomb bound).
2. `app0:assets/fixture_script_corrupt.rpyc` must be **rejected**; if the
   reader accepts it, phase 10 fails.

### 7w. Physical Vita — phase 10 .rpyc container PASS (2026-11-18)

Owner-run of the phase-10 build. Log archived at
`docs/logs/2026-11-18/rpyc-phase-log.txt`. Phases 1–9 reproduced their
established results, and the new phase did exactly what the host tests
predicted:

```text
rpyc: valid: format=rpyc2 size=222 slots=2 digest=1 warnings=0
rpyc: valid slot 1: offset=46 length=80
rpyc: valid slot 2: offset=126 length=80
rpyc: valid: slot 2 decompressed to 77 bytes (trailing 0), pickle-5 header verified
rpyc: corrupt: rejected as expected: slot is not a valid zlib stream (-11)
rpyc: RESULT: PASS
app: python phase 9 PASS; rpyc phase 10 PASS; exiting
```

On-device evidence now covers: RPYC2 header and slot-table parsing, slot
selection matching upstream's preference (2 then 1), bounded zlib
decompression producing the exact payload size the host reader computes
(77 bytes, no trailing data), the structural pickle-protocol check, and —
the important direction — a corrupted container **rejected** by the same
code path. The C reader and the Python reader agree byte-for-byte on the
same fixtures across host and device.

This is container-level reading, not script loading: no pickle is
unpickled, no Ren'Py class is instantiated, and no game file has been
touched. The next milestone takes the loaded payload toward the upstream
loader.

### 7x. Still unverified on hardware

- Controller input in manual mode (the automatic runs never exercised it).
- Sustained/long-session behaviour, memory high-water, suspend/resume — the
  ~26 s runs are short by design; the 30-minute run is still pending (a
  phase-9 loop plus longer render windows would make one run cover this).
- Render-to-texture / framebuffer capability table (AGENTS.md renderer
  requirements beyond this spike).
- Ren'Py engine code: `renpy/__init__.py`, `renpy.object` and `renpy.ast` now
  import on the console and a payload loads into `renpy.ast.Say`/`Menu`
  (§7z), but no statement has executed and `renpy/script.py` is not involved.

### 7y. Phase 11, first run — FAILED; root cause found (`site.main()` rewrote `sys.path`)

Run: 2026-11-18, physical Vita (3.73), VPK 7,458,958 bytes. Log:
`docs/logs/2026-11-18/phase11-first-run-log.txt`.

Phases 1-8 (renderer benchmark) and phase 10 (`.rpyc` container) passed
unchanged. Phase 9 failed at the first import that needed the zip:

```
python: [1/7] registered built-in modules renpy.pydict, renpy.cslots, renpy.astsupport
python: found stdlib app0:/python312.zip
python: [2/7] config with 1 stdlib search path(s)
python: found renpy package app0:/renpy.zip
python: [3/7] initialised, Python 3.12.8 ...
python: [4/7] executed Python, text=renpy-vita-332833500
python: FAIL import renpy.pydict: exception raised
python:   type=ModuleNotFoundError
python:   value=No module named 'renpy'
```

Note what is *missing*: no traceback frames, even though the logger had just
been changed to print them. That absence was the clue.

**Root cause.** `site.py` ends with

```python
# Prevent extending of sys.path when python was started with -S and
# site is imported later.
if not sys.flags.no_site:
    main()
```

`Py_InitializeFromConfig` imports the frozen `site` module, so `main()` runs
during initialisation, and `main()` calls `removeduppaths()`:

```python
dir, dircase = makepath(dir)          # makepath -> os.path.abspath(dir)
```

`posixpath.isabs("app0:/renpy.zip")` is **False** (the string does not start
with `/`), so `os.path.abspath()` prefixes the current directory and the entry
becomes `/app0:/renpy.zip`. Both zips were rewritten that way. Because
`encodings` is imported *before* `site.main()` runs, initialisation still
succeeded; every later import then failed, which is why `import renpy` said
"No module named 'renpy'" and why `import traceback` also failed - the logger
had no frames to print because the module it used to format them was
unimportable for the same reason.

Verified on the host against the device's own stdlib source
(`python312.zip`, `site.py` line 635) and reproduced directly:
`posixpath.abspath("app0:/renpy.zip") == "/app0:/renpy.zip"` when the cwd is
`/`. Host rehearsals never caught it because their paths were already absolute
and real.

**Fix (D-029).** `config.site_import = 0` (`-S`) so `site.main()` never runs
and `sys.flags.no_site` keeps it from running if `site` is imported later
(upstream `renpy/__init__.py` does import it; importing is harmless, `main()`
is what rewrites the path). On top of that, after initialisation the app
replaces `sys.path` with the exact list of paths it validated and clears
`sys.path_importer_cache`, so the effect is checked rather than the flag
trusted (D-025).

Two logging defects found in the same run, both fixed:

- The failure logger called `PyImport_ImportModule("traceback")`. When the
  import system is what broke, that import fails too and the traceback is
  silently lost. The logger now walks `tb_frame`/`tb_lineno`/`f_code`
  directly and needs no imports.
- Nothing logged what the interpreter could see. Phase 9 now logs `sys.path`,
  `sys.flags.no_site`, `os.getcwd()`, and for each zip the `os.stat` size and
  the `zipimporter` entry count, before the first import that depends on them.

Host tests for the trap: `tests/host/test_python_host_config.py` (10 tests)
asserts the `isabs`/`abspath`/`makepath` behaviour, guards the `-S` setting and
the post-init re-assertion in the C source, and compiles *and executes* the
embedded diagnostic snippet so a syntax error cannot cost a device run.

### 7z. Phase 11 — PASS on device (upstream package + whitelisted unpickling)

Run: 2026-11-18, physical Vita (3.73), VPK 7,461,242 bytes. Log:
`docs/logs/2026-11-18/phase11-pass-log.txt`. All three phases passed and the
app exited on its own after 36.55 s.

Phase 9 (the environment lines are new since §7y and are the point):

```
python: [3/7] initialised, Python 3.12.8 ...
python: env sys.path=['app0:/python312.zip', 'app0:/renpy.zip']
python: env sys.flags.no_site=1
python: env cwd='app0:'
python: env stat app0:/python312.zip size=2620354
python: env zipimporter app0:/python312.zip entries=518
python: env stat app0:/renpy.zip size=840133
python: env zipimporter app0:/renpy.zip entries=165
python: [4/7] executed Python, text=renpy-vita-332833500
python: [5/7] imported renpy.pydict
python: [5/7] DictItems/find_changes check passed
python: [6/7] PyMem_RawMalloc 8 MiB write-read-verified and freed
python: RESULT: PASS
```

The `cwd='app0:'` line closes §7y: the working directory is the app mount, so
`site.main()`'s `abspath()` would have rewritten the entries to
`app0:/app0:/python312.zip` and `app0:/app0:/renpy.zip` (join inserts a
separator; `normpath` keeps it). The `-S` fix leaves them intact, and the
`zipimporter` counts are the first hardware proof that the interpreter itself
can read both archives.

Phase 10 unchanged: valid container parsed, corrupt one rejected.

Phase 11:

```
renpy: [1/6] imported renpy from renpy.zip: Ren'Py 8.5.3.26051504+unofficial (script_version=5003000)
renpy: [2/6] imported renpy.object
renpy: [3/6] imported renpy.ast, Say and Menu are classes
renpy: [4/6] loaded app0:/renpy_check.py
renpy: [5/6] payload unpickled: version=5003000 types=Say,Menu
renpy: [6/6] hostile payload (os.system): refused
renpy: phase 11 RESULT: PASS
app: python phase 9 PASS; rpyc phase 10 PASS; renpy phase 11 PASS; exiting
```

What is now established on hardware:

- upstream `renpy/__init__.py` executes on the Vita (it imports `platform`,
  `site` and `renpy.compat.pickle`) and reports the pinned revision
  `8.5.3.26051504+unofficial`, `script_version=5003000`;
- `renpy.object` then `renpy.ast` import, with `Say` and `Menu` as real
  classes;
- a `.rpyc` payload decompressed by our C reader unpickles into those real
  upstream classes;
- the `renpy.*`-only whitelist refuses an `os.system()` payload.

#### Measured cost: source compilation from the zip

| Step | Time |
|---|---|
| Phase 9 total (was 0.92 s in §7t) | **9.77 s** |
| `import renpy.pydict` (compiles `renpy/__init__.py`, `renpy/compat/*`, `platform.py`) | **8.78 s** |
| `renpy.object` + `renpy.ast` | **1.58 s** |
| Phase 10 | 0.19 s |
| Phase 11 total | 1.79 s |
| Whole run | 36.55 s |

The zip carried source only, so every module was compiled to bytecode on
every launch (`config.write_bytecode = 0`, and zipimport cannot cache into a
read-only archive anyway). Importing the full engine would multiply this, so
precompiled `.pyc` entries are now shipped instead (§7aa).

What this does **not** claim: no statement is executed, no game file is
opened, and `renpy/script.py` is not involved. Loading a real game's
compiled script is the next milestone.

### 7aa. Physical Vita — precompiled bytecode in `renpy.zip`: PASS (2026-11-19)

Run: 2026-11-19, physical Vita (3.73), VPK 9,014,520 bytes, sha256
`f36faef7b5fa7f63bbb7425a95efd2777213bee36ecf6a9ff2889025989d661a`. Log:
`docs/logs/2026-11-19/phase11-bytecode-log.txt`. All phases PASS, exit 0,
34.98 s total (was 36.55 s in §7z).

The observable proof that the bytecode is what zipimport uses:

```
python: [3/7] initialised, Python 3.12.8 ... (0.58 s)
python: env zipimporter app0:/renpy.zip entries=330
python: [5/7] imported renpy.pydict in 8.29 s
python: [5/7] renpy.__file__=app0:/renpy.zip/renpy/__init__.pyc
...
renpy: [1/6] imported renpy from renpy.zip in 0.00 s: Ren'Py 8.5.3.26051504+unofficial (script_version=5003000)
renpy: [1/6] renpy.__file__=app0:/renpy.zip/renpy/__init__.pyc
renpy: RESULT: PASS (0.44 s)
app: python phase 9 PASS; rpyc phase 10 PASS; renpy phase 11 PASS; exiting
```

| Step | §7z (source only) | §7aa (bytecode) |
|---|---|---|
| Phase 9 total | 9.77 s | 9.43 s |
| `import renpy.pydict` | 8.78 s | 8.29 s |
| Phase 11 total | 1.79 s | 0.44 s |
| Whole run | 36.55 s | 34.98 s |

The saving is much smaller than a compilation-time estimate suggests: only
about 0.5 s of the 8.78 s was bytecode compilation. The rest is module-body
execution, dominated on the host by `typing` (~53 % of `renpy`'s import time)
and by `renpy.compat.pickle` pulling in `ast`/`re`/`pickle` (~30 %). Host
`-X importtime` for the same archive: `renpy` 24.7 ms in total, `typing`
13.0 ms — the Vita is roughly 340× slower on the same work.

The bytecode stays: it removes a per-launch compile of every module and cut
phase 11 from 1.79 s to 0.44 s at no runtime cost. Reducing the remaining
8.29 s needs a different lever (dropping or deferring `typing`, or a frozen
minimal `renpy` bootstrap), which is a separate milestone.

### 7ab. Physical Vita — phase 12 upstream `.rpyc` loader: PASS (2026-11-19)

Run: 2026-11-19, physical Vita (3.73), VPK 9,018,617 bytes, sha256
`3b53cfb74beb7dd0b203477542994f845af6c73195fb335d8e37db2c7f4943cd`. Log:
`docs/logs/2026-11-19/phase12-pass-log.txt`. All four phases PASS, exit 0,
37.04 s total, no `FAIL` line anywhere in the log.

Phase 12:

```
script: phase 12 container read start
script: app0:assets/fixture_script_ast.rpyc 290 bytes raw
script: app0:assets/fixture_script_hostile.rpyc 184 bytes raw
script: renpy.script version=5003000 format=rpyc2 slot=2
script: payload version=5003000 statements=2 types=Say,Menu
script: hostile payload (os.system): refused
script: hostile detail: blocked global os.system
script: RESULT: PASS (1.96 s)
renpy: phase 12 RESULT: PASS
app: python phase 9 PASS; rpyc phase 10 PASS; renpy phase 11 PASS; script phase 12 PASS; exiting
```

What is now established on hardware:

- upstream `renpy.script` imports on the Vita and reports the pinned
  `script_version=5003000`;
- `Script.read_rpyc_data()` — the engine's own container parser, not ours —
  accepts both fixtures, finds slot 2 and decompresses it;
- the slot unpickles into real `renpy.ast.Say`/`Menu` through a subclass of
  `renpy.compat.pickle.Unpickler`, so upstream's `datetime`/`_ast` rewriting
  is preserved while the whitelist still applies;
- the same hostile container is refused both as the script argument and as
  the hostile argument, with `blocked global os.system`;
- the import order `renpy.object` → `renpy.ast` → `renpy.script` holds on a
  fresh interpreter.

Measured cost (whole run 37.04 s):

| Step | Time |
|---|---|
| Phase 9 total | 9.38 s |
| `import renpy.pydict` | 8.30 s |
| Phase 11 total | 0.46 s |
| Phase 12 total | **1.96 s** |
| — of which `import renpy.script` (incl. `hashlib`, `difflib`, `shutil`, `pickle`/`ast`) | **1.93 s** |

The loader itself (container parse + unpickle of two slots) is ~0.03 s; the
1.93 s is the `renpy.script` module body. That is a one-time cost per
process, and a real game would import it anyway.

Not claimed: no statement is executed, no engine state is created, and the
payload is not yet read from a game package through `renpy.loader`. The
decompression limit is still upstream's own (`zlib.decompress` with no output
cap); the 64 MiB cap in `platform_read_file` bounds the compressed file, not
the decompressed slot. A bounded reader is required before real game files are
accepted.

### 7ac. Physical Vita — phase 13 real compiler output and a bounded reader: PASS (2026-11-21)

Built after §7ab. **Run on hardware 2026-11-21** as part of the phase-14 VPK
(§7ad: 16,233,982 bytes, sha256 `062070ef…5f71`, firmware 3.73, stock
clocks). Log: `docs/logs/2026-11-21/phase14-first-run-log.txt` lines
170–184: every expected line below appeared exactly, slot 2 in 0.13 s, slot 1
in 0.12 s, bomb rejected with `-12`, `game: phase 13 RESULT: PASS`.
(The phase-13-only VPK, 9,022,280 bytes, `6edc95a7…`, was never run.)

Phases 10–12 used hand-built fixtures, so they proved "our reader and our
writer agree, and upstream accepts the result". Phase 13 removes the writer:
`tools/gen_real_rpyc_fixture.py` runs the pinned upstream parser
(`renpy.parser.parse` → `Script.assign_names` → `translation.restructure`) on
`tests/fixtures/game/script.rpy` and writes the container with upstream's
pickler. The device therefore loads genuine compiler output:

- slot 2 (what the engine prefers) is the transformed tree, where dialogue is
  `TranslateSay`;
- slot 1 is the raw tree (`Say`);
- both must report labels `start,next`, the dialogue
  `Hello from the fixture.`, a two-item menu (`Continue?` / `Stop.`) whose
  first item jumps to `next`.

The fixture is verified on the host before packaging (both slots read back
with upstream's reader; the digest matches the source) and is
byte-reproducible: statement names are seeded from a fixed timestamp so the
committed file does not change on every regeneration.

The run must show:

```
game: phase 13 real-script start
game: app0:assets/fixture_game.rpyc 1142 bytes format=rpyc2 slots=2 digest=1
game: slot 2 payload NNN bytes (trailing 0)
game: slot 2 version=5003000 statements=3 labels=start,next
game: slot 2 top=Label,Label,Return start=Scene,Show,TranslateSay,Menu
game: slot 2 say="Hello from the fixture." menu=2 [Continue?|Stop.] jump=next
game: slot 2 RESULT: PASS (N.NN s)
game: slot 1 payload NNN bytes (trailing 0)
game: slot 1 version=5003000 statements=3 labels=start,next
game: slot 1 top=Label,Label,Return start=Scene,Show,Say,Menu
game: slot 1 say="Hello from the fixture." menu=2 [Continue?|Stop.] jump=next
game: slot 1 RESULT: PASS (N.NN s)
game: bomb rejected as expected: slot decompresses past the safety cap (-12)
game: phase 13 RESULT: PASS
app: python phase 9 PASS; rpyc phase 10 PASS; renpy phase 11 PASS; script phase 12 PASS; real-script phase 13 PASS; exiting
```

Host evidence before the run: 257 host tests pass (1 skipped) with
`RENPY_VITA_BUILD` set. The C reader is cross-checked against the Python
reader on the real fixture, and rejects the bomb fixture at a 1 MiB cap
(`decerr -12`).

Not claimed: no statement is executed, no engine state is created, and the
file is still opened by path rather than through `renpy.loader`. The
decompressed payload is still unpickled by Python; the size bound is enforced
before that, in C.

### 7ad. Physical Vita — phase 14 first run: FAIL, one real cause (2026-11-21)

Built 2026-11-21; no device run yet. This VPK **also contains phase 13**, so
one run settles §7ac and §7ad. VPK 16,233,982 bytes, sha256
`062070ef82ec55b4059921cc68d50456c67f3fb99e2b6e18b7c7838366135f71`, copied
to the desktop as `RenPyVita-phase14-engine-import.vpk`.

What changed (D-033 … D-035):

- The app now links **all 60 upstream native modules** (list from upstream
  `setup.py`, `RENPY_STATIC=1`) as `librenpy_native.a`, registered with one
  `PyImport_ExtendInittab`, plus SDL2, SDL2_image, FFmpeg, harfbuzz,
  freetype, fribidi and their codecs. The three hand-picked objects of
  phases 11–13 (`pydict`, `cslots`, `astsupport`) are gone; phases 11–13 now
  import the same modules from the new library.
- `renpy.zip` adds `six`, `ecdsa` (uv.lock-pinned), the `_posixsubprocess`
  stand-in and the `renpy/gl2/assimp.py` overlay.
- Phase 14 imports each native module separately, then calls upstream
  `renpy.import_all()` (which runs `post_import()` and creates `store`). It
  logs every failure, not just the first, plus timing and heap use
  (`mallinfo`; "user ram free" cannot see Python's heap).

Expected shape of a PASS (numbers unknown until the run):

```
selftest: phase 14 engine-import starting
engine: phase 14 engine-import start, user ram free=N, heap in use=N arena=N
engine: slow import renpy.X: N.NN s            (only modules > 0.25 s)
engine: native modules: 60/60 imported in N.NN s
engine: renpy.import_all(): ok in N.NN s
engine: sys.modules: N total, N renpy.*; store names: N
engine: renpy.version: Ren'Py 8.5.3.26051504
engine: user ram free=N (delta N KiB); heap in use=N (delta N KiB) arena=N; N.NN s
engine: phase 14 RESULT: PASS
app: python phase 9 PASS; ... real-script phase 13 PASS; engine-import phase 14 PASS; exiting
```

A FAIL prints `engine: FAIL import <module>: <error>` per module and/or
`engine: FAIL renpy.import_all(): ...` followed by the last 24 traceback
lines. A hard crash (no `phase 14 RESULT` line) points at a native module's
init code; the last `engine:` line names the module being imported only if it
was slow, so a crash run needs `startup.log` too.

Host evidence before the run: 262 host tests pass (1 skipped) with
`RENPY_VITA_BUILD` set; a standalone link probe of the same libraries links
and passes `vita-elf-create`; a static import-closure analysis
(`modulefinder`, Vita builtin list) found `six`, `ecdsa` and
`_posixsubprocess` as the only unguarded missing modules, all now shipped.

Not claimed: importing is not running. No SDL video, GL context, audio
device, game directory or script execution is involved. The 8.5 s import
cost measured for `import renpy` alone (§7aa) will grow; this run measures by
how much.

**Result of the run (2026-11-21, firmware 3.73, stock clocks).** Log
`docs/logs/2026-11-21/phase14-first-run-log.txt` (sha256 `74e8f563…e7d4`),
`startup.log` shows a normal start. Phases 1–13 PASS; phase 14 FAIL:

```
engine: phase 14 engine-import start, user ram free=83886080, heap in use=5185344 arena=7200768
engine: FAIL import renpy.display.accelerator: AttributeError: module 'renpy' has no attribute 'style'
engine: FAIL import renpy.text.ftfont: AttributeError: module 'renpy' has no attribute 'error'
engine: FAIL import renpy.text.hbfont: AttributeError: module 'renpy' has no attribute 'error'
engine: native modules: 57/60 imported in 2.21 s
engine: FAIL renpy.import_all(): AttributeError: module 'os' has no attribute 'waitpid'
  File "app0:/renpy.zip/renpy/display/tts.py", line 29, in <module>  import subprocess
  File "app0:/python312.zip/subprocess.py", line 106, in <module>  _waitpid = os.waitpid
engine: renpy.import_all(): FAILED in 14.56 s
engine: user ram free=83886080 (delta 0 KiB); heap in use=13298400 (delta 7922 KiB) arena=15679488; 18.08 s
```

Analysis:

- **All 60 native modules initialise on hardware** - 57 imported, and the 3
  failures are a test artefact: the check imported modules alphabetically,
  *before* `import_all()`, and these three read `renpy.style` / `renpy.error`
  at import time, which upstream always imports first. No native init code
  crashed.
- **The one real cause:** the Vita `posix` module has no `waitpid`.
  `subprocess` selects its fork/exec path by platform name (`linux`), so the
  `_posixsubprocess` stand-in was not enough. Fixed in CPython itself:
  `third_party/patches/cpython-3.12.8-vita-subprocess.patch` makes
  `_can_fork_exec` also require `os.waitpid` (capability, not platform
  name), so CPython's own emscripten/wasi no-process path is taken. The
  stand-in is removed.
- `import_all()` got as far as `renpy.display.tts` (line 519 of ~595) in
  14.56 s; `import renpy` alone took 9.52 s (phase 9). Heap growth for the
  engine so far: 7.7 MiB.
- The larger ELF (16.8 MiB text segment) costs ~13 MiB of free user RAM
  outside the heap (83.9 MiB at phase 9, was 97.5 MiB in §7ab).

### 7ae. Physical Vita — phase 14 PASS: the complete upstream engine imports (2026-11-21)

Built 2026-11-21. VPK 20,475,622 bytes, sha256
`062e3a6b07fda7b57f7e947738c92ca481741e754f064439c8a98958300fa433`,
desktop name `RenPyVita-phase14b.vpk`.

Changes since §7ad:

1. CPython subprocess patch (above); `_posixsubprocess` stand-in removed.
2. Phase 14 now runs `renpy.import_all()` first and then confirms every
   native module is loaded (reports any module `import_all` did not reach).
3. `python312.zip` now carries 3.12 bytecode for all 512 stdlib modules
   (`make_stdlib_zip.py --bytecode-python`, same emitter as renpy.zip,
   `co_filename` = `app0:/python312.zip/...`). Until now the Vita recompiled
   every stdlib module it imported on every launch. Expect phase 9's
   "imported renpy.pydict in 9.52 s" to drop.

Host-twin evidence (`tests/device/renpy_native/build_host_twin.sh`: same
generated C, same `renpy.zip`, pinned host CPython 3.12.8, `os.waitpid`
removed to match the device):

```
engine: renpy.import_all(): ok in 0.49 s
engine: native modules: 60/60 loaded (60 by import_all), 0.00 s for the rest
engine: sys.modules: 419 total, 221 renpy.*; store names: 209
engine: renpy.version: Ren'Py 8.5.3.26051504+unofficial
engine: RESULT: PASS
```

Expected on device: the same lines with device timings, then
`engine: phase 14 RESULT: PASS` and all phases PASS. A host-twin pass is not
a device pass.

**Result (2026-11-21 02:30, firmware 3.73, stock clocks):** all phases PASS,
exit 0. Log `docs/logs/2026-11-21/phase14b-pass-log.txt`, unmodified.

```
python: [5/7] imported renpy.pydict in 1.81 s
engine: phase 14 engine-import start, user ram free=83886080, heap in use=4899992 arena=7036928
engine: renpy.import_all(): ok in 10.84 s
engine: native modules: 60/60 loaded (60 by import_all), 0.00 s for the rest
engine: sys.modules: 422 total, 221 renpy.*; store names: 209
engine: renpy.version: Ren'Py 8.5.3.26051504+unofficial
engine: user ram free=83886080 (delta 0 KiB); heap in use=17781576 (delta 12579 KiB) arena=18747392; 11.20 s
engine: phase 14 RESULT: PASS
app: python phase 9 PASS; rpyc phase 10 PASS; renpy phase 11 PASS; script phase 12 PASS; real-script phase 13 PASS; engine-import phase 14 PASS; exiting
```

Measured:

| | §7ad (stdlib source) | §7ae (stdlib bytecode) |
|---|---:|---:|
| `import renpy` (phase 9) | 9.52 s | **1.81 s** |
| phase 12 upstream `.rpyc` parse | 1.90 s | 0.51 s |
| `renpy.import_all()` | (failed at 14.56 s) | **10.84 s** complete |
| Python heap for the whole engine | — | 12.3 MiB (17.0 MiB in use total) |

The device matches the host twin exactly in what matters (60/60 via
`import_all`, 209 store names, same version); `sys.modules` differs by 3
(422 vs 419).

What this proves: the unmodified upstream Ren'Py 8.5.3 engine - all Python
modules and all 60 native modules - imports and initialises on a PS Vita
with 12 MiB of heap. What it does not prove: no display, GL context, audio,
game directory, script execution or frame was involved. `import_all()` at
10.8 s (stock 333 MHz) is the main remaining start-up cost.

### 7af. Physical Vita — phase 15 PASS: Ren'Py's display layer on VitaGL (2026-11-21)

Built 2026-11-21. VPK 20,500,646 bytes, sha256
`7ae5060d16d0fe43db8a72bca7b2697e8346e4e7ee1653760618365fe058abbc`,
desktop name `RenPyVita-phase15-gl.vpk`. Decision D-037.

Phase 15, after phase 14's `import_all()`:

1. `renpy.pygame.display.set_mode((960, 544), OPENGL | DOUBLEBUF)` with the
   attributes `GL2Draw.select_gl_attributes(gles=True)` requests; the context
   comes from VitaGL through `renderer/vitagl/sdl_gl_bridge.c`.
2. `renpy.uguu.gl.load()`; missing functions judged against upstream's
   `renpy.gl2.gl2functions.required_functions` (58).
3. 90 frames: red, green, blue (~0.5 s each) cleared and swapped through
   Ren'Py's own `flip()`. **Visible on the console.**
4. Upstream `renpy/common/_shaders.rpym` (shipped unmodified as
   `assets/_shaders.rpym`) registers the 11 built-in shader parts; 12
   combinations are generated by upstream `ShaderCache` and compiled + linked
   by upstream `gl2shader.Program` on VitaGL's GLSL translator.

Host-twin evidence (desktop GL via Mesa llvmpipe, not VitaGL):

```
engine: window: size=(960, 544) drawable=(960, 544) opengl=True (0.11 s)
engine: uguu: 198 GL entry points resolved; required 58, missing 0
engine: frames: 15 cleared+swapped (red, green, blue), median 1.97 ms, max 3.12 ms, glGetError=0x0000
engine: shader parts registered: 11
engine: shaders: 12/12 compiled
engine: RESULT: PASS
```

The host run proves the Python side (window flow, loader, shader generation
and the `_shaders.rpym` extraction - which it caught a bug in). It proves
nothing about VitaGL: which of the 58 functions `vglGetProcAddress`
provides, whether the GLSL translator accepts Ren'Py's `#version 100`
shaders (precision blocks, `texture2D` with bias, loops in `renpy.blur`),
and compile time per shader on the Vita are exactly what this run measures.

Expected device lines: `gl: window: ... opengl=True`, `gl: uguu: N GL entry
points resolved; required 58, missing 0`, `gl: frames: 90 ...
glGetError=0x0000`, `gl: shaders: 12/12 compiled`, `gl: phase 15 RESULT:
PASS`.

**Result (2026-11-21 02:53, firmware 3.73, stock clocks):** all phases PASS,
exit 0. Log `docs/logs/2026-11-21/phase15-pass-log.txt`, unmodified. **The
owner saw the red, green and blue full-screen frames on the console.**

```
glbridge: SDL_CreateWindow 960x544 flags=0x0000000a (OPENGL stripped, served by VitaGL) -> 0x82c2dbb8
glbridge: SDL_GL_CreateContext -> VitaGL context, drawable 960x544
gl: window: size=(960, 544) drawable=(960, 544) opengl=True (0.03 s)
gl: uguu: 141 GL entry points resolved; required 58, missing 0
gl: GL_VERSION='OpenGL ES 2.0 VitaGL' GL_SHADING_LANGUAGE_VERSION='1.00 ES'
gl: frames: 90 cleared+swapped (red, green, blue), median 16.68 ms, max 16.75 ms, glGetError=0x0000
gl: shader renpy.geometry: compiled+linked in 0.450 s
  ... (11 more, 0.436 - 0.507 s each; renpy.blur 0.832 s)
gl: shaders: 12/12 compiled
gl: heap in use=20230728 (delta 2383 KiB); 8.09 s
gl: phase 15 RESULT: PASS
```

Measured facts:

- Every GL function upstream Ren'Py requires exists in the pinned VitaGL
  (141 of the names Ren'Py asks for resolve).
- Ren'Py's own `flip()` runs at exactly the 60 Hz vblank (median 16.68 ms).
- VitaGL's GLSL translator + `libshacccg` accept all of Ren'Py's built-in
  shaders, including `texture2D` with LOD bias and the loop in
  `renpy.blur`.
- **Shader compilation costs ~0.45-0.5 s per program on the console**
  (0.83 s for blur; 6.1 s for the 12). Ren'Py recompiles every shader in
  `cache/shaders.txt` at start-up, so this becomes a start-up cost per game.
  Candidate fixes, not yet evaluated: VitaGL's own on-disk shader cache build
  option, or `GL_ARB_get_program_binary` (advertised by VitaGL) behind the
  bridge. Milestone 19.
- (Log lines from Python are emitted when the phase returns, so their
  timestamps cluster at the end; the durations inside the lines are the
  measurements.)

Not proven: drawing through `GL2Draw` (textures, meshes, FBOs, render to
texture), text rendering, input through SDL events, or a running game.

### 7ag. Device run: phase 16 — FAIL (Python threads had 4 KiB stacks)

Built 2026-11-21. VPK 23,249,064 bytes, sha256 `e0fb0c3670da4915a7c1907e625c3bf6a10137a5c9c9457c690c2f6558cfb3ac`, desktop name
`RenPyVita-phase16-boot.vpk`. Decision D-038.

Sequence: phases 1–13 as before, then **phase 16** (phases 14/15 are not run
in this launch; the boot performs both, D-038). Phase 16 copies
`app0:/fixture/boot_game` to `ux0:data/RenPy-Vita/games/boot_game` and runs
upstream `renpy.py` → `renpy.bootstrap` on it with the gles2 renderer. The
fixture (`tests/fixtures/boot_game`, 1280x720) shows a blue background, an
orange card with the text "RenPy-Vita" (dissolve), the line *"Hello from
RenPy-Vita. This line is drawn by the real Ren'Py engine."* for 3 s, then
quits by itself.

Host-twin evidence, exact device entry point (`run_boot_fixture`) in a
sandbox with directories named `app0:` / `ux0:data` and device-path rules:

```
engine: fixture copied to ux0:data/RenPy-Vita/games/boot_game in 0.00 s
engine: boot: renpy.py main() for ux0:data/RenPy-Vita/games/boot_game (renderer gles2)
engine: boot: game returned exit status 0 after 5.71 s
engine:   Loading script took 577 ms
engine:   Screen sizes: virtual=(1280, 720) physical=(1280, 720) drawable=(1280, 720)
engine: mark: BOOT-FIXTURE: label start reached
engine: mark: BOOT-FIXTURE: scene shown
engine: mark: BOOT-FIXTURE: dialogue shown
engine: RESULT: PASS
```

Nothing was written under `app0:`. Expected on device: the same marks,
`boot: phase 16 RESULT: PASS`, and on screen the scene and dialogue line.
Untested until this run: Python threads (Ren'Py starts several), SDL audio
and input initialisation on the Vita, texture upload / render-to-texture
(dissolve) / text through GL2Draw on VitaGL, and the device time of every
start-up step (Ren'Py's own `log.txt` is copied into our log).

**Device result (2026-11-21, physical Vita, fw 3.73):** phases 1–13 PASS as
before; the app froze and crashed right after `boot: phase 16 boot-fixture
start` (log ends there; the boot reports its lines only on return). Logs:
`docs/logs/2026-11-21/phase16-crash-*`. The core dump
(`psp2core-1795257745-0x00059f3da9-eboot.bin.psp2dmp`, kept on the owner's PC)
was parsed with xyzz/vita-parse-core against the unstripped ELF
(`phase16-crash-core-parsed.txt`):

- crashed thread: a `pthread` (not the main thread `RPVT00001`), data abort
  at `strlen+4`, the instruction `strd r4, r5, [sp, #-8]!`, i.e. the first
  stack push faulted; caller newlib `__resolve_path`, which keeps a 1 KiB
  path buffer on the stack; no memory mapped around SP. A stack overflow.
- root cause, from the linked code: CPython's `PyThread_start_new_thread`
  always passes a `pthread_attr_t` and only calls `pthread_attr_setstacksize`
  when `THREAD_STACK_SIZE` is non-zero (it is 0 by default).
  `pthread_attr_init` in the Vita's pthread-embedded leaves stack size 0, and
  `pte_osThreadCreate` raises anything below 4096 to 4096
  (`cmp r7, #4096; movlt r3, #4096` before `sceKernelCreateThread`). Every
  Python thread therefore had a **4 KiB** stack. (Without attrs it would
  have been 32 KiB, `_pthread_stack_default_user` unset.) Ren'Py starts
  background threads during start-up; the first one died on its first file
  path. The host twin cannot show this: Linux threads get 8 MiB.
- fix: `third_party/patches/cpython-3.12.8-vita-threadstack.patch` sets
  `THREAD_STACK_SIZE 0x100000` (1 MiB) for `__vita__`, next to CPython's own
  FreeBSD/AIX/VxWorks entries (VxWorks uses the same value). Verified in the
  relinked ELF: `PyThread_start_new_thread` passes 1048576 to
  `pthread_attr_setstacksize`. `threading.stack_size()` still overrides it.

### 7ah. Device run: phase 16b — FAIL (thread fix confirmed; FBO without colour)

Built 2026-11-21. VPK 23,248,461 bytes, sha256
`86870042d4c5fe9e0eb306f8458d9983355bf8dc31c572bac667d01a216a6c11`, desktop
name `RenPyVita-phase16b-threadstack.vpk`. Only libpython changed (§7ag fix);
expectations as §7ag. Not yet known: whether the main thread's default stack
is enough for a full game (not set via `sceUserMainThreadStackSize`).

**Device result (2026-11-21, physical Vita):** the §7ag fix holds: no
thread crash; Ren'Py's threads (`SDLTimer`, `SDLAudioP1`, three `pthread`)
are alive in the dump. Ren'Py reached display init: `SDL_CreateWindow
requested 786x442, created 960x544` and `SDL_GL_CreateContext` at 80.2 s,
i.e. **50.6 s** after phase 16 started (29.6 s) — start-up time to analyse
from Ren'Py's own log next. Then the main thread crashed. Logs and parsed
dump: `docs/logs/2026-11-21/phase16b-crash-*`.

- crash: data abort in VitaGL `scene_reset` (`gxm.c`, FBO branch),
  `ldr r2, [r3, #28]` with `r3 = active_write_fb->tex = NULL`, i.e.
  `sceGxmColorSurfaceGetData(...) != active_write_fb->tex->data` on an FBO
  with no colour attachment.
- root cause: Ren'Py `GL2Draw.init_fbo` (`gl2draw.pyx`) gives its FBOs
  colour **renderbuffers** (`glRenderbufferStorage(GL_RGBA8)` +
  `glFramebufferRenderbuffer(GL_COLOR_ATTACHMENT0)`), valid GLES 2. Pinned
  VitaGL renderbuffers are depth/stencil only: both calls take the
  `GL_INVALID_ENUM` path and do nothing (`framebuffers.c`
  `glRenderbufferStorage` / `glFramebufferRenderbuffer`). Every texture load
  (`gl2texture.pyx`: draw into `draw.fbo`, `glClear`, then
  `glCopyTexImage2D`) uses this FBO, so the first image load crashed.
- fix 1 (renderer layer, `renderer/vitagl/sdl_gl_bridge.c`):
  `SDL_GL_GetProcAddress` serves `glRenderbufferStorage`,
  `glFramebufferRenderbuffer` and `glDeleteRenderbuffers` (and `EXT` aliases)
  from the bridge: a colour renderbuffer is backed by an RGBA texture of the
  same size and attached with `glFramebufferTexture2D`, which VitaGL
  supports; depth/stencil calls pass through. Ren'Py and VitaGL unmodified.
  Logged as `glbridge: colour renderbuffer ... served by texture N`.
- fix 2 (sizing, `vita_launcher.py`): with defaults the FBO would be
  4096x4096 (`config.max_texture_size`): 64 MiB colour plus a 4x-MSAA depth
  buffer (VitaGL gives FBO depth buffers the global MSAA mode), far over the
  96 MiB CDRAM pool. The launcher sets upstream's `RENPY_MAX_TEXTURE_SIZE=1024`
  (setdefault): ~4 MiB colour + ~16 MiB depth; bigger images are tiled and
  render-to-texture clamped by upstream code.
- host evidence: 273 host tests OK; host-twin boot PASS with
  `Maximum texture size: 1024x1024` (8.14 s). The host's Mesa has native
  colour renderbuffers, so the bridge override itself is device-only.

### 7ai. Device run: phase 16c — HANG (black screen, no crash)

Built 2026-11-21. VPK 23249763 bytes, sha256
`286df8ec25815a1c2208f686f66d435b0db12006384227f29141f2d2cc3a2d02`, desktop name
`RenPyVita-phase16c-fbo.vpk`. Expectations as §7ag; the log should show two
`glbridge: colour renderbuffer` lines (1024x1024 and 1x1).

**Device result (2026-11-21, physical Vita):** phases 1–13 PASS; phase 16
reached display init at 79.5 s (50 s after phase start, as §7ah) and the
bridge served both colour renderbuffers:

```
[   80.351] glbridge: colour renderbuffer 0x82777408 1024x1024 (format 0x8058) served by texture 1
[   80.368] glbridge: colour renderbuffer 0x8277740a 1x1 (format 0x8058) served by texture 2
```

Then a black screen for ~10 minutes, no crash, no further log line (the
boot reports only on return; Ren'Py's own log is opened unflushed). Not
enough evidence for a root cause. Logs: `docs/logs/2026-11-21/phase16c-hang-*`.
Candidates to discriminate: a GPU wait that never returns (VitaGL
`glReadPixels` on an FBO does `scene_reset(); sceGxmFinish()`; Ren'Py
reads back through `glCopyTexImage2D` for every texture), a lock/event wait
in Ren'Py's main loop, or very slow progress.

### 7aj. Device run: phase 16d — FAIL (the diagnostic itself crashed)

Built 2026-11-21. VPK 23250326 bytes, sha256 `fe62985685fd9b64ba387b8ac81f987ce60406ebdd62f05b03d439e3e491d708`,
desktop name `RenPyVita-phase16d-hangdiag.vpk`. Same code as §7ai plus, in
`vita_launcher.boot_game`: every Ren'Py `LogFile` flushes each line, and
`faulthandler.dump_traceback_later(15, repeat=True)` writes all threads'
Python stacks to `ux0:data/RenPy-Vita/boot_stacks.txt` every 15 s (a C
watchdog thread, works while the main thread holds the GIL). Host twin:
PASS, file created; 273 host tests OK. Files to collect:
`ux0:data/RenPy-Vita/boot_stacks.txt`,
`ux0:data/RenPy-Vita/games/boot_game/log.txt`.

**Device result (2026-11-21, physical Vita):** crashed during phase 16,
before Ren'Py produced output (log ends at `boot: phase 16 boot-fixture
start`). Dump parsed (`docs/logs/2026-11-21/phase16d-crash-*`):

- crashed thread: the faulthandler watchdog `pthread`, data abort in
  CPython `dump_traceback` at `code->co_filename` with `code =
  frame->f_code = 0x3`. faulthandler walks other threads' frames without
  the GIL by design; at the first 15 s dump it read a frame of the busy
  main thread while it was being replaced. Our diagnostic, not a Ren'Py
  fault.
- main thread at that moment: `sceIoLseek32` (RenPyVita + 0xb7a7e8), i.e.
  in file I/O 15 s into Ren'Py start-up: consistent with the ~50 s start-up
  being I/O-heavy (to be profiled).
- fix: `vita_launcher.start_stack_watchdog`: a Python daemon thread that
  snapshots `sys._current_frames()` (under the GIL, so consistent) every
  5 s to `ux0:data/RenPy-Vita/boot_stacks.txt`. Limitation: a hang inside C
  while holding the GIL stops new snapshots; the last one (≤ 5 s old) shows
  the last Python line reached. Host test
  `TestStackWatchdog`; host-twin boot PASS with snapshot 1 showing
  Ren'Py's `preloader`, audio `periodic_thread_main` and save-scan threads.
  274 host tests OK.

### 7ak. Device run: phase 16e — HANG in the first interaction (`with dissolve`)

Built 2026-11-21. VPK 23251004 bytes, sha256 `93aa467e4ba04a1f1ad118827936e7f20124f5a05bacc7a7dc729290ba1dee39`,
desktop name `RenPyVita-phase16e-hangdiag2.vpk`. Same as §7aj with the
watchdog replaced. Files to collect as §7aj.

**Device result (2026-11-21, physical Vita):** no crash; black screen.
The watchdog ran without incident. Ren'Py's own log (flushed per line,
`docs/logs/2026-11-21/phase16e-hang-renpy-log.txt`) shows the **entire
upstream start-up completing on the Vita** for the first time:

```
vita-3.73-armv7l-32bit
Early init took 6052 ms
Loading script took 36949 ms
Running init code took 3051 ms
Interface start took 5281 ms
Initializing gles2 renderer:
Renderer: 'SGX543MP4+'   Version: 'OpenGL ES 2.0 VitaGL'
Screen sizes: virtual=(1280, 720) physical=(960, 544) drawable=(960, 544)
Maximum texture size: 1024x1024
controller: ... 'PSVita Controller' 1
BOOT-FIXTURE: label start reached (t=114.63)
```

The missing optional GL entry points (`UGUU couldn't find ...`, 57 names:
GLES 3 / transform feedback / `glGetTexParameter*` etc.) are logged as
informational by upstream and did not stop start-up. The run stops between
`label start reached` and `scene shown`, i.e. in the fixture's
`scene` / `show` / `with dissolve`: the first interaction, which is the
first real Ren'Py frame (text and solid textures through the FBO +
`glCopyTexImage2D`, render-to-texture, the dissolve shaders, swap). Where
inside it is not yet known: `ux0:data/RenPy-Vita/boot_stacks.txt` from this
run was not collected.

Performance notes for later (not the hang): `Loading script` 36.9 s versus
0.58 s on the host twin; the fixture directory is recreated each run, so
Ren'Py's `game/cache/bytecode-*.rpyb` never survives and every run likely
recompiles all Python blocks of `renpy/common` (`Save bytecode took 718 ms`
indicates the cache was written this run). Phase 16 to window: 75.7 s.

### 7al. Analysis of §7ak's stack snapshots: broken timed waits; hang in text shaping

`boot_stacks.txt` from the §7ak run (excerpt:
`docs/logs/2026-11-21/phase16e-hang-boot_stacks-excerpt.txt`):

1. **2048 snapshots in 84.5 s** instead of one per 5 s: `Event.wait(5)`
   returned at once, every time. Root cause, from the linked code:
   CPython calls `pthread_condattr_setclock(CLOCK_MONOTONIC)` at start-up;
   the Vita's pthread-embedded accepts it (returns 0, stores clock 4) but
   `pthread_cond_timedwait` ignores it: it calls `sem_timedwait`, whose
   `pte_relmillisecs` measures the deadline against `ftime()` =
   `clock_gettime(CLOCK_REALTIME)` (`sceRtcGetCurrentClock`). CPython's
   deadline is "monotonic now + timeout" (~10^2 s), so against the
   realtime clock (~1.8x10^9 s) it is always past: **every timed wait in
   Python returned immediately**, including the GIL hand-off
   (`ceval_gil.c` `COND_TIMED_WAIT` → `_PyThread_cond_after`),
   `Lock.acquire(timeout)`, `Condition.wait`, `Event.wait`. Visible in the
   snapshots: Ren'Py's save-scan thread is in `os.path.exists` (scanning in
   a loop instead of sleeping 5 s) and the audio periodic thread spins on
   `wait(0.05)`. The watchdog's own spinning added ~25 s to start-up
   (window at 105 s vs 79.5 s in §7ai).
2. **The snapshots stop at +84.5 s** (= `label start reached`, t=114.63);
   the app then stayed black for 10 minutes. The last snapshot has the main
   thread in `renpy/text/text.py:386` `fo.glyphs(s, level)`: Ren'Py's
   HarfBuzz text shaper (`hbfont.pyx` `glyphs`: `hb_shape`, FreeType reading
   the font through the Python callback `io_func`), laying out the card's
   "RenPy-Vita" text inside `with dissolve`. After that no Python thread got
   the GIL again. Not graphics: no texture or shader work had started.
   Inference (not proven): with every timed wait returning at once, several
   threads never block (GIL waiters in `take_gil`, Ren'Py's periodic and
   scan threads, the watchdog). The Vita kernel does not time-slice threads
   of equal priority, so threads that never block can starve the main thread
   indefinitely. The main thread hands the GIL over at every bytecode
   boundary while FreeType pulls the font through `io_func` → `f.read`.

Fixes:

- `third_party/patches/cpython-3.12.8-vita-condclock.patch`: on `__vita__`
  `init_condattr` does not request `CLOCK_MONOTONIC`, so CPython keeps the
  system clock (`clock_gettime(1)`, the same clock pthread-embedded uses).
  `_PyRuntime` layout unchanged. Verified in the relinked ELF: no call to
  `pthread_condattr_setclock`.
- Evidence for the next run if it still hangs: a builtin module
  `_renpyvita` (`heartbeat()`, `log(msg)`) in `pyhost.c`; a native hang
  watchdog thread (priority 64, highest user priority), armed only during
  phase 16, which traps deliberately after 45 s without a Python heartbeat
  so the core dump records the stuck thread's C PC/LR; the Python watchdog
  sends heartbeats, verifies that `Event.wait(5)` really waits (else logs a
  WARNING and falls back to `time.sleep`), and Ren'Py's `log.txt` lines are
  mirrored live into the app log as `renpy: ...`.
- Host: 275 tests OK (new: broken-wait fallback + heartbeat); host-twin
  boot PASS.

### 7am. Device run: phase 16f — timed waits FIXED; hang persists (diagnosed in §7an)

Built 2026-11-21. VPK 23253675 bytes, sha256 `c556801a041c4d8ea83ea287084cc79f0819a18e2b98de316566ca1c90c4350e`,
desktop name `RenPyVita-phase16f-timedwait.vpk`. Expect: no `WARNING
Event.wait` line; `renpy:` lines live in `log.txt`; start-up faster than
§7ak; either the fixture completes, or `hangwatch:` fires and leaves a core
dump.

**Device result (2026-11-21, physical Vita):** black screen again, then
the native hang watchdog trapped as designed. Logs:
`docs/logs/2026-11-21/phase16f-hang-*`.

- Timed waits fixed: no `WARNING Event.wait` line; `boot_stacks.txt` has 10
  snapshots 5 s apart (vs 2048 in 84 s in §7ak); 11 heartbeats.
- Start-up faster: `Loading script took 25968 ms` (36949 in §7ak), window
  at 81.0 s (105.3 s in §7ak, 79.5 s in §7ai before the watchdog).
- Ren'Py's log is now live in the app log (`renpy: ...`), ending at
  `BOOT-FIXTURE: label start reached`, as before.
- `hangwatch: no Python heartbeat for 45.9 s (after 11 beats) ... trapping`
  at 129.7 s; core dump `psp2core-1795266222-0x001eba2739-eboot.bin.psp2dmp`.
- The starvation hypothesis of §7al is **refuted**: the main thread is not
  running but `Waiting` in a kernel wait.

### 7an. Root cause of the phase 16 hang: HarfBuzz 14.5.0 self-deadlock

Main-thread stack from the §7am core dump (`tools/vita_core/thread_stack.py`,
`docs/logs/2026-11-21/phase16f-hang-main-thread-stack.txt`), innermost first:

```
pte_osSemaphorePend           blocked
pthread_mutex_lock
destroy_ft_library            HarfBuzz hb-ft.cc
hb_blob_destroy
destroy_face / FT_Done_Face   FreeType
_hb_ft_face_destroy_static    takes static_ft_library_mutex
_hb_ft_font_destroy / hb_font_destroy
__pyx_tp_dealloc_..._hbfont_HBFont   Ren'Py frees a font object
dict_clear                    (a font cache dict cleared from Python)
... _PyEval_EvalFrameDefault ... renpy.display.render.render
```

HarfBuzz 14.5.0 (vdpm) `_hb_ft_face_destroy_static` locks
`static_ft_library_mutex` and calls `FT_Done_Face`; for a face that
`hb_ft_font_set_funcs()` created over a **stream-backed** `FT_Face` (Ren'Py's
`hbfont.pyx` opens fonts with `FT_OPEN_STREAM` and calls
`hb_ft_font_set_funcs`), the finalizer drops the last reference to a blob
synthesised for that face, whose user-data destructor `destroy_ft_library`
locks the same non-recursive mutex on the same thread: self-deadlock, with the
GIL held. Upstream analysed and fixed exactly this in harfbuzz `cb995b5754`
(PR #6300, 2026-09-30, first released in 15.0.0). The §7ak snapshot showing
`fo.glyphs` was simply the last Python frame before the native free.

Host proof (the host twin used Ubuntu's HarfBuzz 12.3.2, which predates the
bug, so it never showed it):

| HarfBuzz on the host | host-twin boot | `hb_stream_deadlock_repro.c` |
|---|---|---|
| 14.5.0 unpatched | fixture marks PASS, then **process hangs on exit** in a futex (killed after 5 min) | **hangs** in `hb_font_destroy` (timeout, exit 124) |
| 14.5.0 + `cb995b5754` | PASS, exits 0 in 4.94 s | returns, exit 0 |
| 12.3.2 (Ubuntu) | PASS | returns, exit 0 |

(`LD_DEBUG=libs` confirmed which `libharfbuzz.so.0` each run loaded.)

Fix: `third_party/patches/harfbuzz-14.5.0-ft-stream-deadlock.patch` (the
upstream `src/hb-ft.cc` hunk), built by
`tests/device/renpy_native/build_harfbuzz.sh` from the 14.5.0 release tarball
(sha256 `b7132e14...92b9`, equal to GitHub's published asset digest) with
vdpm's recipe flags, installed to `build-cpython/deps/harfbuzz-14.5.0-vita`
and linked by path (`RENPYVITA_HARFBUZZ_LIB`); the SDK's vdpm package is not
modified. Exported symbols and installed headers are identical to the vdpm
build. Verified in the relinked ELF: `_hb_ft_font_destroy` calls
`hb_blob_reference` → `_hb_ft_face_destroy_static` → `hb_blob_destroy`.

### 7ao. Device run: phase 16g — HarfBuzz deadlock FIXED; Ren'Py draws, text invisible

Physical Vita (3.73), 2026-11-21, `RenPyVita-phase16g-harfbuzz.vpk` (sha256
`c01ba08a…`). Logs: `docs/logs/2026-11-21/phase16g-text-missing-*`.

- **The fixture completes and the app exits by itself.** `BOOT-FIXTURE:
  label start reached (t=86.08)`, `scene shown (t=89.18)`, `dialogue shown
  (t=93.42)`, `game returned exit status 0 after 62.57 s`, `boot: phase 16
  RESULT: PASS`. No hang-watchdog trip, no crash: the HarfBuzz fix (§7an)
  holds on hardware, and fonts are created, shaped and freed.
- **First Ren'Py frames on the Vita.** The owner saw the blue background and
  the orange card (both `Solid`s: drawn by Ren'Py's solid shader, no
  texture). **No text appeared**: neither "RenPy-Vita" on the card nor the
  dialogue line.
- Start-up timings (Ren'Py log): early init 3.0 s, script load 26.1 s,
  interface start 3.7 s, `gles2` renderer, virtual 1280x720 → 960x544,
  maximum texture size 1024 (D-038 cap). The colour-renderbuffer bridge
  served the 1024x1024 and 1x1 FBO colour buffers (§7ah fix, holds).
- Stack snapshots show the main thread in `00gltest.rpy`
  `_gl_performance_test` (Ren'Py's first-start renderer check) and then the
  say interaction; nothing stuck.

Verdict: phase 16's own criteria (engine runs the fixture to its end) PASS
on hardware; rendering is incomplete. The scene's text is missing.

### 7ap. Root cause: texture uploads carry no pixels (pixel-unpack buffers)

What draws and what does not splits exactly on textures: `Solid` needs none,
text is rasterised to a surface and uploaded as a texture. Every Ren'Py
upload goes through `GLTexture.load_gltexture` (or `_premultiplied`), which
(unless `renpy.emscripten` or ANGLE) does:

```
glGenBuffers; glBindBuffer(GL_PIXEL_UNPACK_BUFFER, b)
glBufferData(GL_PIXEL_UNPACK_BUFFER, h * pitch, pixels)
glPixelStorei(GL_UNPACK_ROW_LENGTH, pitch / 4)
glTexImage2D(..., GL_RGBA, GL_UNSIGNED_BYTE, offset 0)
```

Pinned VitaGL (`e119b3ec`, scratchpad clone) has no pixel-unpack buffers:
`glBindBuffer` and `glBufferData` accept only ARRAY / ELEMENT_ARRAY /
UNIFORM and set `GL_INVALID_ENUM` otherwise (`source/buffers.c:317`, `:439`),
so `glTexImage2D` receives a NULL pointer and allocates a texture with no
pixel data. Independently, its `glTexImage2D` ignores `GL_UNPACK_ROW_LENGTH`
(only `_glTexSubImage2D` reads `unpack_row_len`), so even the non-PBO branch
would skew subsurface uploads; `glPixelStorei(GL_UNPACK_ALIGNMENT)` is
rejected (also §7n).

Fix (D-037 addendum): `renderer/vitagl/gl_unpack_emul.c`, served through the
bridge's `SDL_GL_GetProcAddress`. Pixel-unpack buffers are RAM copies keyed
by the VitaGL buffer name; uploads resolve the PBO offset to a pointer,
bounds-check it, and repack rows to tight when ROW_LENGTH/ALIGNMENT require;
all other targets/parameters pass through. Ren'Py and VitaGL unmodified.
Host test `tests/host/test_gl_unpack_emul.py` (stub GL, ASan/UBSan): the
exact Ren'Py sequence reaches "VitaGL" as one tight `glTexImage2D` with the
right pixels and no PBO calls; sub-image at an offset; out-of-range reads
dropped; alignment padding; pass-through; slot reuse. Host suite 277 OK
(skipped 1).

### 7aq. Device run: phase 16h — PASS: first Ren'Py scene with text on the Vita

Physical Vita (3.73), stock clocks, 2026-11-21,
`RenPyVita-phase16h-textures.vpk` (23256840 bytes, sha256
`2cfca30bd84e4c862393da52d791d296f6c40ae17f98a48739e9538cb1fc4ac0`, commit
`47c5834`). Logs: `docs/logs/2026-11-21/phase16h-pass-*`.

**Owner observation: it worked.** The scene rendered with its text:
the background, the orange card with "RenPy-Vita", and the dialogue line;
then the app exited by itself.

Log evidence:

- `glbridge: pixel-unpack buffers emulated in RAM (VitaGL has none); first
  glTexImage2D 512x512` and `glbridge: repacking glTexImage2D rows (row
  length 516 px, alignment 4) for VitaGL; first 512x512`. The very first
  upload was a 512x512 subsurface of a 516-px-wide surface, so **both** gaps
  of §7ap were live; neither half alone would have drawn correct text.
  No `glbridge: FAIL` line.
- `BOOT-FIXTURE: label start reached (t=86.78)`, `scene shown (t=89.94)`,
  `dialogue shown (t=94.15)`; `game returned exit status 0 after 63.22 s`;
  `boot: phase 16 RESULT: PASS`. Hang watchdog armed and disarmed without a
  trip; no crash dump.
- Heap at exit 34.3 MiB in use, arena 35.6 MiB (high-water).

Timing (Ren'Py's own log, stock clocks): early init 3.0 s, error handling
1.3 s, **script load 26.4 s**, init code 2.0 s, initial gc 0.9 s, screen
analysis/saves 1.9 s, interface start 3.6 s; `main()` entry to `label start`
≈ 56 s; app launch to first scene ≈ 87 s. Start-up speed is milestone 19.

What this run proves on hardware, for this synthetic fixture only:
upstream `renpy.py` → `bootstrap` → `main` on device paths; `renpy/common`
loading from precompiled `.rpyc`; `scene`/`show ... at truecenter`/`with
dissolve`; `Solid`, `Fixed`, `Text` (FreeType + HarfBuzz shaping); the say
fallback with `{w}`/`{nw}`; `renpy.quit()`; the GLES2 renderer through the
SDL GL bridge (FBO colour emulation, pixel-unpack emulation, runtime shader
compilation). It does **not** prove menus, input, audio, saves, rollback,
images from files, or any real game.

### 7ar. Milestone 18 back end: game library + launch path (host only)

No device run yet: the picker screen waits for the owner's mockup.

- `app/game_library.c` (D-039) cross-builds for the Vita without warnings
  and is host-tested by `tests/host/test_game_library.py` (ASan/UBSan, 9
  tests): Ren'Py 8.3 Windows build (title from `config.name` with escaped
  quotes, version 8.3.4, Python 3, script/archive/image/audio counts, byte
  total, icon and banner); Ren'Py 7.4.11 from `renpy/__init__.py` and a
  `lib/py2-*`-only 7.5 build → unsupported; an extracted zip with an extra
  folder level → nested base, title from `Nested Adventure.exe`; non-games;
  warnings (newer engine, movies, source-only); a 200-byte UTF-8 title cut
  on a character boundary (a real bug the test found: over-long titles were
  dropped); a symlink loop not followed; sort order; `max`; missing root.
- `renpy_check.run_game(base)` / `pyhost_boot_game()`: host twin under
  emulated device paths (`run_host_twin.py ... run_game`) runs a copy of the
  boot fixture from `ux0:data/RenPy-Vita/games/Boot Fixture` (space in the
  name): all three `BOOT-FIXTURE` marks, exit status 0 after 5.86 s,
  `RESULT: PASS`. The game folder afterwards holds `game/` (with Ren'Py's
  `game/cache`) and `log.txt` only.
- Stack watchdog file capped at 1 MiB for long sessions (host test added).
- Host suite: 287 tests OK (skipped 1).

### 7as. Pending run: milestone 18 — game picker (D-040)

Built 2026-11-21. VPK 23534463 bytes, sha256
`64f6132dde979ac4c7521eeabce241fef4c4110f9b6fd688af23058917c57b7a`, desktop
name `RenPyVita-phase18-picker.vpk`.

Host evidence so far (not device): `tests/host/test_picker.py` (ASan/UBSan, 7
tests) - largest icon chosen from a synthetic PE (PNG + 8 bpp DIB), DIB
palette and AND-mask decoding, 156 corrupted/truncated executables without a
crash, play-time storage/format/session thread, text fit/wrap/uppercase,
navigation (play, unplayable message, Options > Rescan / Run diagnostics,
paging, held repeat, selection kept across rescans, no texture leaks), and a
rendered frame whose background, panel, rows and bar match the mockup's
colours. Real Windows executables (regedit/explorer/notepad/cmd) gave
256x256 icons. Host suite 294 OK (skipped 1). Vita cross-build: no warnings.

Expected on device: the picker at launch (no self-tests), the
`ux0:data/RenPy-Vita/games` folder created if missing, one `picker: [i] ...`
log line per game, the existing `boot_game` fixture folder listed (Ren'Py
version unknown: it has no `renpy/` of its own). ✕ on it: "Starting" screen,
then the fixture runs as in §7aq and the app exits; on relaunch it shows a
time played. Options > Run diagnostics: the old self-test sequence.

### 7at. Device run: milestone 18 picker — works, but ~2 s input lag; root cause

Physical Vita (3.73), 2026-11-21, `RenPyVita-phase18-picker.vpk` (sha256
`64f6132d…`). Logs: `docs/logs/2026-11-21/phase18-picker-laggy-*`.

- **Works on hardware:** the picker appeared at launch, scanned two entries
  in 1.05 s: `boot_game` (playable, version unknown) and the owner's
  `Echo-1.01-pc`, correctly classified *unsupported* - `Ren'Py 7.2.2 py2`,
  title "Echo" from `config.name`, exe icon present, 1045 images / 305 audio /
  1 movie, 696 MB. ✕ on `boot_game` → "Starting" → the fixture ran through
  `pyhost_boot_game` and exited normally (all three marks).
- **Faster second start:** the game now runs in place, so Ren'Py's own caches
  survive: "Loading script took" 4.7 s (26.4 s in §7aq, when the fixture was
  recopied each launch); `main()` 39.0 s vs 63.2 s.
- **Defect: the owner saw ~2 s between a button press and the screen
  reacting.** The log shows 1.4 s between `picker: chose` and the line written
  after the two "Starting" frames. Host timing of the same code: 2-6 ms per
  update, so the cost was device-specific.
- **Root cause:** the Vita FreeType (`libfreetype.a`) reads font files
  through stdio: `ft_ansi_stream_io` → `fseek` + `fread` for every glyph load
  (`nm`: `U fopen/fseek/fread`, no `mmap`), each one a memory-card access. The
  host FreeType memory-maps the file, which hid it. The picker measures text
  a lot (ellipsis fitting, word wrapping): thousands of glyph loads per
  screen update.
- **Fix:** `ui_font.c` reads each font into RAM once (`FT_New_Memory_Face`)
  and caches glyph advances, so measuring costs no FreeType call; the row cap
  height is computed once; canvas fast paths (opaque writes, no sqrt outside
  corners). Host time per selection change 1.0-2.6 ms (was 1.8-4.1);
  rendered output unchanged (colour test, preview). The picker now logs every
  frame over 50 ms and a frame summary every 10 s.
- Note for start-up work (milestone 19): Ren'Py's own fonts go through the
  same per-glyph file reads (its FreeType stream calls Python `f.read`).

### 7au. Pending run: milestone 18b — picker without the lag

Built 2026-11-21. VPK 23537430 bytes, sha256
`b67d1893341a2c8779391f90b86d62eae6709fcb9d5ac18d298502e871ccfb6c`, desktop
name `RenPyVita-phase18b-picker-fast.vpk`. Expect immediate response, no
`picker: slow frame` lines while moving (a few on the first draw are
possible), and `picker: N frames ... mean ~16.7 ms` summaries.

### 7av. Device run: first real Ren'Py 8 game (Methods) — crash in the presplash; fixed

Physical Vita (3.73), 2026-11-21, `RenPyVita-phase18b-picker-fast.vpk`
(sha256 `b67d1893…`, commit `0ef173b`). Logs:
`docs/logs/2026-11-21/phase18b-methods-crash-*`.

- **Picker lag fixed (§7at):** owner: much faster now. Frame summary
  `441 frames in 10.0 s, mean 18.4 ms`; a selection change costs one 150 ms
  frame (moving down: new right column + upload) or ~60 ms (moving up).
  Acceptable for now; the first frames after start-up 170-310 ms.
- `boot_game` still runs from the picker (owner).
- **Methods** (`Methods-1.0-market`, Ren'Py 8.3.0.24082114, py3, 33 `.rpyc`,
  1 `.rpa`, 352 MB) listed *playable*, title from `Methods.exe`. ✕ → Python
  PASS → `boot: entering upstream renpy.py main()` → `glbridge:
  SDL_CreateWindow requested 1920x1080 ... flags=0x0000001a (OPENGL not
  requested)` → crash 2.4 s after `main()`, before Ren'Py wrote any log line.
- **Core dump:** data abort in pygame_sdl2 `Window.create_surface` right after
  `SDL_GetWindowSurface` returned NULL (`ldr r2, [r0, #4]` with R0 = 0; LR in
  SDL's error path). The window is Ren'Py's **presplash**
  (`renpy/display/presplash.py`: a borderless non-GL window the size of
  `game/presplash.png`, blitted through `SDL_GetWindowSurface` and shown with
  `SDL_UpdateWindowSurface`). The boot fixture has no presplash, so this path
  had never run. The Vita SDL cannot give a non-GL window a framebuffer while
  VitaGL owns the display.
- **Fix (D-037 addendum):** the bridge serves non-GL windows a 32-bit
  software surface of the requested size and presents it through VitaGL
  (texture, scaled to fit, never up, centred on black, throttled to 5 updates
  per second); destroy frees it. Shaped windows (presplash images with a
  transparent corner) become plain windows. Cross-build verified that every
  pygame call site goes to the `__wrap_` versions. Not testable on the host
  twin (desktop SDL). Host suite 294 OK (skipped 1).

### 7aw. Device run: milestone 18c — same crash; my flag misreading

Physical Vita, 2026-11-21, `RenPyVita-phase18c-presplash.vpk` (sha256
`e7729d55…`, commit `96370ee`). Logs: `docs/logs/2026-11-21/phase18c-methods-crash-*`.

Same data abort in `Window.create_surface`, but now the core shows the call
reaching `__wrap_SDL_GetWindowSurface`, which fell through to the real SDL.
The fix in §7av registered only windows created **without**
`SDL_WINDOW_OPENGL`; I had misread the presplash's `flags=0x0000001a` as
"no OpenGL". 0x1a = BORDERLESS | HIDDEN | **OPENGL**: pygame_sdl2 adds
`SDL_WINDOW_OPENGL` to every window unless the `renpy.pygame_AVOID_GL` hint is
set (`display.pyx` line 141), and creates a GL context only when the caller
asked for OpenGL. The flags therefore cannot identify the presplash.

Fix: the bridge registers every window it creates (up to 4 live) and makes a
surface only when `SDL_GetWindowSurface` is called for one; presenting and
freeing as in §7av.

### 7ax. Pending run: milestone 18d — presplash, all windows

Built 2026-11-21. VPK 23535438 bytes, sha256
`b62b5c89b75d86d15712c7298592123857059a85fe620b40a4a92e374a9c004b`, desktop
name `RenPyVita-phase18d-presplash.vpk`. Expect `glbridge: window surface
1920x1080 for window ...` and `glbridge: presplash 1920x1080 shown at
960x540`.

### 7ay. Compatibility audit (static) and three predicted defects fixed

Owner request, 2026-11-21: audit what Ren'Py uses against VitaGL and the
Vita SDL before the device finds it. Full result: `docs/COMPAT_AUDIT.md`.
Three defects found and fixed before any device hit them:

1. **On-screen keyboard would never appear.** Ren'Py calls
   `SDL_StartTextInput` for every focused text input (`renpy.input`, name
   entry); the Vita SDL opens an `sceImeDialog`, which VitaGL draws only when
   `vglSwapBuffers(GL_TRUE)` (`gxm.c` 782, `has_commondialog`). The bridge
   swapped with `GL_FALSE`: the game would wait forever for input. Now the
   swap passes `sceImeDialogGetStatus() != NONE`.
2. **`u_viewport` uniform was garbage.** `glGetFloatv(GL_VIEWPORT)` is not
   answered by VitaGL (`get_info.c` `glGetFloatv` switch); the bridge serves it
   from `glGetIntegerv`.
3. **Image cache sized for desktops.** `config.image_cache_size_mb = 400` vs
   a 96 MiB texture pool: Ren'Py would never evict. D-041: the launcher sets
   48 MB at the end of `import_all()` (hooking `renpy.backup.backup`, so
   reloads keep it; importing `renpy.config` earlier fails with
   `AttributeError: renpy.error`). Host twin: `image cache limit in effect:
   48.0 MB`, fixture PASS.

Checked and fine: 32-bit indices, client arrays, blend equations incl.
MIN/MAX, depth formats, anisotropy, the Vita pad mapping, audio format
conversion, save renames (Ren'Py already unlinks first), and mipmaps
(`config.mipmap = True`: every texture on device so far was mipmapped).
Known limits recorded: AVIF/JXL/TIFF images, video, Live2D, network.
Open risk: the 10 Ren'Py 8.2+ text shaders have never been compiled by
VitaGL.

### 7az. Pending run: milestone 18e — audit fixes (+ presplash §7aw)

Built 2026-11-21. VPK 23534883 bytes, sha256
`15b6430eea9fe40b4f757037addd478ec18481fcebfb9df193b2241838b32d6a`, desktop
name `RenPyVita-phase18e-audit.vpk`. Contains everything in 18d plus the
three §7ay fixes. Expect `boot: image cache default 48 MB` and, at exit,
`boot: image cache limit in effect: 48.0 MB` (unless the game sets its own).

### 7ba. Device run: Methods reaches its menu; every WebP fails to decode

Physical Vita, 2026-11-21, `RenPyVita-phase18e-audit.vpk` (commit `83a88db`).
Logs: `docs/logs/2026-11-21/phase18e-methods-menu-webp-*`.

- **Presplash fix confirmed (§7aw):** `glbridge: window surface 1920x1080
  ... (presplash)`, `glbridge: presplash 1920x1080 shown at 960x540`; the
  owner saw Methods' presplash. Start-up then completed: script load 50.2 s
  (first launch of this game), interface start 8.1 s, `gles2` at virtual
  1920x1080 / physical 960x544, menu displayed.
- **Defect:** the menu shows black boxes with Ren'Py's "Could not load image
  '...webp': error('Failed to decode WEBP')". All 1422 images in Methods'
  archive are WebP (1192 VP8X+ALPH+VP8, 230 VP8, 3 with an extra PSAI chunk).
- **My audit (§7ay) was wrong about WebP:** it marked WebP OK because
  SDL_image contained a WebP decoder; nothing had decoded one on device.
- **Analysis:** SDL_image 2.8.12 `IMG_LoadWEBP_RW` reads the full RIFF size,
  `WebPGetFeaturesInternal` succeeds, the surface is allocated, then
  `WebPDecodeRGB(A)Into` returns NULL. The same libwebp 1.6.0 (release
  tarball, sha256 checked) decodes 9 of Methods' files on the host exactly
  (`OK` status, ASan). So the files are fine and the failure is in the Vita
  build/run of libwebp; SDL_image discards libwebp's status code. No ARM
  emulator is available here to run the Vita archive.
- **Fix + evidence in one run:** `build_libwebp.sh` builds libwebp 1.6.0
  without SIMD (no NEON instructions in `dec_neon.c.obj`: 0 vs 966 in the
  SIMD build) and links it instead of vdpm's. At every launch
  `app/webp_check.c` decodes three synthetic images (lossy VP8, VP8X with an
  ALPH plane, VP8L) with: the linked build, the same source with NEON
  (`rvneon_*`) and the vdpm archive (`rvsdk_*`, prefixed copies via
  `objcopy --redefine-syms`), compares with the host's plain-C decode, and
  checks SDL_image's `IMG_Load_RW`. `--wrap` on `WebPDecodeRGB(A)Into` logs
  libwebp's status for the first 5 in-game failures. Verified: SDL_image's
  function table points at the wrappers; the host run of the check prints
  `OK exact` for all three decoders (all host-built there).

### 7bb. (superseded by 7bc)

### 7bc. Device run: libwebp is fine everywhere; the heap ran out

Physical Vita, 2026-11-21, `RenPyVita-phase18f-webp.vpk` (commit `08bb821`).
Logs: `docs/logs/2026-11-21/phase18f-methods-heap-*`.

- **Self-check, all three builds exact:** `webp: linked (C, no SIMD) ...
  PASS`, `same source + NEON ... PASS`, `vdpm libwebp ... PASS` (lossy,
  VP8X + ALPH, lossless; pixel-exact against the host's plain-C decode), and
  `SDL_image IMG_Load_RW: lossy OK | alpha OK | lossless OK`. The NEON
  hypothesis of 7ba is refuted; the vdpm libwebp is linked again (faster).
- **Methods now fails with "Failed to allocate SDL_Surface"** (owner): the
  `SDL_CreateRGBSurfaceWithFormat` *before* the decode. The 7ba failure was
  the same thing one step later (libwebp's working memory). Cause: VitaSDK's
  newlib reserves a fixed **128 MiB** malloc heap (`lib_a-sbrk.o`
  `_init_vita_heap`: `0x8000000` unless `_newlib_heap_size_user`), shared by
  Python, Ren'Py and every decoded image (a 1920x1080 RGBA surface is
  7.9 MiB; Ren'Py decodes at the game's 1920x1080), while the device log shows
  ~97 MiB of user RAM free outside it (`S8 ... ram_free=0x06100000`; 80 MiB
  after VitaGL's pools).
- Methods' first run took 50 s to load its scripts, this one 19.1 s (Ren'Py's
  caches in the game folder).
- Owner: the opening title screens looked badly misplaced - not yet analysed; likely the failed images (Ren'Py's error
  text in place of images); re-check once images load.
- **Fix (D-042):** `platform/vita/heap.c` replaces newlib's heap set-up
  (all four globals of `lib_a-sbrk.o`, so libc's copy is not linked; verified
  in the ELF: `_init_vita_heap` calls `sceKernelGetFreeMemorySize`): heap =
  free user RAM at start - 48 MiB reserve, shrinking in 8 MiB steps if the
  block cannot be allocated. `param.sfo` gets `ATTRIBUTE2=12`, the extended
  memory budget homebrew ports use (verified in the VPK's SFO). Logged at
  start (`heap: newlib heap N MiB`) and every 15 s while a game runs (`mem:
  heap in use ... | user RAM free ... | VitaGL free ...`).

### 7bd. Device run 18g: images load, drawn garbled; Vita3K as a test bench; FBO readback rows

Physical Vita, 2026-11-22, `RenPyVita-phase18g-memory.vpk` (commit
`ec86fdd`). Logs: `docs/logs/2026-11-21/phase18g-methods-garbled-*`.

- **D-042 works:** `heap: newlib heap 286 MiB (user RAM free before it:
  334 MiB)` - ATTRIBUTE2=12 raised the budget from ~225 MiB. No more
  "Failed to allocate"; Methods' images load.
- **But they are drawn wrong** (owner's photos): large images appear as
  thin bands of texture near the top and the middle, the rest black or grey;
  small elements (the ERABIT logo) look right.
- **VitaGL pools ran dry:** `mem:` lines show VitaGL VRAM free 34 -> 3.6 MiB
  and its RAM pool 7.5 -> 0.8 MiB. Every texture is mipmapped by default
  (`config.mipmap = True`), and VitaGL sizes the chain of an NPOT tile
  (Ren'Py splits >1024 images into ~1001x563 tiles) as for its next power of
  two (`gpu_alloc_mipmaps`: `nearest_po2`), ~5.6 MiB per tile instead of 2.3.
- **Vita3K bench (D-043):** Vita3K (owner's install) with the owner's
  libshacccg in `ur0:data` runs the app: the picker renders exactly
  (shaders compile), the boot fixture renders and finishes, Methods' presplash
  shows, Ren'Py runs at 60 fps. Unattended runs use `autostart.txt` and
  window screenshots. Differences seen: 365 MiB user RAM (device 334), VitaGL
  free-memory counters meaningless (4077 MiB), script load 10 s (device 50 s).
  Found and fixed through it: **every real game reported "The game stopped
  with an error" on a normal quit** (`boot_game` required the fixture's
  "dialogue shown" mark for all games).
- **Root cause of the garbling (code reading):** Ren'Py loads every image
  through an FBO - upload, draw with the premultiply shader into the 1024x1024
  FBO under a w x h viewport, `glCopyTexImage2D(0, 0, w, h)`. Only text uses
  the direct upload (`premultiplied` property), which is why text and Solids
  were always right. In VitaGL `e119b3ec`, `glViewport` in an FBO maps GL
  y = 0 to memory row 0 (flipped FBOs), but `glReadPixels` (and so its
  `glCopyTexImage2D`) starts at row `fb->height - (y + h)`: for a 563-row tile
  it draws rows 0-562 and copies rows 461-1023. The same applies to Ren'Py's
  1-pixel `focus_mask` reads and render-to-texture.
- **Fix:** the bridge serves `glReadPixels` / `glCopyTexImage2D` with
  y' = H - h - y for FBOs (H = colour attachment height, recorded when the
  bridge attaches its renderbuffer textures); and `config.mipmap = False` on
  the Vita (D-041 addendum, overridable). In Vita3K the language screen
  (image buttons) stays black before and after the fix: Vita3K appears not to
  copy GPU-rendered pixels back into guest memory, so this path cannot be
  judged there. Device run pending (§7be).

### 7be. (superseded by 7bf)

### 7bf. Device run 18h: Methods plays; freezes, slow frames, a line beside sprites

Physical Vita, 2026-11-22, `RenPyVita-phase18h-readback.vpk` (commit
`2b2b4fa`). Logs: `docs/logs/2026-11-22/phase18h-methods-plays-*`.

- **The readback fix works (§7bd):** owner: the intro displays correctly, with correct scaling and animation; three dialogue sequences with two
  characters, sprites, side portrait, name box, quick menu; sound works. First
  real commercial Ren'Py 8 game playing on the Vita.
- **Freezes:** between the first two logos, and for several seconds on every
  d-pad move in menus (less so when advancing dialogue). Log: frames of
  3-27 s (`longest frame 25525 ms`) whenever textures are uploaded, with
  VitaGL free VRAM at 2.8-7 MiB and RAM pool at 0.6-1.5 MiB. When an
  allocation fails VitaGL runs garbage collection with a 1 s
  `sceKernelDelayThread` per retry (`gpu_utils.c`
  `gpu_alloc_mapped_aligned_unsafe_for_cpu`). D-pad focus changes load hover
  images (new textures); dialogue mostly creates small text textures.
  VitaGL had only 33.8 MiB VRAM free before Ren'Py loaded anything (4x MSAA
  display and FBO buffers, fixed 96 MiB pool, 12 MiB RAM pool).
- **Slow frames:** 10-15 fps in menus and ~6 fps in scenes without uploads
  (stock 333 MHz CPU).
- **Line on the right of every sprite, image 1-2 px off:** VitaGL `glViewport`
  halves with integer shifts (`x_scale = width >> 1`), so an odd-sized
  viewport covers one pixel less; Ren'Py's 1001-wide image draw left the
  FBO's last column stale, copied into the texture.
- Start-up to the menu ~85 s on this second launch (script 18.1 s, interface
  start 12.4 s, early init 3.4 s).

Fixes (D-044): bridge `glViewport` restores the half pixel of odd sizes (VitaGL
re-applies its global floats at each scene start); no MSAA; VitaGL pools sized
from free memory (CDRAM all but 8 MiB; RAM pool = user RAM free - 40 MiB,
max 128; heap reserve 112 MiB); image cache 80 MB; CPU 444 / GPU 222 MHz while
a game runs. Vita3K regression run: picker and boot fixture render, pools
72 + 104 MiB, clocks set, fixture "exited normally".

### 7bg. (superseded by 7bh)

### 7bh. Device run 18i: crash right after start - a VitaGL pool was refused

Physical Vita, 2026-11-22, `RenPyVita-phase18i-memory-viewport.vpk` (commit
`6726cd2`). Logs: `docs/logs/2026-11-22/phase18i-pool-crash-*`.

- Heap 222 MiB (reserve 112 MiB as designed); `memory at launch: ram_free=
  112 MiB cdram_free=112 MiB`; VitaGL initialised with ram 72 + vram 104 MiB
  pools; picker scanned; crash on the first picker frame.
- Core: data abort in `sceClibMspaceMallocStats` called by VitaGL
  `vgl_mem_get_free_space` (`vglMemFree`) from `renderer_end_frame`. VitaGL's
  `vgl_mem_init` does not check `sceKernelAllocMemBlock`; a refused pool has no
  mspace. Vita3K granted the same sizes, so it did not reproduce there.
- (Superseded: the refused pool was the CDRAM one, §7bi.) Fix: before `vglInitWithCustomSizes` the renderer probes the largest block
  the kernel grants for each pool's exact memory type (`USER_CDRAM_RW`,
  `USER_RW_UNCACHE` - VitaGL's `has_cached_mem` is off), 1 MiB steps, frees
  it, and gives VitaGL that size minus 4 MiB; logged as `renderer: pool
  probe: ...`. Pool statistics (`vglMemFree`, a full mspace walk each) are
  refreshed once a second instead of three times per frame. Vita3K
  regression: probe granted 104/72, fixture exited normally.

### 7bi. Device run 18j: same crash - the CDRAM pool, not the RAM pool

Physical Vita, 2026-11-22, `RenPyVita-phase18j-pools.vpk` (commit `4979740`).
Logs: `docs/logs/2026-11-22/phase18j-cdram-crash-*`.

- `pool probe: CDRAM wanted 104 MiB, largest granted 104 -> pool 100 MiB; RAM
  (uncached) wanted 72 MiB, largest granted 72 -> pool 68 MiB`, then the same
  data abort in `sceClibMspaceMallocStats` (here via VitaGL `glEnd` and our
  `batch_flush`). Registers: R0 (mspace) = 0, R2 (pool size) = 0x6400000 =
  100 MiB: the **CDRAM** pool has no mspace. §7bh's reading (a refused
  uncached RAM pool) was wrong.
- Cause: VitaGL's `vglInit*` calls `init_gxm()` (sceGxmInitialize, 16 MiB
  `SCE_GXM_DEFAULT_PARAMETER_BUFFER_SIZE` from CDRAM) **before**
  `vgl_mem_init`, so with 112 MiB CDRAM free only 96 MiB remain for the pool -
  exactly D-027's old value. The probe ran before both and could not see it.
- Fix: CDRAM pool = free CDRAM - 16 MiB, probed together with the 16 MiB.
  Vita3K: `CDRAM pool wanted 96 MiB (+16 MiB ...), granted 96`, RAM 68 MiB,
  fixture exited normally. The VRAM gain of D-044 therefore comes from no MSAA
  (inside the pool), not from a bigger pool; the RAM pool 12 -> 68 MiB stands.

### 7bj. Device run 18k: no crash, main menu smooth; shader-compile freezes, a TypeError, tile edges

Physical Vita, 2026-11-22, `RenPyVita-phase18k-cdram.vpk` (commit `7da5b39`).
Logs: `docs/logs/2026-11-22/phase18k-methods-*`.

- Pools: `CDRAM pool wanted 96 MiB ... granted 96`, RAM 68 MiB; no crash.
  VitaGL free now 15-37 MiB VRAM and 20-30 MiB RAM during play (was 3-7).
- Owner: main menu navigation smooth; gameplay much smoother; the menu took a
  while to load; the Load menu froze several seconds on opening and inside;
  some freezes on scene changes. Frame log: 5-15 fps steady, single frames of
  20-23 s with only 3-10 texture uploads.
- Stack snapshots during the freezes: `gl2shadercache.get` (shader compile),
  `pgrender.load_image`, text layout. Vita3K timing of `glLinkProgram`:
  0.15-1.2 s per program. Ren'Py compiles each new combination of shader parts
  at first use and only records `cache/shaders.txt` in developer mode;
  Methods ships one, which Ren'Py precompiles at every start-up.
- **Exception** (owner's photo, chap_1.rpy line 625): `TypeError: Cannot
  convert renpy.display.render.Render to renpy.gl2.gl2model.GL2Model` in
  `GL2Draw.load_all_textures` (gl2draw.pyx 1136). The image cache sets
  `cached_texture` to `load_texture()`'s result, which is a `Render` of tiles
  for an image larger than the maximum texture size (1024 here, D-038);
  `render_to_texture` returned it as if it were a `Texture`. Latent upstream
  bug (desktop limits are 4096+).
- **Edge artefacts persist** at the right and bottom of sprites (owner): the
  odd-viewport fix helped; Methods' 1080-pixel sprites were split into tiles
  at the 1024 cap.
- Battery icon: owner's spec is green >= 50 %, orange 25-50 %, red < 25 %.

Fixes (D-045): native patch 0002 (`render_to_texture` renders a tiled cached
image); texture cap 2048 (no tiling for 1080p art); Ren'Py's FBO depth
renderbuffer not allocated (bridge; 2D needs none; 16 MiB at 2048); VitaGL
rebuilt at the pinned commit with `HAVE_SHADER_CACHE=1`
(`tests/device/renpy_native/build_vitagl.sh`), compiled shaders and programs
kept in `ux0:data/shader_cache/RPVT00001` - Vita3K: run 1 links 0.15-1.2 s,
run 2 no slow shader work, 7 cache files; bridge logs every compile/link
over 100 ms; battery colours. Vita3K: fixture passes with 2048 and no depth;
Methods starts without errors. Host suite 294 OK.

### 7bk. Device run 18l: edges mostly fixed, 20 s freezes are not shaders

Physical Vita, 2026-11-22, `RenPyVita-phase18l-textures-shadercache.vpk`
(commit `831653a`). Logs: `docs/logs/2026-11-22/phase18l-methods-*`
(stack snapshots gzipped).

- No TypeError; `Maximum texture size: 2048x2048`; depth not allocated.
- Owner: the sprite edge lines are gone most of the time
  but still appear around some character poses, near the edge of the sprite.
- Shader cache: 7 slow links (0.4-0.9 s) at start-up, **none afterwards** in
  14 minutes of play. The freezes did not go away, so they were not shaders.
- Freezes: 15 frames of 8-24 s (most about 20 s) in 14 minutes, with 0-7
  uploads in their 10 s windows; heap 55-105 MiB of 222, VitaGL free 10-48
  MiB VRAM. Owner: they come when new audio is loaded; audio also lags.
- During every freeze the 5 s stack snapshots stop (14 gaps of 8-26 s) while
  the native memory logger keeps running: a thread holds the GIL inside C.
  The last snapshot before a gap shows the main thread in Ren'Py's drawing
  (`draw_screen`); after most gaps Ren'Py's save scanner thread is inside
  `os.listdir`. Neither names the C call.
- Edge-line cause (source reading): VitaGL re-applies its own viewport after
  `glClear` (misc.c), scissor updates (tests.c) and the first draw into a new
  framebuffer (gxm.c), recomputing the integer half extents and discarding the
  bridge's 7bf correction. Ren'Py's render-to-texture path (gl2texture.pyx:
  `glViewport`, then `glClear`) therefore still drew odd sizes one pixel
  short.

Changes (D-046): VitaGL patch 0001 makes `glViewport` itself use exact half
extents, so every internal re-apply is right; the bridge override is gone.
Freeze diagnostics: `platform/vita/stall_diag.c` logs slow `sceIo*` calls,
main-thread sleeps >= 0.5 s (VitaGL's allocation retries), VitaGL's own
error log (de-duplicated), waits in `SDL_LockAudio`, late or slow audio
callbacks, and every sound Ren'Py opens; the bridge logs GL calls over
250 ms; the hang watchdog logs when one thread holds the GIL 6 s without a
switch, with the GL call in progress (`runtime/python/gilwatch.c`).
faulthandler stays out (7aj). Vita3K (emulator only): fixture passes;
Methods main menu at 60 fps, `audio: opening music/splashscreen.ogg`, one
VitaGL message type (Ren'Py's `GL_TEXTURE_MAX_LEVEL`, harmless), no false
stall reports. Host suite 294 OK.

### 7bl. Device run 18m: freezes follow audio opens; slow 1 KB reads; heap fragmented

Physical Vita, 2026-11-22, `RenPyVita-phase18m-viewport-freezelog.vpk`
(commit `91cdf2b`), 13 minutes of Methods. Logs:
`docs/logs/2026-11-22/phase18m-methods-*`.

- Owner: still freezing; edge lines not reported this time; at the very end
  one image showed Ren'Py's "Out of memory" placeholder.
- `gil:` lines: 14 holds of 8-22 s, almost all by the main thread, **with no
  GL call in progress**; no slow GL call over 450 ms, no VitaGL allocation
  retry (no long main-thread sleep), no VitaGL error but Ren'Py's known
  `GL_TEXTURE_MAX_LEVEL`. Graphics is not the cause.
- Every hold starts within about a second of an `audio: opening <file>` line
  (a new ffmpeg decode thread): Impossibilities, crowd, Mysteries_Everywhere,
  GM_static, Elevator, click sounds. Owner's observation confirmed.
- The audio mixer callback ran for the same 8-22 s (`stall: audio: ... slow
  (worst 22036 ms)`): sound stops during the freeze.
- Slow reads, all 1024 bytes: `sceIoRead(..., 1024 bytes) took 18660 ms`
  (a Python thread), 4005 ms (main thread); the watchdog's own 132-byte log
  write took 16306 ms in the same freeze. 1024 bytes is newlib's stdio
  buffer: `SDL_RWFromFile` (libSDL2 `SDL_rwops.c.obj` imports fopen/fread/
  fseeko) opens every image and sound Ren'Py reads from the RPA through
  stdio, so each file is read 1 KB per `sceIoRead`. An audio decoder and an
  image load reading different parts of the 340 MB archive interleave tiny
  reads; the main thread waits on each one while holding the GIL (image
  loads hold it), and the mixer waits on the decoder.
- Heap: arena 216.3 of 222 MiB with 74-93 MiB in use at the end:
  fragmentation. Each image upload malloc'd and freed 2-3 blocks of
  w x h x 4 bytes (8-9 MB at 1080p: pixel-unpack copy, row repack,
  glCopyTexImage2D readback), each a slightly different size.

Changes: read-only `SDL_RWFromFile` files get a 64 KB stdio buffer
(`stall_diag.c`, `--wrap=SDL_RWFromFile`); the bridge's large buffers are
reused from a pool (blocks of >= 256 KiB rounded up to 1 MiB, at most 32 MiB
cached; `bigbuf_get/put` in `gl_unpack_emul.c`, host test `bigbuf_reuse`);
per-thread read accounting (`io:` lines: threads that spent over 250 ms of a
second in `sceIoRead`); `mem:` lines show the pooled bytes. Vita3K (emulator
only): `read buffers set to 64 KiB ... ok`, Methods main menu 60 fps, pool
23 MiB. Host suite 294 OK (the pool check runs inside the existing unpack-emulation test).

### 7bm. Device run 18n: buffers did not cure the freezes; one read took 22 s

Physical Vita, 2026-11-22, `RenPyVita-phase18n-io-buffers.vpk` (commit
`fccd703`). Logs: `docs/logs/2026-11-22/phase18n-methods-*`.

- Owner: hangs unchanged, the main menu too; the "MOUSE" chapter card now
  shows "Out of memory" and "Failed to decode WEBP".
- 64 KiB buffers active (`read buffers set to 64 KiB ... ok`); per-second read
  totals now 30-90 reads of 64 KiB, 0.3-1 s per second while loading.
- The freezes still start at audio opens (also on the main menu: click
  sounds), 9-23 s each. One is now explicit: `sceIoRead(..., 65536 bytes)
  took 22439 ms` on the main thread, with no other thread reading much in
  that window, and the mixer callback stalled for the same 22 s. A single
  read blocked; bigger buffers cannot help that.
- Heap: arena 205.5 of 222 MiB by 301 s (in use 83-128 MiB, 27 MiB of it the
  7bl buffer pool); from 613 s libwebp `OUT_OF_MEMORY` on small images. The
  pool made fragmentation no better: the large blocks are everyone's (decoded
  surfaces, WebP buffers), not only the bridge's.

Changes (D-047): allocations of 2 MiB or more get their own USER_RW memory
block, freed back to the kernel (`--wrap=malloc,free,calloc,realloc,memalign`
in `platform/vita/heap.c`), falling back to the heap if refused; heap reserve
112 -> 160 MiB and VitaGL's RAM pool leaves 88 MiB (was 40) for these
blocks; VitaGL built with `HAVE_WRAPPED_ALLOCATORS=1` so its GPU-mapped
fallback stays in the heap it maps; upload pool cap 18 MiB. Freeze dump:
every thread created through `sceKernelCreateThread` is registered; when no
frame has been presented for 3 s the log lists each thread's status,
priority, CPU, wait object and CPU time in the last second (`freeze:`
lines), repeated every 5 s while frozen; the first 24 thread creations are
logged with priority and affinity. Vita3K (emulator only): fixture passes;
Methods main menu 60 fps, large blocks peak 58.6 MiB with no fallback, heap
arena 82 MiB at the menu (143 MiB with 18n). Thread creations show SDL's
audio and timer threads created at priority 0 and Python's at 0x9f - to
check on hardware. Host suite 294 OK.

### 7bn. Device run 18o: memory fixed; freezes are decoder threads starving the main thread

Physical Vita, 2026-11-22, `RenPyVita-phase18o-largeblocks-threaddump.vpk`
(commit `3eaa389`). Logs: `docs/logs/2026-11-22/phase18o-methods-*`.

- Owner: the "MOUSE" chapter card renders correctly (no "Out of memory" /
  WebP error); hangs unchanged, dialogue feels more interrupted.
- Memory: heap 174 MiB, arena at most 95 MiB in the first 3 minutes; large
  blocks peak 74 MiB with no fallback to the heap. The fragmentation
  failures are gone.
- Freezes: as before, 9-22 s, starting at audio opens. The thread dumps
  (`freeze:` lines, 734 of them) show the same picture in every freeze:
  two or three `decode: <file>` threads (Ren'Py's ffmpeg decoders, one per
  sound) RUN or READY on cores 0-2 with 1.1-1.2 s of CPU per sampled
  second, at priority **0x9f**; every Python thread READY with 0 ms of CPU;
  SDL's mixer WAIT. Main-menu freeze: decoders for Impossibilities (twice)
  and mainmenutrans; later ones: GM_static (twice) - while the
  Mysteries_Everywhere decoder sleeps (WAIT) as it should.
- Priorities (`thread:` lines): Python threads 0x9f; the main thread 0xa0
  (lower numbers win); SDL creates a thread at its creator's priority, so
  decoders started from Python threads outrank the main thread. The Vita
  kernel does not time-slice threads, so busy decoders kept it off every
  core until they stopped.
- Not the cause, checked: the 7al condition-clock patch is in the linked
  `libpython3.12.a` (no `pthread_condattr_setclock` reference), so GIL waits
  sleep; Vita3K shows ~42 GIL hand-offs per second. All the sounds involved
  are the same kind (Vorbis 44.1 kHz stereo, resampled to 48 kHz), the
  well-behaved Mysteries_Everywhere included, and ffmpeg is a NEON `-O2`
  build, so plain decoding cost does not explain a full core. Ren'Py 8.5
  hands archive sounds to ffmpeg as native `RWopsIO` handles (no GIL per
  read). Why some decoders stay busy is still open.
- Dump bug: the main thread was missing from the dumps (its slot was never
  registered).

Changes: decoder threads are lowered to one step below the main thread
(0xa1) right after creation (`SDL_CreateThread` wrapper, D-048); per-thread
timing of the decoder's calls (`avformat_open_input`,
`avformat_find_stream_info`, `av_read_frame`, `avcodec_send_packet`,
`avcodec_receive_frame`, `swr_convert_frame`, `av_seek_frame`,
`SDL_CondWait`) and of GIL waits/holds through `PyGILState_Ensure/Release`;
`busy:` lines for any non-main thread using over 600 ms of CPU in a second,
with that breakdown; the same breakdown in `freeze:` dumps; the main thread
registered; GIL hand-offs per second in `mem:` lines. Vita3K (emulator
only): `decoder threads run at priority 0xa1 ... ok`, 42 GIL switches/s,
menu 60 fps, no busy threads (Vita3K time-slices, so the spin cannot be
reproduced there). Host suite 294 OK.

### 7bo. Device run 18p: menus smooth; the decoder hog is an FFmpeg -ffast-math bug

Physical Vita, 2026-11-22, `RenPyVita-phase18p-decoder-priority.vpk` (commit
`f095aed`). Logs: `docs/logs/2026-11-22/phase18p-methods-*`.

- Owner: menus very smooth, gameplay much smoother, still some
  long hangs.
- `audio: decoder threads run at priority 0xa1 ... ok`. The new per-call
  breakdown shows where the decoders' time goes: `GM_pasystem1 ... probe 1x
  25348ms` then 109 packets decoded in ~150 ms; `splashscreen.ogg ... probe
  1x 25676ms`; `Sauntering_Around ... probe 1x 35756ms`; `crowd.ogg ... open
  1x 16013ms`. Decoding is cheap; opening/probing takes 10-36 s each.
- Remaining hangs: while decoders sat in those calls, every file operation
  in the process stalled 5-15 s (`sceIoGetstat ... took 14711 ms`, log writes
  14 s, `sceIoRemove playtime.txt` 14 s), and the main thread waited on them.
- **Reproduced in Vita3K** (emulator only): `avformat_find_stream_info took
  41051 ms` for splashscreen.ogg, with ~60 ms in every wrappable call inside
  it and no file reads. Vita3K's GDB stub drops the connection on interrupt,
  so a stack sampler was added: while a thread is in a slow open/probe the
  watchdog reads its stack (read only) and counts return addresses into the
  code segment. 39 samples: `avformat_find_stream_info+0x13b0` (call to
  `av_ts_make_time_string2`) -> `snprintf` -> `_svfprintf_r`.
- Root cause, from the disassembly of the SDK's `av_ts_make_time_string2`:
  `precision = (isfinite(log) && log < 0) ? -log + 5 : 6` with `log =
  -INFINITY` for a zero timestamp. FFmpeg is built with `-ffast-math`
  (vdpm configure flags), the `isfinite` test is gone, `5 - (-inf)` is
  converted to `INT_MAX`, and newlib's `snprintf("%.*f", INT_MAX, 0.0)`
  generates ~2^31 digits. `avformat_find_stream_info` formats each stream's
  start time (0 for Ogg) for an AV_LOG_DEBUG line whose arguments are
  evaluated regardless of the log level. Every sound Ren'Py opened cost
  25-42 s of CPU before playing.

Fix (D-049): `platform/vita/ffmpeg_fixes.c` replaces
`av_ts_make_time_string2` at link time (`--wrap`, 4 call sites redirected)
with a version compiled without `-ffast-math` and a precision cap. Vita3K:
no open/probe over 200 ms any more (was 41-42 s); Methods menu 60 fps.
Also: slow open/probe calls are logged with a breakdown of the calls inside
them and, when over 2 s, a stack sample; Vita3K's config was restored
(`gdbstub: false`). Host suite 294 OK.

### 7bp. Device run 18q: Methods plays smoothly

Physical Vita, 2026-11-22, `RenPyVita-phase18q-ffmpeg-probe-fix.vpk` (commit
`c6da749`). Logs: `docs/logs/2026-11-22/phase18q-methods-*`.

- Owner: the game now runs smoothly and fast,
  loads slow but acceptable; loading a save takes about 10 s.
- Log: no slow open/probe line, no `gil:` hold, no busy decoder; the only
  `busy:` thread is Ren'Py's image preloader (0.6-1.3 s of CPU in a second
  while decoding images). Three freeze dumps, all in the first 90 s (start-up
  and first menu load). Heap arena peaked at 148 of 174 MiB; large blocks
  peak 78.5 MiB, never fell back to the heap.

### 7bq. Milestone 19: touchscreen, Select overlay, picker hint (device pending)

Owner's requests: the touchscreen as a mouse (tap = click on the hit area,
hold and drag = drag & drop), a RenPy-Vita menu on Select (Continue Game,
Restart Current Game, Exit to RenPy-Vita menu), and the line "Games should be
unzipped into ..." under the picker's list.

- Touch: Ren'Py blocks SDL finger events and relies on SDL's touch-to-mouse
  synthesis (`SDL_TOUCH_MOUSE_EVENTS=1`). In Vita3K the touch panel reported
  touches (`sceTouchPeek`) but no mouse event reached Ren'Py. SDL 2.32.8
  (`SDL_mouse.c`) applies the Vita default for
  `SDL_HINT_VITA_TOUCH_MOUSE_DEVICE` ("0", front panel -> device 1) only when
  the hint is set; unset, `vita_touch_mouse_device` stays 0 and matches no
  panel. `run_chosen_game` now sets the hint to "0". Vita3K, with
  `tests/fixtures/touch_game` (mouse messages posted to the window):
  `mouse button 1 down ... (from touch)` -> `TOUCH-TEST: button tapped`; a
  drag -> `box dropped at (1490, 690) on target`, `target received box`.
  The first 24 touch/mouse events of a run are logged (`input:` lines).
- Overlay (D-051, `vita_launcher.py`): `config.map_pad_event` sends Select
  (`pad_back_press`, rollback by default; L/left trigger keep rollback) to a
  `renpyvita_overlay` event; a `Keymap` added to `config.underlay` when the
  display starts opens a modal screen in a new context
  (`invoke_in_new_context` + `call_screen`); Restart = `renpy.full_restart()`,
  Exit = `renpy.quit()`. Two faults found on the way: Ren'Py's
  `renpy.backup` pickles `renpy.config` and could not pickle the callbacks
  (the launcher is executed from source more than once) -> they live in a
  `_renpyvita_overlay` module; a `Keymap` name must exist in
  `config.keymap` ("Invalid key specifier") -> registered with no keys.
  Vita3K self-test (fixture with `game/selftest.txt`, posting the
  controller's events): `overlay: continue`, `overlay: restart` (game
  restarts), `overlay: exit` (exit status 0). Screenshot (Vita3K window
  only): centred card, Continue focused.
- After a normal game exit the app relaunches itself into the picker
  (`sceAppMgrLoadExec("app0:eboot.bin")`, clocks back to defaults). Vita3K
  returns 0 without relaunching, so this needs the device.
- Picker: "Games should be unzipped into ux0:data/RenPy-Vita/games." centred
  between the list and the bottom bar (the folder the scanner reads).
- Methods in Vita3K: overlay installed, menu 60 fps, no exception. Host
  suite 296 OK (overlay mapping and pickling tests added).

Device result (2026-11-22, physical Vita, `RenPyVita-phase19a-touch-overlay.vpk`,
commit `9bfc05c`): owner: the touchscreen works well
(drag & drop not yet tried in a game); the Select menu works and "Exit to
RenPy-Vita menu" relaunched into the picker (the picker's log shows a fresh
start). The relaunch truncated `log.txt`, so the game session's log is lost;
`boot_stacks.txt` survived (`docs/logs/2026-11-22/phase19a-*`). Owner: the overlay hung briefly before opening the first time; Methods' options
menu took a while to open.

### 7br. Milestone 19b: launcher-style overlay, warm-up, CPU premultiply, previous log kept

- First overlay opening: the snapshot during it has the main thread in
  `text.py` `glyphs` - the overlay used DejaVu Sans, which Methods never
  loads, so the first opening loaded two 750 KB fonts and rasterised every
  glyph. The overlay now uses the launcher's Montserrat (`app0:/fonts`) and
  lays out all its strings once when the display starts (`overlay: warmed up
  in 344-631 ms` in Vita3K, hidden in the game's start-up); `overlay: shown
  N ms after Select` is logged.
- Overlay style (owner: rounded like the launcher): white rounded card,
  pill-shaped rows (yellow selected, light grey idle), uppercase Montserrat
  ExtraBold. Ren'Py has no rounded rectangle: small anti-aliased rounded
  squares are generated as PNG data at start-up and stretched with `Frame`.
- Options menu: the snapshots show Ren'Py's game menu drawing for the first
  time while the preloader decodes images. Every image went through
  upstream's FBO premultiply pass ending in `glCopyTexImage2D`, which the
  bridge serves with `glReadPixels` (a GPU wait plus a copy; 250-260 ms per
  1920x1080 image measured in 18m). Native patch 0003
  (`0003-gl2texture-cpu-premultiply.patch`): with
  `RENPY_VITA_CPU_PREMULTIPLY=1` (set by the launcher) `load_gltexture`
  premultiplies on the CPU (`round(c * a / 255)`) into a scratch buffer and
  uploads once; upstream's path is the fallback. Vita3K (emulator only):
  images uploaded this way render for the first time (its read-back returned
  empty textures): the overlay's corner images, and Methods' "choose
  language" screen with its artwork, correct colours and edges. That screen
  is also why Methods' menu music never opened in Vita3K. Device timing
  pending.
- The previous run's log is kept as `ux0:data/RenPy-Vita/log-previous.txt`
  (a game's exit relaunches the app, which truncated `log.txt`).
- Unexplained, log lost: a 20 s gap in the stack snapshots at +424-444 s,
  starting in `pgrender.copy_surface`, while the title screen loaded after
  "Restart Current Game".
- Host suite 296 OK.

Device result (2026-11-22, physical Vita, commit `b2c3e68`; logs
`docs/logs/2026-11-22/phase19b-*`): owner: everything worked as expected;
`overlay: shown 9 ms after Select`; the log of the previous run was kept.
But `overlay: warmed up in 7621 ms` (344-631 ms in Vita3K), before the
game's first frame: the `io:` lines show the main thread reading
4.3-4.9 MB per second for those 7 s, 82-88 reads of ~55 KB each, one
seek before every read - about 33 MB to load two 280 KB fonts.

### 7bs. Milestone 19c: block-cached files for SDL_RWFromFile (D-053)

Cause of the 7.6 s: the 18n fix gave SDL's stdio files a 64 KB buffer;
newlib's `setvbuf` disables in-buffer seeks when the buffer size differs
from the file's block size (`__SNPT`), so every seek discarded the buffer.
FreeType reads fonts in small pieces at scattered offsets (through Python's
8 KB BufferedReader), and each became a 64 KB card read. That cost every
game, at every new glyph, not only the overlay.

Fix: `platform/vita/rwops_file.c` replaces `SDL_RWFromFile` for read-only
files with its own reader: four cached 16 KB blocks per file (LRU), small
reads from a cached block cost no I/O, reads of 16 KB or more go straight to
the file with one `sceIoPread`, seeks are arithmetic. The 64 KB `setvbuf`
wrapper is removed. Host test `test_rwops_file.py` fuzzes the core (20000
random seeks and reads, every byte compared; 400 scattered small reads in
two blocks cost 2 reads; sequential small reads one read per block).
Vita3K (emulator only): Methods' fonts (Latin and CJK), images and audio
load through it; no thread over 250 ms of reading per second. Host suite
297 OK.

Pending device run: `RenPyVita-phase19c-block-cached-files.vpk`. Expect the
overlay warm-up well under a second and no `io:` reading bursts at start-up.

Device result (2026-11-22, physical Vita, commit `f7de4d0`; logs
`docs/logs/2026-11-22/phase19c-*`): `overlay: warmed up in 1281-1304 ms`
(was 7621). portraitofaghost-1.2-market (Ren'Py 8.2.1): worked
without any problem. JustKissHerAlready-1.1-pc (8.2.3): stuck at the player-name
input - no way to type, and no button submitting the pre-filled name.
WaniGame-1.10.2-DEMO-steam (8.3.7) not started: it uses 9 WebM VP9 videos
(mostly 1920x1080, some mask movies), and the SDK's FFmpeg has no VP8/VP9,
Theora or H.264 decoder (video decoders: mpeg4, cinepak, svq1).

### 7bt. Milestone 20a: text input with the Vita keyboard; Cross is Enter (D-054)

- Ren'Py's `Input` takes text from SDL text events. SDL's Vita keyboard
  (`VITA_ShowScreenKeyboard`) never opened (it needs a window flagged with
  input focus) and would not fit anyway: it starts empty, and on close sends
  the typed text even after Cancel, which Ren'Py appends to the pre-filled
  name. Disabled (`SDL_HINT_ENABLE_SCREEN_KEYBOARD=0`).
- Ours: `_renpyvita.ime_open/ime_poll` (pyhost.c, `sceImeDialog`); the
  launcher tracks the editable `Input` Ren'Py last drew (wrapped
  `Input.render`), opens the keyboard by itself once per input (periodic
  callback queues an event; the keymap runs a modal poll screen in a new
  context), pre-filled with the input's text, title "Enter text", limited to
  the input's length; OK replaces the text through the input's own
  allow/exclude/length rules, Cancel keeps it; Triangle reopens it while an
  input is on screen.
- Cross also sends `input_enter` (upstream binds it to the keyboard's Return
  only), so a pre-filled input can be submitted.
- The Select/keyboard keymap is now also on the overlay layer, so a modal
  game screen does not block it.
- Host twin with a stand-in keyboard (`TWIN_FAKE_IME`, new
  `tests/fixtures/input_game`): opened with text 'Bob', max 12; "Eileen the
  Great" -> `name='Eileen the G'` after Cross. Vita3K: the real dialog opens
  pre-filled with "Bob"; a Cross pressed while it is open does not reach the
  game. A first Vita3K run failed with `SystemError: PY_SSIZE_T_CLEAN macro
  must be defined for '#' formats` (fixed in pyhost.c; the host twin's fake
  hid it). Host suite 297 OK.

Pending device run: `RenPyVita-phase20a-keyboard.vpk`, with
JustKissHerAlready and `input_game` (owner's desktop).

### 7bu. Milestone 21a: movie decoders; WaniGame starts (D-055, D-056)

WaniGame-1.10.2-DEMO-steam (Ren'Py 8.3.7) plays 9 WebM VP9 movies (mostly
1920x1080; the main menu's logo is a 1056x950 VP9 movie with a VP9 alpha-mask
movie). The SDK's FFmpeg had no VP8/VP9/Theora/H.264 decoder.

- FFmpeg 9.0.2 built by us (`tests/device/renpy_native/build_ffmpeg.sh`,
  D-055): same release and configure base as vdpm's package (headers
  byte-identical, so Ren'Py's ffmedia links unchanged), plus vp8, vp9,
  theora and h264 decoders and parsers; without `-ffast-math` (the 7bo
  timestamp bug), `--enable-small`, encoders and LAME. Linked by path.
  LAME and mpg123 left the link: nothing references them (same binary size).
- Threading: Ren'Py opens decoders with `threads=auto`; FFmpeg counts CPUs
  with `sysconf(_SC_NPROCESSORS_ONLN)`, which newlib on the Vita answers with
  -1 (EINVAL; disassembled), so every decoder runs single-threaded on Ren'Py's
  per-movie thread (priority 0xa1, below the main thread). No new threads.
- `video:` log lines (`platform/vita/video_stats.c`): each new stream (codec,
  size, pixel format, decoder threads) and, every 10 s with video, frames
  decoded and decode ms/frame, frames shown and RGBA conversion ms/frame
  (`sws_scale`, wrapped), frames dropped late.

Getting WaniGame to start took four engine-compatibility fixes (D-056), each
found in Vita3K or the host twin:

1. `from socket import gethostbyname, gethostname`: `_socket` was not built.
   CPython's socketmodule needs `SOMAXCONN` and `h_errno`, which newlib lacks
   (`cpython-3.12.8-vita-socket.patch` defines them under `PY_VITA_NEWLIB`);
   newlib's `gethostname`/`gethostbyname` go through SceNet. Without Wi-Fi
   they fail where a PC answers, so the launcher gives the offline PC
   answers for the own host name only ("localhost", 127.0.0.1).
2. `renpy.loader.cleardirfiles()`: in 8.3.7, gone in 8.5.3. Restored with
   8.3.7's behaviour (clearing the same lists 8.5.3's `index_files()`
   clears), compiled into `renpy.loader`'s namespace so it pickles by
   reference; never replaces an existing function.
3. `import _renpytfd` on every non-Android platform: the tinyfiledialogs
   module is not built for the Vita. A pure-Python stand-in
   (`runtime/renpy/overlay/renpy/tfd.py`) answers every dialog as closed
   (None, or 0 / 1 for an OK-only message box) and logs the call; Ren'Py's
   own `import renpy.tfd` registers it as `_renpytfd`.
4. `print()` in game code: `AttributeError: 'NoneType' object has no
   attribute 'write'`. The Vita starts Python without stdio; upstream's
   `bootstrap.null_files()` would replace it, but the launcher imports
   `renpy.log` first and that module keeps the then-None files. The launcher
   now applies the same rule before that import.

The host twin's CPython (same patched source) also gained `_socket`, and its
`play` mode now creates `base/` itself (`build_host_twin.sh` recreates the
twin folder empty).

Results:
- Host twin: WaniGame runs through init to the main menu.
- Vita3K (emulator only): language screen, then the main menu at 60 fps with
  the logo movie and its mask composited correctly; `find_stream_info` on the
  logo took 215 ms (first frame decode 174 ms). No errors.
- Host suite: 301 OK (skipped 1).

Superseded before any device run by 7bv (no movie got past its first
frame).

### 7bv. Milestone 21b: movies advance; video fixture (D-055)

New fixture `tests/fixtures/video_game`: `make_fixture.sh DEST` compiles
`make_clip.c` against the PC's FFmpeg and writes six synthetic 6 s / 30 fps
clips (VP9 1920x1080 at 4 Mbit/s, 1280x720, 960x540; VP8, Theora and H.264
at 960x540; about 9 MB, generated, not committed). The game plays each
through Ren'Py's `Movie` displayable with a hard pause and logs, per clip:
frames displayed (new movie textures, counted in Python on any platform),
frames decoded / converted / dropped and ms per frame for decoding and RGBA
conversion (`_renpyvita.video_stats()`, new), and the screen frame rate.

First Vita3K run: every clip displayed 1 of 180 frames; the decoder stopped
after filling its 3-frame queue. Narrowed down step by step:
- the `video:` line now also reports how far `av_gettime()` advanced:
  10.01 s per 10 s, so FFmpeg's clock is fine;
- a probe on `renpy.display.video.frequent()`: the channel plays (its
  position advances), `frequent()` runs ~60 times a second, but
  `video_ready()` was true only twice per clip;
- the first frames' timestamps were right (0, 33, 67, 100 ms at 1/1000).
- Cause: the native modules were compiled with `-fsingle-precision-constant`
  (in `build_renpy_native.sh` since Phase 14, no recorded reason; upstream
  does not use it). It makes every floating-point literal a float, so
  ffmedia's `current_time = SPEED * av_gettime() * 1e-6` was computed in
  float: about 1.8e9 s with a 24-bit mantissa, a resolution of about two
  minutes. The movie clock stood still; only a movie's first frame (shown
  unconditionally) ever became due. The host twin, built without the flag,
  displayed 178-179/180 frames per clip.
- Fix: flag removed; all 72 native modules rebuilt (72 ok). Every upstream
  native module now computes with upstream's precision. Other arithmetic the
  flag may have changed (audio fades, transforms) was not audited one by
  one; it now matches upstream.

Vita3K after the fix (emulator only; the console's speed differs):

| Clip | Displayed / 180 | Decode ms/frame | RGBA ms/frame | Screen fps |
|---|---|---|---|---|
| VP9 1920x1080 | 13 (165 dropped late) | 34.8 | 12.3 | 53.9 |
| VP9 1280x720 | 165 | 17.0 | 5.1 | 58.0 |
| VP9 960x540 | 170 | 10.6 | 2.9 | 58.4 |
| VP8 960x540 | 177 | 10.6 | 2.9 | 59.6 |
| Theora 960x540 | 179 | 7.3 | 2.9 | 59.9 |
| H.264 960x540 | 169 | 12.6 | 2.9 | 57.9 |

WaniGame still starts and renders after the native rebuild. Host suite 301
OK.

Pending device run: `RenPyVita-phase21b-video.vpk` with `video_game`
(owner's desktop) and WaniGame.

### 7bw. Device run 21b: movie decode cost; keyboard refused by the system

Physical Vita, `RenPyVita-phase21b-video.vpk` (commit `b65dbd9`), CPU 444 MHz /
GPU 222 MHz; logs `docs/logs/2026-11-22/phase21b-*`.

`video_game`, two runs (numbers from the first; the second within a few %):

| Clip | Displayed / 180 | Decoded | Decode ms/frame (max fps) | RGBA ms/frame | Screen fps |
|---|---|---|---|---|---|
| VP9 1920x1080 | 2 | 31 | 190.9 (5.2) | 35.5 | 40.1 |
| VP9 1280x720 | 3 | 73 | 95.2 (10.5) | 16.8 | 52.5 |
| VP9 960x540 | 6 | 127 | 48.7 (20.5) | 10.3 | 54.5 |
| VP8 960x540 | 11 | 138 | 42.5 (23.5) | 10.1 | 56.5 |
| Theora 960x540 | 64 | 180 | 27.5 (36.4) | 10.1 | 44.7 |
| H.264 960x540 | 7 | 130 | 46.4 (21.5) | 10.0 | 56.0 |

- The decode thread used 86-97% of one core throughout (`busy:` lines), so
  these are single-core costs. The movie clock advanced with real time.
- Software decoding cannot play these in real time: decode plus RGBA
  conversion exceeds the 33 ms a 30 fps frame allows for every clip, even
  Theora (27.5 + 10.1 ms); Ren'Py then drops late frames, which is why even
  Theora showed only about a third. H.264 in software is no faster than
  VP9 (46.4 vs 48.7 ms at 960x540).
- The first clip's decode thread showed priority 0x9f (above the main
  thread's 0xa0) in its first `busy:` line; later ones 0xa1. Not yet
  explained.

JustKissHerAlready-1.1-pc: the keyboard was requested when the name box
appeared and on every Triangle press, with the input's limit (15), but
`sceImeDialogInit` returned 0x800204c4 every time; Cross submitted the
pre-filled name (works). 0x800204c4 is not in the SDK headers (common
dialog range). Cause found in VitaGL's source: we passed a 1 MiB "CDLG" pool
to `vglInitWithCustomSizes` (since 7p). Pinned VitaGL allocates that from
the memory the system reserves for common dialogs
(`SCE_KERNEL_MEMBLOCK_TYPE_USER_MAIN_CDIALOG_RW`), uses it for textures and
sets `vgl_has_cdlg_support = GL_FALSE`, so even `vglSwapBuffers(GL_TRUE)`
never calls `sceCommonDialogUpdate`. Vita3K draws dialogs itself and was
unaffected. Fix: no CDLG pool (0); and while the keyboard is open, the
launcher's keyboard screen requests every frame (a Transform function
returning 0), because the system draws the dialog into each presented
frame and an idle Ren'Py presents none. Vita3K: dialog opens, game presents
58 fps under it. Host suite 301 OK.

Pending device run: `RenPyVita-phase21c-keyboard.vpk` with
JustKissHerAlready.

### 7bx. Device run 21c: the keyboard opens; Triangle-only with a hint (D-054)

Physical Vita, `RenPyVita-phase21c-keyboard.vpk` (commit `8c061b9`), log
`docs/logs/2026-11-22/phase21c-justkissheralready-log.txt`.

- The system keyboard now opens on the console (`ime: keyboard opened (max
  15 characters)`): the CDLG-pool fix of 7bw works. OK returned the typed
  name (6 characters).
- Two problems (owner): it opened as soon as the name box appeared, before
  the question could be read; and after every OK or Cancel it came back
  about 0.1 s later (log: 12 open/close cycles). Cause of the second: while
  the keyboard runs in its own context the game's input is not drawn; after
  1 s unseen the auto-open re-armed, so the same input looked new.
- Owner's design, implemented: no automatic opening. While an editable
  input is on screen, a hint in the top right corner reads "Press (Triangle
  icon) to open the keyboard" (dark pill, Montserrat, the icon drawn as a
  light disc with a green triangle outline; `triangle_icon_png`). Triangle
  or a tap on the hint opens the keyboard; the hint is a button the d-pad
  never focuses. It is an always-shown screen (`config.always_shown_screens`,
  zorder 1999), so it also appears in game menus (save names); it hides
  while the keyboard or the Select overlay is open. Fonts fall back to
  Ren'Py's DejaVuSans-Bold where the app's are missing (the host twin
  crashed on `app0:/fonts/...` before: the hint is drawn unasked).
- Multiple inputs: the hint and Triangle follow the input Ren'Py currently
  makes editable (with InputValues only one is; the player switches by
  selecting another box, as on a PC).
- Host twin (`input_game`, stand-in keyboard, self-test now presses
  Triangle at 4 s and Cross at 10 s): one opening only, `name='Eileen the
  G'`. Vita3K: hint drawn top right, the game's question readable. Host
  suite 302 OK (new icon test).

Pending device run: `RenPyVita-phase21d-keyboard-hint.vpk` with
JustKissHerAlready.

Device result (owner, 2026-11-22): keyboard input worked perfectly; JustKissHerAlready played through to the end, very smoothly.

### 7by. Milestone 22: hardware H.264 decoding (D-058)

- `h264_vita`, an FFmpeg decoder for the Vita's AVC hardware (SceAvcdec):
  `platform/vita/ffmpeg/vitaavcdec.c`, copied into our FFmpeg 9.0.2 and
  registered by `third_party/patches/ffmpeg-9.0.2-vita-avcdec.patch`
  (allcodecs.c after the software h264, so FFmpeg's default is unchanged;
  Makefile; configure selects the h264_mp4toannexb filter and h264parse).
  Packets reach it in Annex B form; each access unit is copied to
  physically contiguous memory and decoded with `sceAvcdecDecode` into
  physically contiguous uncached memory (user mode cannot invalidate the
  data cache), RGBA with alpha 255, then copied into the frame. The SPS
  sizes the decoder (reference frames: max(num_ref_frames,
  num_reorder_frames) + 1). Timestamps: the hardware's when it is one sent,
  else the smallest pending. End of stream: `sceAvcdecDecodeStop` (declared
  by us; vita-headers PR #892). Refused (software instead): not 8-bit 4:2:0
  progressive Baseline/Main/High, over 1920x1088 or 1280x720 in area (the
  game-application limit, as Vita3K enforces it), no SPS in the header.
- App side (`platform/vita/video_hw.c`): the `avcodec_open2` wrapper opens
  `h264_vita` for Ren'Py's H.264 decoders (not for FFmpeg's probing inside
  `avformat_open_input`/`find_stream_info`) and reopens the software decoder
  when it refuses. Loads `SCE_SYSMODULE_AVCDEC` first (weak stub linked, so
  the app starts without it). Switch files in `ux0:data/RenPy-Vita/`:
  `video-hw-off.txt`, `video-hw-yuv.txt` (YUV output; Vita3K emulates only
  that, and its firmware sysmodule cannot load the module - 0xc05a1000 - so
  with this switch the load failure is ignored).
- FFmpeg's messages are now in the RenPy-Vita log (`ffmpeg: [...]`): its
  default logger wrote to a stderr that does not exist on the Vita. Errors
  from anything (20 lines per 10 s), and the hardware decoder's info lines.
- Fixture `video_game` gained H.264 1280x720.
- Vita3K (emulator only, YUV switch): both H.264 clips open on the hardware
  decoder (960x540: 5 reference frames, 3840 KiB; 1280x720: 6912 KiB),
  timestamps come back unchanged (0, 512, 1024 at 1/15360), 172 and 171 of
  180 frames displayed; the picture is right. RGBA output is not emulated:
  its colours and speed are for the device.

Pending device run: `RenPyVita-phase22-h264-hw.vpk` with `video_game`
(the H.264 clips should look like the others and show nearly every frame).

### 7bz. Milestone 23: converting movies on the Vita, or on a PC (D-059)

What the launcher does when a game with movie files is chosen:
1. `app/movie_prep.c` lists the loose movie files under game/ and sorts
   them: plays in hardware as it is (H.264 Baseline/Main/High, 8-bit 4:2:0,
   progressive, up to 1280x720 in area), converted, to convert, failed.
   Verdicts and probe results are kept in
   `ux0:data/RenPy-Vita/cache/<game folder>/movies.txt` and reused while a
   file's size and mtime (or, for a cache made on a PC, its fingerprint:
   FNV-1a 64 of size + first MiB + last MiB) are unchanged: movies are
   probed once.
2. If some need converting (and the player has not declined this set), a
   dialog: "Convert on the Vita" / "Play without converting" (remembered
   for this set) / "Back", saying that a PC is much faster
   (`tools/convert_movies.py`).
3. Converting: a worker thread runs `assets/movie_convert.c` per movie:
   decode (FFmpeg, 3 threads), scale to fit 960x544 (aspect kept, never
   enlarged), x264 (preset veryfast, CRF 21, High, 3 threads), Matroska with
   the audio streams copied, timestamps kept; written as `<file>.part`,
   renamed when complete, movies.txt updated after each movie. Progress
   card: movie n of N, a bar over the movie time, the time left estimated
   from the speed so far; Circle stops (finished movies are kept). Power
   tick each second (no dimming or sleep), CPU at 444 MHz.
4. The game starts with `RENPY_VITA_MOVIE_CACHE` set; `vita_launcher.py`
   installs `config.file_open_callback` (after the game's init, keeping a
   game's own callback for everything else): Ren'Py opens the converted copy
   under the original's name (FFmpeg probes the content, so a Matroska file
   named .webm plays). The game's files are never changed.

New pieces and fixes found on the way:
- x264 (pinned stable-branch commit b35605ac, `build_x264.sh`, GPL, D-057):
  NEON assembly, POSIX threads, 8-bit 4:2:0. Patch
  `x264-b35605ac-vita-cpu.patch`: newlib has no `sched_getaffinity` (3 cores
  for applications), and the Cortex-A9 "fast NEON MRC" answer is given
  directly instead of x264 reading the performance-counter registers
  (Vita3K died on it).
- FFmpeg now `--enable-gpl --enable-libx264`, Matroska muxer.
- Threads: every thread created while converting starts one priority below
  the launcher's UI thread (`stall_diag_force_new_thread_priority`; the Vita
  does not time-slice equal priorities). pthreads created without
  attributes get 1 MiB stacks (`__wrap_pthread_create`): the default 32 KiB
  overflowed in FFmpeg's VP8 frame threads (Vita3K died in the second
  movie; it would on the device too).
- FFmpeg paths on the Vita need a `file:` prefix ("ux0:" reads as a
  protocol name).
- `RENPY_VITA_MOVIE_CACHE` must be set before Python starts (the launcher's
  self-test starts it; `os.environ` is read once).
- PC tool `tools/convert_movies.py`: same rules, size, settings, fingerprint
  and movies.txt; uses the PC's ffmpeg/ffprobe; copies to
  `ux0:data/RenPy-Vita/cache/<game folder>/`.

Tests:
- Host: `test_movie_convert` (the C converter against the PC's FFmpeg: a
  1280x720 VP9 + Opus WebM becomes H.264 High 960x540 that the hardware
  rules accept, audio kept, duration within 0.1 s; cancel leaves no file;
  missing source reports), `test_convert_movies_tool` (C and Python give
  the same fingerprints across the 1 MiB boundaries and the same sizes; a
  run with stand-in ffmpeg/ffprobe writes a cache the launcher maps),
  `test_vita_launcher.TestMovieCache` (mapping, case, missing files,
  `..`, chaining), `test_picker` (dialog choices, Circle, progress cancel;
  previews). Suite 310 OK.
- Vita3K (emulator only; YUV switch): `video_game` with `autoconvert.txt`:
  7 movies probed in 0.7 s (2 H.264 play as they are), 5 converted in 30 s
  of emulated time; on the next start "0 probed", the 5 converted copies
  replace their originals and every clip plays on the hardware decoder,
  170-175 of 180 frames displayed.

- Vita3K, WaniGame (real content): 9 movies (vp9 and, for two logo masks,
  MPEG-4 Part 2 in WebM; one under tl/ru/) probed in 1.6 s and converted in
  100 s of emulated time (40 s of movie); the game then started with the 9
  converted copies replacing their originals.

Addendum (owner's request): Options (Triangle) > "Convert movies" runs the
same check, question ("Convert on the Vita" / "Back") and progress for the
selected game at any time, also after "play without converting" (which
converting clears), and returns to the list. Says so when the game has no
loose movies or none left to convert. Host: `test_picker` (Options >
Convert movies = action 6; diagnostics moved one down). Not run in Vita3K
(needs a button press the emulator only takes with focus).

Pending device run: `RenPyVita-phase23b-convert-option.vpk` with `video_game`
(delete `ux0:data/RenPy-Vita/cache/video_game` first) and WaniGame: the
conversion speed on the console and the picture of the converted movies.

### 7ca. Device run 23b: conversion on the console; WaniGame's copy unreadable in places

Physical Vita, `RenPyVita-phase23b-convert-option.vpk` (commit `ca3730f`),
logs `docs/logs/2026-11-23/phase23b-*`.

- Conversion on the console works: WaniGame, 7 movies, 34 s of movie in
  254 s. Per movie: 1920x1080 VP9 2.3-2.9 fps (0.10-0.12x real time),
  1056x950 VP9 5.4 fps, 1056x950 MPEG-4 masks 9.5 fps. WaniGame's VP9 is
  10-bit (`yuv420p10le`), which FFmpeg decodes slowly; the 8-bit fixture
  clips are not representative of it.
- The game then stopped before its script loaded (owner: it crashed after the game's splash screen): Ren'Py's file index (`index_files` ->
  `walkdir` -> `DirEntry.is_dir()`) raised `OSError: [Errno 22] Invalid
  argument: .../game/00src/phone/phone/apps/calendar/calendar.rpy`, on
  both starts. newlib's `_stat_r` returns the failure of `sceIoGetstat`
  itself (the date conversion's result is ignored; the errno is the SCE
  code's low byte, so the raw code is unknown). The console's copy differs
  from the PC's: the picker counts 248 .rpy / 248 .rpyc / 233,848,291 bytes
  on the console against 335 / 335 / 235,502,956 for the copy used in
  Vita3K (images, audio, movies equal), and the movie scan found 7 of the
  9 movies (the two under tl/ru/ missing): the memory card lists entries
  it cannot open by name. Most likely a damaged or incomplete copy; the
  owner is asked to copy the game again. (Wrong: see 7cb, a folder depth
  limit.)
- Changes: Ren'Py's `walkdir` is replaced (compiled into renpy.loader's
  namespace) by upstream's code that logs and skips an entry whose type
  cannot be read or a subfolder that cannot be opened
  (`files: cannot read ...`), with an in-game notice ("N game files could
  not be read from the memory card ...") when the display starts; the
  movie scan logs the raw `sceIoGetstat` code for such entries. Host test
  `TestTolerantWalkdir`. Vita3K: WaniGame boots as before.
- Owner's requests: the movie question is now "This game has N movies
  (formats, length), which the Vita cannot play smoothly. Converting them
  would make the game much smoother. / You can also use your PC to convert
  these videos much quicker, using tools/convert_movies.py." (formats shown
  as VP9, MPEG-4, ...); `convert_movies.py` explains the copying step by
  step and asks for the folder when double-clicked. The list's "has N movie
  files; movies do not play yet" warning is gone. The owner's icon and
  LiveArea artwork (`assets/vita/artwork/`) is converted by
  `tools/make_vita_artwork.py` (Pillow 12.0.0 resizes and reduces to 256
  colours; the project's `tools/vita_icon.py` encoder writes the files, as
  the installer rejects non-palette images with 0x8010113D) to the sizes
  and 8-bit palette PNGs the Vita requires: icon0 128x128 (transparent corners),
  pic0 960x544, LiveArea bg0 840x500 and startup 280x158 (281 wide: last
  column trimmed), template.xml style a1. Host suite 312 OK (the first
  commit of this step had broken the icon's byte-for-byte test by writing
  it with Pillow; fixed in the next).

Pending device run: `RenPyVita-phase23c-livearea.vpk`, with WaniGame copied
again.

### 7cb. Device run 23c: the Vita's folder depth limit; LiveArea; start-up splash

Physical Vita, `RenPyVita-phase23c-livearea.vpk` (commit `75d64e6`), WaniGame
deleted and copied again; logs `docs/logs/2026-11-23/phase23c-*`.

- Same failure on the fresh copy, same files: the raw code is now logged,
  `sceIoGetstat 0x80010016` for every file in `game/00src/phone/phone/apps/*/`
  (and the two tl/ru movies). 7ca's "damaged copy" diagnosis was wrong.
  All 20 logged failures are paths with 11 components below ux0: (10
  slashes), none shallower; files with 10 (`.../apps/applications.rpy`)
  open, as do longer paths that are less deep. Ren'Py's walk counted 75
  unreadable entries: the 55 files at that depth on the PC copy plus the
  folders there (whose contents it cannot reach). An informal Vita error
  list names 0x80010016 "subdirectory limit reached" in this use. Rule
  used: **the Vita opens nothing more than 10 components below a device
  root**; readdir still lists such entries. `ux0:data/RenPy-Vita/games/
  <game>/game` uses 5; WaniGame nests 8 more (13).
- The tolerant walk let the game start, but its scripts in those folders
  were missing: `NameError`s, and the in-game notice (the game's notify
  screen) failed too. The notice is gone (log only).
- Fix: the picker measures each game's deepest entry (`deepest`,
  `game_path_depth`; on the console it sees up to 11). Before a game too
  deep for its place starts, a dialog explains it and offers "Move it and
  play" (`sceIoRename` of the folder to `ux0:<folder>`: same card,
  instant; 3 components gained; saves, play time and converted movies are
  keyed by folder name and stay), "Play anyway" or "Back"; the game is
  inspected again at its new place. Games directly in ux0: are listed too
  (`game_library_scan_root`: only folders with a game/ folder; others,
  like ux0:app, are not walked). Test hook `automove.txt`.
- Converted movies are stored flat: `movies/<FNV-1a 64 of the path>.mkv`
  (`movie_cache_name`, same in C, the launcher and the PC tool; host test
  compares all three), so the cache cannot nest too deep either; copies in
  the old layout are renamed on first use.
- LiveArea (owner's photo): the system's generic LiveArea, while the icon
  changed. The files match VitaSDK's sample template (with bg0.png named
  consistently) and are valid palette PNGs (the install would refuse them
  otherwise); an update installed over an existing app keeps the LiveArea
  the system stored at the first install. Owner asked to delete the app and
  install again (VitaShell's "Refresh LiveArea" is the alternative).
- pic0.png is a picture the system keeps with the icon, not a start-up
  screen: the app now draws it full screen while the picker scans the games
  (`show_splash`).
- Vita3K (emulator only; no depth limit there, but the measured depth
  triggers the dialog): WaniGame depth 13 -> moved to ux0: in 0.07 s ->
  deepest 10 -> the 9 cached movies renamed to the flat layout -> the game
  started with them; next start: "1 game directly in ux0:"; splash shown.
  Host suite 315 OK.

Pending device run: `RenPyVita-phase23d-depth.vpk` (delete the app first
for the LiveArea), WaniGame moved with the new dialog.

### 7cc. Milestone 24: too-deep game files copied into the cache; syscall probe (D-061)

Owner: no game folders moved to the card's root. Replaces 7cb's "Move it
and play" (removed; games already in ux0: stay listed).

- B, `app/deep_prep.c`: before a game whose deepest entry is past
  GAME_PATH_DEPTH_MAX starts, the picker lists what lies beyond the limit
  (names and sizes as readdir gives them: the signature). If
  `<cache>/deep.txt` does not match it, a "Preparing the game" card shows
  while, inside the game's own folder, each non-empty directory exactly at
  the limit is renamed to `<base>/.rvlift-N` (shallow: its files open),
  its files are copied to `<cache>/deep/<FNV-1a 64 of the path>.dat`, and
  it is renamed back (again for subtrees still too deep inside a lifted
  one). Listings are read completely before anything is renamed; a journal
  (`deep-journal.txt`, rewritten before every rename) is replayed at the
  picker's start (`deep_recover_all`) if a lift was interrupted. On
  failure: "Play anyway" / "Back".
- Ren'Py side (`vita_launcher.install_deep_files`, at the import_all
  hook, before index_files): compiled into renpy.loader's namespace, a
  `scandirfiles_callbacks` entry adds `(None, path)` for every copy (as
  Ren'Py does for Android APK files; script.py then loads `.rpyc` through
  `renpy.loader.load`), and a `file_open_callbacks` entry, first, opens it.
- A, probe: for one file beyond the limit, the log reports
  `sceIoGetstat`, the "ux0:/" spelling, and the SceIofilemgr syscalls
  `_sceIoGetstat` / `_sceIoOpen` (not in the SDK headers; called with a
  trailing 0/NULL argument, read-only, the fd closed). If one succeeds on
  the console, deep files could be opened directly.
- Known limit: movies among the copied files are not converted (WaniGame:
  the two tl/ru logo movies, Russian only).
- Host: `test_deep_prep` (a small limit on the PC: nested lift, game
  folder byte-identical afterwards, copies equal to the originals, index
  names, signature invalidated by a change, recovery from a simulated
  interruption), `test_vita_launcher.TestDeepFiles`. Suite 319 OK.
- Vita3K (emulator only: no depth limit, so the copies are made but Ren'Py
  could also read the originals): WaniGame back in games/: 75 entries past
  the limit (the console's count of unreadable ones), probe logged (all 0
  in the emulator), 229 files copied in 1.5 s (2.2 MB), game folder
  identical afterwards except Ren'Py's own log.txt, "229 game files ...
  come from the cache", the game starts.

Pending device run: `RenPyVita-phase24-deep-files.vpk` with WaniGame in
ux0:data/RenPy-Vita/games (move it back from ux0: if the 23d dialog moved
it); the probe line decides whether B is needed at all.

### 7cd. Milestone 25: a 1080p game within the Vita's memory (D-062)

Device run of `RenPyVita-phase24-deep-files.vpk` (7cc), I Wani Hug That
Gator, logs in `docs/logs/2026-11-23/phase24-wanigame-play-*` (boot stacks
gzipped). The owner: the game booted; many out-of-memory errors, then only
dialogue and no images; a fullscreen movie in a small window at the bottom
centre; many hangs; a crash.

- D-061 on the device: B works (229 files copied in 23.5 s, the game
  starts); A no: `sceIoGetstat` and the "ux0:/" spelling 0x80010016,
  `_sceIoGetstat` and `_sceIoOpen` 0x80022005 on a file beyond the limit.
- Memory: heap 22.7 MiB at start, +37 MiB in two "large blocks" (24 MiB
  each) during init, ~140 MiB of 170 later, user RAM free 2 MiB; VitaGL's
  pools down to 2 MiB (vram). Large blocks and ~36 MiB of the heap were two
  FontGroups covering 0x0000-0x10ffff, one dict entry per code point
  (`gui.rpy` init took 6.4 s); the rest was the 80 MB image cache plus other
  textures against ~95 MiB of VitaGL pools.
- Crash (core dump): data abort on the main thread in VitaGL's
  `gpu_alloc_mipmaps` (memcpy into NULL, R0=0, R2 ~2 MB) after
  `gpu_alloc_mapped_aligned_unsafe_for_gpu failed with a requested size of
  5592544 bytes` (a 1024x1024 texture's mip chain).
- Hangs: 3-9 s frames, the main thread in `predict_one` -> `load_image`
  (images of the current screen loaded synchronously, upstream's design),
  made worse by the full cache reloading them.
- Movies: the converted 604x544 / 960x540 copies were laid out at that size
  in a 1920x1080 game. `video: hardware H.264 decoder module not loaded
  (0x805a1000); software decoding`: on firmware 3.73 the sysmodule ID is
  rejected.
- Start-up: "Loading script took 158163 ms"; 23 of the ~33 boot-stack
  snapshots taken while scripts loaded were in the presplash's progress
  bar drawing (`presplash.py` draw / `pump_window`).

Changes (D-062): FontGroup ranges kept as ranges (`FONTGROUP_RANGES`);
image cache sized from VitaGL's free memory at game start
(`app/memory_budget.c`); VitaGL patch 0002 (no copy into a failed
allocation); `find_oversampled` scales converted movies to their
original's width; the AVCDEC sysmodule load only logged, `h264_vita`'s
setup needs exact 0; presplash redrawn twice a second.

- Host: `TestFontGroupRanges` (upstream's FontGroup class from the pinned
  tree against ours on 300 random add/remap sequences: same segments and
  char_map), `TestMovieScale`, `TestPresplashThrottle`, `test_memory_budget`;
  every patched module's functions pickle as `renpy.backup` needs (the
  first Vita3K run failed there: the saved upstream functions kept their
  names; fixed by renaming their `__qualname__`, and the test fails without
  it). Suite 326 OK.
- Vita3K (emulator only; its CPU and memory are not the Vita's):
  WaniGame reaches the language screen at 60 fps with Latin, Cyrillic,
  Thai and Japanese drawn from the right fonts; "FontGroup keeps ranges";
  `gui.rpy` init no longer in Ren'Py's slow-init list (6.4 s on the
  device); large blocks 10.9 MiB at the title (48 MiB on the device).
  Image cache stays 80 MB there (the emulator reports 2 GiB pools). A
  throwaway game showing the converted 1920x1080 fixture movie without
  `size=` fills the screen; `h264_vita` decodes it after the sysmodule load
  "fails" (Vita3K, YUV mode).

Pending device run: `RenPyVita-phase25-memory.vpk`. To check in the log:
`game: image cache N MB`, `video: SCE_SYSMODULE_AVCDEC load ...` then `H.264
... on the hardware decoder`, "Loading script took", the `mem:` lines, and
whether images still go missing. Not addressed: synchronous image loads
of 1080p assets (owner decision on loading them at half size, D-062).

### 7ce. Milestone 26: half-size textures for games at twice the screen's resolution (D-063)

- Native patch 0004 (on 0003) and `runtime/renpy/native/
  renpyvita_texture_half.h`; `vita_launcher.IMAGE_HALF` in
  renpy.display.im. Ren'Py native modules rebuilt (72 compiled, 4 patches
  applied), host twin rebuilt (60 modules).
- Host: `test_texture_half` (the kernel: a white/transparent edge gives
  premultiplied 50% white, not grey; single pixels equal patch 0003; random
  images with odd sizes and padded rows within 0.5 of the exact average,
  colour never above alpha); `TestImageHalf` (upstream's Cache/CacheEntry
  classes from the pinned tree with the patch: a 1920x1080 image is a
  960x540 texture drawn at 1920x1080 and counted as such; a sprite with
  cropped margins and an odd size keeps its position and size; "@2" images;
  surfaces stay full size; shader inputs, 1280x720-class games and the
  switch leave upstream's path; summary log lines; everything pickles for
  renpy.backup; upstream's three functions unchanged by hash). Suite 335 OK.
- Vita3K (emulator only): WaniGame's language screen with half-size
  textures (`images/spr_caveintro.png 1920x1080 ... texture 960x540`, the
  flags 684x360 -> 342x180, a fountain sprite's cropped bounds -> 748x496)
  compared with a run using `images-full-size.txt`: the game area differs
  by at most 24/255 per pixel (mean 2), same positions and sizes, no edge
  halos visible in close-ups. Emulator timings (not the Vita's): decode
  4-75 ms, premultiply 6.7 ms and upload 2.7 ms per half-size texture
  against 16.5 and 6.8 ms for a full-size one.
- Found and fixed on the way: with images-full-size.txt present, the 10 s summary's clock
  was never started ("last 1795464652 s").

Pending device run: `RenPyVita-phase26-half-images.vpk` (includes D-062).
In the log: `images: loaded at half size`, the per-image lines and the
`images: last N s` summaries (decode vs premultiply vs upload), the `mem:`
lines' VitaGL free memory, and whether pauses and missing images remain.

### 7cf. Device run 26 (WaniGame, half-size images); per-game image size (D-064)

Physical Vita (firmware 3.73), `RenPyVita-phase26-half-images.vpk`
(commit `2980c23`, includes D-062), WaniGame; owner's report and logs
`docs/logs/2026-11-23/phase26-*`.

- Owner: the game performed well, with no out-of-memory error and none of the earlier crashes; movies still drop frames; LiveArea still the system default.
- Log, 12.5 min session (game from 55 s): `game: image cache 63 MB`; 229
  deep files served from the cache (D-061 B; the A probe again 0x80010016 /
  0x80022005); `Loading script took 19663 ms` (phase 24: 158 s, of which
  ~70% was presplash redraws; D-062 throttle). `images: loaded at half
  size (screen pixels per game pixel 0.500)`, e.g. `spr_caveintro.png
  1920x1080 ... texture 960x540`. Heap at most 107 of 170 MiB; VitaGL free
  memory went as low as vram 4.2 / ram 6.6 MiB (285 s) and recovered; no
  allocation failure logged.
- Where time goes now: per 10 s window, file read and PNG decode average
  50-750 ms per image (max 2.9 s), premultiply 3-128 ms, upload 0.4-31 ms.
  The long pauses are synchronous image loading on the main thread: 17.6 s
  without a frame at 188-205 s while ~20 full-size PNGs were decoded (main
  thread 1030 ms of CPU per second); also 8.0, 11.0 and 12.8 s. Decoding
  at full size is now the largest cost (shrinking files ahead of time, or
  decoding at reduced size, would address it).
- Movies: all four logged movies started on the hardware decoder
  (`video: H.264 960x540 on the hardware decoder`, RGBA output). The
  logo's mask movie, opened while the logo played, got
  `sceAvcdecQueryDecoderMemSize: 0x80620008` (SCE_AVCDEC_ERROR_ALREADY_USED:
  the library is initialised with `numOfStreams = 1`) and fell back to
  software. On the hardware path a 960x540 24 fps movie costs the decode
  thread 25-30 ms per frame inside `avcodec_send_packet` (up to 918 ms of
  CPU per second; the picture is copied out of uncached memory, not
  measured separately) plus 11-12.5 ms of `sws_scale` RGBA conversion:
  ~37 of the 41.7 ms a frame lasts. Frames decoded late and dropped: 0-1
  per window; the frame rate the screen achieved during movies was 34-47
  fps with 0.3-0.7 s frames at movie starts. No fix in this release.
- D-064: Options > Images per game (`app/picker.c` images_from_options,
  `app/picker_view.c` option_label; `GameEntry.full_size_images`);
  `vita_launcher.image_half_choice`. LiveArea `content-rev` 2;
  runbook row on reinstalling for LiveArea changes.
- Host: `test_picker` (Options > Images returns action 7 for the selected
  game; its label follows the game's choice; the warning renders and
  returns its choices, Circle = keep; the five-item Options card fits above
  the hints, checked in previews for a game with a warning line);
  `TestImageHalf.test_choice_per_game_and_for_every_game`;
  `test_vita_icon` checks content-rev 2. Suite 337 OK (1 skipped). Vita
  build clean (only the toolchain's crtn.o stack note).

Pending device run: `RenPyVita-phase27-image-option.vpk`. Delete the app's
bubble before installing (LiveArea); then Options > Images on WaniGame,
and the log's `boot: images ...` line.

### 7cg. Milestone 28: movie frames reach the screen; decode path measured (D-065)

- Native patch 0005 and `renpyvita_premultiply` (runtime/renpy/native/
  renpyvita_texture_half.h); native modules rebuilt (72 compiled, 5
  patches), host twin rebuilt (60 modules).
- `h264_vita` (platform/vita/ffmpeg/vitaavcdec.c): `numOfStreams = 2`;
  hardware-call and copy timing; copy-method trials with a byte check;
  FFmpeg rebuilt (no warnings in vitaavcdec.c; the NEON loads are in the
  object).
- `vita_launcher.MOVIE_STATS` (`movies: last N s: ...` lines).
- Host: `test_texture_half.test_full_size_matches_patch_0003` (every pixel
  equal to 0003's formula on opaque, transparent, mixed and run-length
  images, odd widths, padded rows; fails when the transparent fast path is
  broken on purpose); `TestMovieStats` (counts, longest wait, dropped
  unseen, upload averages, a fresh window after a pause, without the Vita
  counters, pickling for renpy.backup). Suite 339 OK (1 skipped).
- Vita3K (emulator only; YUV output, its timings are not the Vita's):
  `video_game`, all clips on the hardware decoder; each decoder ran its
  trials (`copying a 960x540 picture out: memcpy 0.0 ms, sceClibMemcpy
  0.1 ms, NEON 1.1 ms; using memcpy`) with no copy reported wrong, so the
  NEON and sceClibMemcpy paths copy correctly; 170-175 of 180 frames
  displayed per clip; `movies:` lines e.g. "262 decoded, 255 converted;
  Ren'Py took 256 new frames; 0 dropped unseen; 257 textures uploaded in
  all (premultiply 1.9 ms, upload 0.7 ms each)"; picture correct
  (window capture). Two decoders at once (movie + mask) not exercised in
  Vita3K.

Pending device run: `RenPyVita-phase28-movies.vpk` (replaces phase 27:
also carries D-064 and the LiveArea change of 7cf; delete the app's bubble
before installing) with WaniGame (the logo with its mask, and the intro
movies). In the log: `SceAvcdec:
copying ... using ...`, `SceAvcdec: N pictures ... hardware decode ...,
copy out ...`, the `movies: last` lines (frames taken vs converted), and
whether the logo's mask now says `on the hardware decoder`.

**Device result:** §7ch. The library refused two streams, so every movie
decoded in software; the session ended in an audio-thread crash.

### 7ch. Device run 28 (WaniGame): two decoder streams refused; audio-thread crash (D-066)

Physical Vita (firmware 3.73), `RenPyVita-phase28-movies.vpk` (commit
`e3f0f75`, sha256 `05374302f758...`), WaniGame, 2026-11-23 22:20 UTC, a
13.6 min session. Logs: `docs/logs/2026-11-23/phase28-wanigame-crash-*`
(app log, Ren'Py's log, startup, boot stacks, the parsed core dump and
thread stacks; the dump itself stays on the owner's PC). Owner: H.264 playback still poor, and the game crashed.

**Movies: every one decoded in software.**
- `ffmpeg: [h264_vita] SceAvcdec: sceVideodecInitLibrary 608x544:
  0x80620802` (`SCE_VIDEODEC_ERROR_INVALID_PARAM`), the same at 960x544;
  `video: H.264 604x544: software decoding (hardware decoder: Generic error
  in an external library)` for the logo, its mask and the intros. The
  library refuses `numOfStreams = 2` (D-065); Vita3K had accepted it. None
  of D-065's hardware measurements exist (no copy trials, no decoder-call
  times).
- Logo and mask (two software decoders): `decoded 34 frames (3.4/s, 21.2
  ms each)` in 10 s. Intro (960x540, 24 fps, one thread): `decoded 93
  frames (9.3/s, 32.8 ms each)`, then 8.5/s; `movies: last 25.9 s: 179
  decoded (33.2 ms each), 179 converted (9.2 ms each); Ren'Py took 17 new
  frames (longest wait 1219 ms); 162 dropped unseen; 34 textures uploaded
  in all (premultiply 57.4 ms, upload 12.8 ms each)`. Another intro had a
  window of `0.6/s, 117.7 ms each`.
- Why Ren'Py took so few: ffmedia's `media_video_ready` drops a queued
  frame due before the time the last frame was read, and
  `decode_video_frame` drops late frames before conversion when frame
  drops are on. With a decoder slower than real time nearly every frame
  is late. Run 26 (§7cf, hardware, RGBA) decoded 17.3 frames a second
  (`26.9 ms each`, `RGBA conversion 11.3 ms each`; the decode thread used
  918 ms of CPU a second, `send 25x 614ms`), also below 24.
- The premultiply average of ~51-57 ms per movie frame was unexpected with
  patch 0005; the counter also covers the scratch `malloc` and getting the
  GIL back after the `nogil` loop, so it cannot tell CPU from waiting.

**Crash: use-after-free in Ren'Py's audio mixer (upstream bug).**
- The log ends at 819.0 s, the last lines `audio: opening
  audio/sounds/snd_metro_bump.ogg`: the same three metro sounds were
  opened three times between 818.3 and 819.0 s. No error line.
- Core dump: thread `SDLAudioP1`, data abort in `media_read_audio` at
  `ldr r0, [r0, #12]` (`ms->lock`) with `r0 = 0x3f21866c`, called from
  `callback+0xd0`. The callback's channel pointer (its `r4`, saved on the
  stack) is `0x87ca24f0`; `struct Channel` is 148 bytes (`adds r5, #148`).
  In the captured heap page the slots before and after are coherent
  channels (stream and name pointers, relative volume 1.0, audio filter
  `Py_None`, `stop_samples` -1, `last_volume` 0.631); the crashing slot
  starts with `0x3f21866c` (0.631, the previous slot's `last_volume`)
  followed by 96000 and 6.0 in fields that never hold them.
- Cause: upstream `check_channel()` grows `channels` with `realloc()`
  without `LOCK_AUDIO`, while the callback walks the array on the audio
  thread and keeps a pointer into it; Ren'Py adds a channel for each
  overlapping sound (`audio 0`, `audio 1`, ...) and for each movie. Still
  unfixed in Ren'Py master (2026-11-25). The main thread was waiting for
  the GIL in `GL2DrawingContext.draw_model`; the move itself happened
  before the dump.
- Reproduced on the PC: `tests/host/test_renpysound_channels.py` (pinned
  upstream file, ffmedia stand-ins, SDL's disk audio driver, 1000 channels
  added while playing, AddressSanitizer): `heap-use-after-free` in
  `callback` on memory freed by `check_channel`'s realloc, 5 of 5 runs.

Not shown by this run: anything about hardware decoding speed (it never
ran), and whether other code races with the mixer.

### 7ci. Milestone 29: mixer crash fixed; one decoder stream; YUV after a self-test (D-066)

- Native patch 0006 (`check_channel` grows `channels` under `LOCK_AUDIO`)
  and 0007 (premultiply loop timed apart; the full-size loop keeps the
  GIL); native modules rebuilt (72 compiled, 0 failed, patches 0001-0007
  applied); the linked `check_channel` calls `__wrap_SDL_LockAudio` before
  `__wrap_realloc`. Host twin rebuilt (60 modules); `run_boot_fixture`
  PASS (scene and dialogue shown).
- `h264_vita`: `LIB_STREAMS 1`; FFmpeg rebuilt (`vitaavcdec.c` without
  warnings). `video_hw.c`: the YUV self-test and the `video-hw-rgba.txt`
  switch; the output decision is taken once, under a mutex.
- Host: `test_renpysound_channels` (upstream: heap-use-after-free in
  `callback` from `check_channel`'s realloc; patched: 5 clean runs of
  1000 channels each, ~12 000 mixer reads alongside), `test_vita_launcher`
  (the "of which loop" figures, 4- and 5-counter lists). Suite 342 OK
  (1 skipped).
- Vita3K (emulator only; its decoder is FFmpeg, its timings are not the
  Vita's), `video_game` with the `video-hw-yuv.txt` switch set aside:
  `video: YUV self-test 312x180: the hardware's YUV 4:2:0 equals the
  software decoder's byte for byte (Y, U, V of the first picture, pts 0/0;
  4 packets; encode 332 ms, hardware 14 ms, software 15 ms) -> YUV 4:2:0
  output`; all seven clips on `h264_vita` with YUV output, 161-175 of 180
  frames displayed each, `movies:` lines e.g. `266 decoded, 260 converted;
  Ren'Py took 262 new frames; 0 dropped unseen; 263 textures uploaded in
  all (premultiply 1.8 ms of which loop 1.8 ms, upload 0.6 ms each)`.
  This shows the test and the YUV path work against Vita3K's emulation,
  not that the Vita's hardware writes that layout; the device run decides.
  Two earlier forms of the test failed in Vita3K because of the test (one
  picture; SPS/PPS only in extradata) and fell back to RGBA as designed.

**Device result:** §7cj (no crash; movies on the hardware with YUV
output). Pending run was: `RenPyVita-phase29-audio-yuv.vpk` (25,493,543 bytes,
sha256 `32069e1cc1713c44833987904a8a80af61927112b646b16fb5a48717bff37620`;
installs over phase 28, no LiveArea change) with WaniGame: the logo, the
intro movies, and the metro scene where the crash happened. In the log:
`video: YUV self-test ...` and the output chosen; `SceAvcdec: copying a
960x540 picture out: ...` and `SceAvcdec: N pictures ...: hardware decode
X ms per call, copy out Y ms per picture`; the `movies: last` lines
(decoded per second against 24, frames Ren'Py took, "of which loop");
and no crash after overlapping sounds.

### 7cj. Device run 29 (WaniGame): movies smooth, no crash; GPU-memory stalls and freezes (D-067)

Physical Vita (firmware 3.73), `RenPyVita-phase29-audio-yuv.vpk` (commit
`a24fa3e`, sha256 `32069e1c...`), WaniGame, 2026-11-25 23:16 UTC, a
30.4 min session ending in the drawing game. Logs:
`docs/logs/2026-11-25/phase29-wanigame-play-*`. Owner: H.264 playback much smoother, and no crash this time, but
several scenes with heavy slowdowns and hangs, and the
drawing game was slow to register touch input.

**D-066 confirmed on the device.**
- `video: YUV self-test 312x180: the hardware's YUV 4:2:0 equals the
  software decoder's byte for byte (... 4 packets; encode 224 ms, hardware
  270 ms, software 42 ms) -> YUV 4:2:0 output`.
- Intro (960x540, 24 fps, hardware): `copying a 960x540 picture out:
  memcpy 9.7 ms, sceClibMemcpy 11.6 ms, NEON 8.3 ms; using NEON`; `200
  pictures 960x540: hardware decode 2.3 ms per call, copy out 9.1 ms per
  picture (NEON)`; `decoded 200 frames (19.8/s, 14.2 ms each), shown 200
  (RGBA conversion 9.9 ms each), dropped late 0`. The logo's mask decodes
  in software (one stream), as expected.
- No crash in 30 min, including the metro scenes whose overlapping sounds
  crashed run 28 (patch 0006).

**GPU memory stalls (VitaGL's 1 s sleeps).** 6 allocation failures,
3 x 16187392 bytes (`slow glTexImage2D 1975x2048`, metro scene, 389-504 s)
and 3 x 8294400 bytes (1920x1080, drawing game, 1780-1835 s), each
recovered after 1-4 forced garbage-collection cycles; 38
`sceKernelDelayThread(1000 ms)` in all. In the drawing game every frame
needed one: `slow glTexImage2D 1920x1080 took 4071 ms`, `gil: thread ...
has held the GIL for 6 s ...; GL call in progress: glTexImage2D`, frames at
2.8-16 fps. The game's `Draw` displayable (game/00src/draw.rpy, read, not
run) redraws every stroke on `Render.canvas()` at 1920x1080 for each
`MOUSEMOTION`, so each stroke became a new 8 MB texture.

**Freezes.** Longest frames 17.2 s (132-149 s), 21.2 s (326-347 s), then
8.4, 8.3, 7.8 and 7.6 s; in each the main thread used 960-1000 ms of CPU a
second and every other thread was idle; `images:` lines in the same windows
show 7-13 1920x1080 images loaded (418-544 ms each to read and decode) and
half-size premultiply of 26-99 ms each ("of which loop" equal to the
total: CPU, not waiting). Where the remaining time went is unknown:
boot_stacks.txt had restarted after 1 MiB and kept only 1391-1845 s
(`snapshots before 272 dropped`). Those snapshots show the main thread
mostly in `core.py:1286 draw_screen`, `gl2shadercache.get` and
`color.__new__`, and in the drawing game in `draw.rpy:216 main` ->
`draw_screen`.

**Touch.** SDL's Vita touch driver reads the panel once per event pump
(`SDL_HINT_VITA_TOUCH_MOUSE_DEVICE`, app.c), so while a frame takes
seconds, positions in between are never seen and a short tap can be
missed entirely.

Not shown by this run: what the main thread did during the 17 s and 21 s
freezes.

### 7ck. Milestone 30: VitaGL waits for its collector; half-size canvases; faster half-size images; freeze stacks (D-067)

- VitaGL patch 0003 (`tests/device/renpy_native/vitagl_patches/
  0003-gc-wait-not-sleep.patch`): VitaGL rebuilt; in the linked app,
  `gpu_alloc_mapped_aligned_unsafe_for_gpu` calls `sceKernelWaitSema` /
  `sceKernelSignalSema` and no `sceKernelDelayThread`.
- Native patch 0008 (`Render.canvas()` at half size) and the opaque /
  transparent block shortcut in `renpyvita_premultiply_half`; native
  modules rebuilt (72 compiled, 0 failed, patches 0001-0008), host twin
  rebuilt (60 modules).
- Freeze watch (`_renpyvita.frame_age`, `vita_launcher.start_freeze_watch`)
  and the naming of large full-size shader/mesh inputs.
- Host: `test_texture_half` (every byte of the shortcut equals the general
  formula on opaque, transparent and mixed blocks, odd sizes, padded rows;
  lane carries; both new tests fail when the rounding constant is broken
  on purpose); `test_render_canvas_half` (the host twin's compiled
  `render` module through a new `run_python` entry of run_host_twin.py:
  half-size request, child render with forward 0.5 / reverse 2.0, odd
  sizes, and upstream's full-size upload when off, on a full-resolution
  screen, for 1x1 or when the loader refuses); `TestFreezeWatch` (logs the
  main thread's function, nothing before the first frame, while frames
  come, or while waiting for input); canvas switch and shader-input naming
  tests. Suite 351 OK (1 skipped).
- Vita3K (emulator only): `tests/fixtures/canvas_game` (a displayable
  drawing a grid, a circle and a diagonal on a 1920x1080 canvas every
  frame). Ren'Py's own screenshot reads back black under Vita3K, so the
  Vita3K window was captured (PrintWindow) with half size on and off:
  `compare_screens.py`: `mean difference 1.38, largest 183, 0.01% of pixels
  differ by more than 48`; grid columns and rows at the same pixels in both
  (`docs/logs/2026-11-26/vita3k-canvas-{full,half}.png`). The fixture drew
  128 (half) and 115 (full) frames in about 7 s there (emulator timing). `video_game`:
  YUV self-test passes, 159-175 of 180 frames per clip, as in §7ci.
- Not testable off the device: the effect of patch 0003 on real GPU memory,
  and the device time of the shortcut.

Pending device run: `RenPyVita-phase30-gpu-memory.vpk` (25,501,361 bytes,
sha256 `e2efebc4ca81f3938903161f66ba2ee32a0a7a578b2927aacf46d4c14566d68a`;
installs over phase 29) with WaniGame: the metro scene and the drawing game. In the log:
no `sceKernelDelayThread(1000 ms)` after `gpu_alloc ... failed`; `freeze:
no frame for N s; main thread: ...` lines for any freeze; `images: ...
kept at full size` lines; the `images:` premultiply "of which loop"
figures against run 29's 26-151 ms.

### 7cl. Ren'Py 7, R7-0 and R7-1: pins, Python 2.7.18 on the Vita, the second executable (D-068)

- **R7-0.** Sources fetched and pinned (UPSTREAM_BASELINE "Ren'Py 7
  runtime"): Ren'Py tag `8.3.7.25031702` (= 7.8.7 under Python 2),
  pygame_sdl2 and renpy-build at `renpy-8.3.7.25031702`, Python-2.7.18.tgz
  (sha256 checked), the six Python 2 packages (PyPI sha256 checked).
  Audit: UPSTREAM_AUDIT §14 (module set, renderer selection, every file a
  patch or hook touches, start-up imports).
- **R7-1, build.** Host CPython 2.7.18 and a static Vita `libpython2.7.a`
  (`tests/device/cpython2/build_cpython2.sh`; GCC 15 needs `-std=gnu99` for
  Python 2's `bool`). `python27.zip` 684 modules, 2.8 MB, bytecode only.
  `renpy7.bin` (app/renpy7_main.c, runtime/python2/pyhost2.c, 1.4 MB SELF)
  in the VPK beside `eboot.bin`.
- **Host:** `test_python2_runtime` (patches reproduce the build tree from
  the pristine tarball; the zip holds only `.pyc` named
  `app0:/python27.zip/...`; Ren'Py 7's start-up dependencies import without
  `fcntl`; the self-test passes, 14/14), `test_picker` (the new option,
  "(Recommended)" label rendered and fitting).
- **Vita3K (emulator only):** `autostart.txt` = `renpy7-selftest` (one-shot
  unattended trigger): the picker hands over (`sceAppMgrLoadExec ...
  accepted (0x00000000)`), `renpy7.bin continues the session`, argv
  `["", "--handoff"]`, request read, `python2: initialised 2.7.18 ... in
  0.07 s`, `selftest: 14 of 14 checks passed -> PASS` (threads 400 frames
  deep, `time.sleep(0.1)` 0.101 s, `Condition.wait(0.2)` 0.205 s, GIL
  hand-off, unicode names, 8 MiB compared), hand-back, `eboot.bin continues
  the session`, and the picker shows "Ren'Py 7 engine test: The Python 2
  runtime passed its self-test (3.4 s)" (window capture). Earlier runs
  found, and this build fixes: deleting the request when LoadExec returned
  0, a zip packed before the subprocess patch, missing `os.waitpid`, missing
  `_socket`.
- Vita3K-only oddity, unexplained: after the hand-off, the mirrored
  `startup.log` shows its S2 line many times.

Host suite 356 OK (1 skipped).

Pending device run A: `RenPyVita-phase31-renpy7-selftest.vpk` (29,686,777
bytes, sha256 `333a6354dadfe6569c089c7076605f3f610e99b73d9a7868f08e42a2d23aa5a3`), Options >
"Test the Ren'Py 7 engine". Expected: the dialog with PASS, and in log.txt
the hand-off lines both ways, `renpy7.bin continues the session`, 14 PASS
lines, `eboot.bin continues the session`. Not shown by it: anything about
Ren'Py 7 itself (R7-2 onwards).

### 7cm. Device run A (Ren'Py 7, R7-1): hand-off works, Python 2's GIL starved threads; fair hand-off (D-068)

**Physical Vita, `RenPyVita-phase31-renpy7-selftest.vpk`, 2026-11-28.**
Options > "Test the Ren'Py 7 engine". The picker showed "failed".

- **Works on the device:** the switch to `renpy7.bin` (no return from
  `sceAppMgrLoadExec`, as expected; `renpy7.bin continues the session`,
  argv `["", "--handoff"]`, request read), Python 2.7.18 initialised in
  0.02 s, the switch back and the picker's result dialog, all in one
  `log.txt`. 13 of 14 checks passed: stdlib imports 570 ms, Ren'Py 7
  packages 1137 ms, threads 400 frames deep, `time.sleep(0.1)` 0.100 s,
  `Condition.wait(0.2)` 0.203 s, unicode names, 8 MiB compared.
- **Failed: GIL hand-off.** A thread sleeping 5 ms at a time got the GIL
  **once** in 0.3 s while the main thread computed (Vita3K: 36). Python
  2.7's `ceval.c` releases the GIL every 100 ticks and takes it straight
  back; the Vita does not preempt the running thread for the one it wakes,
  so the waiter never gets in first. Ren'Py 7's preloading, audio and
  movie threads would starve (or starve the main thread). Python 3.2+ (our
  Ren'Py 8 side) has forced switching, so this is Python 2 only.
- **Reproduced on the PC:** one core and `SCHED_BATCH` (no wake-up
  preemption, `chrt -b 0 taskset -c 0`, no root needed): stock 2.7.18
  gave the sleeping thread 7 ticks in 0.3 s (the main thread, waiting
  instead, 8-12).
- **Fix** (`third_party/patches/cpython-2.7.18-vita-fairgil.patch`, on
  `__vita__`, or `-DPY_FAIR_GIL` on the PC): the periodic switch of a
  holder whose oldest waiter has waited 5 ms or more releases the GIL and
  naps (100 us steps, at most 50 ms) until another thread has taken it,
  as Python 3's forced switching does. Taking a free GIL leaves the waiter
  bookkeeping alone (a first version counted the holder's own retake and
  restarted the waiter's clock every switch, so it never forced). Same
  PC setup: 25-26 ticks both ways; normal scheduling: unchanged (59 ticks,
  3M adds 0.054 vs 0.055 s). The host Python 2 (`r7/host-python2`, the
  coming host twin) is built with it too.
- **Self-test:** threshold 15 ticks (stock: 1 on the device, 7 on the PC;
  fair: about 26), and a new check, "GIL hand-back" (the main thread
  waits while a background thread computes). 15 checks.
- **Clocks:** the self-test ran at the picker's 333 MHz (zlib check 4.0 s,
  mostly a Python loop building its data; Vita3K 0.7 s). `renpy7.bin` now
  sets the game clocks (CPU 444, GPU 222 MHz, as `app.c` does for games,
  D-044) and gives the picker its default clocks back before returning.
- **Host:** `test_python2_runtime` 5 tests (new: the self-test under the
  Vita-like scheduling, both GIL checks must pass; the three patches
  reproduce the build tree's `ceval.c`). **Vita3K (emulator only):**
  15 of 15, GIL hand-off 33 / hand-back 34 ticks, clocks 444/222, PASS
  dialog shown. Host suite 357 OK (1 skipped).

**Device run A repeated, physical Vita, `RenPyVita-phase32-renpy7-selftest.vpk`
(29,687,106 bytes, sha256 `30e981b0...5c4da`), 2026-11-28: PASS.** The
picker showed "passed". In one `log.txt`: hand-off to `renpy7.bin`, clocks
CPU 444 / GPU 222 MHz, Python 2 initialised in 0.01 s, **15 of 15 checks**
(GIL hand-off 30 ticks, hand-back 31, against 1 before the patch; stdlib
imports 477 ms, Ren'Py 7 packages 928 ms, zlib 3026 ms against 3957 ms at
333 MHz, lock contention 1114 ms), self-test 7.3 s, hand-back, `eboot.bin
continues the session`, `picker: back from renpy7.bin: "selftest PASS
7.3"`. R7-1's exit is met on the device. Python 2 bytecode runs at about
2.7 M bytecodes/s at 444 MHz (the zlib check's 1 M-item generator); worth
measuring against Python 3.12 before Ren'Py 7 games are judged for speed.

### 7cn. Ren'Py 7, R7-2: the native layer (D-068)

- **Build** (`tests/device/renpy7_native/build_renpy7_native.sh`): Cython
  0.29.32 (sdist, sha256 pinned) under the host Python 2; scratch copies of
  the pinned 7.x and pygame_sdl2 trees with `native_patches_7`; `setup.py
  generate` with `PYGAME_SDL2_STATIC` / `RENPY_STATIC`; sources from
  upstream's `Setup` files. **75 sources, 0 failures; 63 modules**
  (`librenpy7_native.a` 13.9 MB, generated inittab). Warnings: the same
  three upstream pygame_sdl2 ones the 8.5.3 build has. Fixed on the way:
  pygame_sdl2's `setup.py` needs setuptools (the 41.2.0 wheel Python
  2.7.18 bundles); `setup.py` imports `renpy`, which needs `vc_version.py`
  (written into the scratch tree: 7.8.7.25031702); FFmpeg 9 API in
  `ffmedia.c` (patch 0101); libhydrogen's Vita RNG (0001); pygame_sdl2's
  `src/` include path.
- **Patches** (`runtime/renpy/native_patches_7/README.md`): 0001-0008
  re-based (0002 by hand), 0101, 0102 (`time.perf_counter` in 0004/0007
  does not exist in Python 2).
- **Host twin** (`build_host_twin7.sh`): `python2-renpy7`, the host Python
  2 with all 63 modules linked in and registered from the same inittab.
  `run_host_twin7.py run_engine_import`: `renpy.import_all()` ok in 0.5 s,
  **63 of 63 native modules imported, all built-in**, "Ren'Py
  7.8.7.25031702+unofficial (Straight on Till Morning), Python 2.7.18".
  Without `site`'s importer the same imports fail (checked), so the twin
  takes the device's path. A first, dynamic twin (`.so` per module) also
  passed but would not have exercised that path; it found that Python 2's
  stdlib `site` breaks on pygame_sdl2's stand-ins and that a stand-alone
  `hbfont.so` needs `ftsupport.c`.
- **renpy7.bin** links the native layer with the same platform layer,
  libraries and wraps as `eboot.bin` (CMake lists shared; `webp_check.c`
  moved into the shared layer for its wraps): no undefined symbols, no new
  warnings, `renpy7.self` 10.8 MB (VPK 38.9 MB). `pyhost2.c` registers the
  inittab and imports `site` (0.30 s start-up instead of 0.07 s).
- **Self-test** check 16, "Ren'Py 7 native layer": every module a
  built-in, UTF-8 default encoding, the importer installed, `queue`, and
  `_renpybidi` plus five pygame_sdl2 modules imported through the importer
  under a stand-in package. Vita3K caught the check counting the app's own
  `_renpyvita` (64 of 63); fixed.
- **Host:** `test_renpy7_native` (series applies in order without fuzz and
  reproduces the compiled scratch tree; README lists every patch; inittab =
  upstream's `Setup` lists minus `live2dmodel`, every `init` function
  defined in the generated C; `site.py` keeps upstream's importer; the twin
  imports the engine), `test_python2_runtime` (+ the self-test on the
  twin, 16/16), `test_renpysound_channels` (the mixer race reproduced on
  7.8.7's mixer under AddressSanitizer, patched build clean),
  `test_render_canvas_half` (patch 0008's cases on the 7.x twin). Full
  suite 369 OK (1 skipped).
- **Vita3K (emulator only):** hand-off, `python2: ... 63 native modules;
  default encoding utf-8`, **16 of 16** (native layer: 63 built-ins,
  imports through the importer), hand-back, PASS dialog. `eboot.bin`
  after the CMake change: the Ren'Py 8 boot fixture reaches label start,
  scene and dialogue and exits normally.
- Not run on the device yet. Nothing of Ren'Py 7 has drawn a frame: that is
  R7-3. Optional device check: `RenPyVita-phase33-renpy7-native.vpk`
  (38,929,752 bytes, sha256 `5d13b977bcdd1fee79ef5fd98c7e3bb53eff7b8d157048e0a3664dcb4629f266`), the same Options test; expected 16 of 16 and
  `python2: ... 63 native modules; default encoding utf-8`.

### 7co. Ren'Py 7, R7-3: engine data and booting games (D-068)

- **Test games re-identified.** Twofold is Ren'Py **8.0.3** (Python 3.9:
  `script_version.txt` (8, 0, 3), `lib/py3-*`), not 7.5.3 as the plan
  assumed: it belongs to the Ren'Py 8 side. The Ren'Py 7 games are **Echo**
  (7.2.2, loose files) and **Summertime Saga** (7.3.5), both Python 2.7 and
  older than 7.4.5 (Ren'Py's compatibility settings for old games apply).
- **renpy7.zip** (`tests/device/renpy7_native/pack_renpy7_zip.sh`, packer
  `tools/pack_python27_zip.py --archive app0:/renpy7.zip --all`): 162
  modules, 0.9 MB, bytecode only; `renpy/` with `vc_version.py`,
  `pygame_sdl2/`, `_renpytfd.py` (overlay7: the desktop dialogs answer as
  closed, as Ren'Py 8's `renpy.tfd` stand-in).
- **Engine data** (`tools/stage_engine_data.py --prefix r7/`): `renpy.py`,
  `renpy/common` with `.rpyc`/`.rpymc` compiled by 7.8.7 on the twin
  (boot fixture + `compile_modules`, 33 modules), `fixture/boot_game7`;
  374 VPK entries under `r7/`. The Ren'Py 8 staging is unchanged.
- **Launcher under Python 2** (`vita_launcher.py`, shared): helpers for
  `os.fspath`, `surrogateescape`, unicode paths, `time.monotonic`,
  `threading.main_thread`/`get_ident`, daemon threads, `FrameSummary`,
  `io` text writes, `socket.error`; `renpy.py` compiled from bytes. The
  engine hooks (compiled copies of 8.5.3 functions) and the Select menu are
  installed on Ren'Py 8 only (`engine_hooks_supported`) until R7-4 ports
  them. The defaults (image cache size, mipmaps, compat functions) apply to
  both: on 7.x through `renpy.Backup.__init__` (7.x creates its backup at
  the end of `import_all()`; 8.x has an object made earlier).
- **Host twin, fidelity:** sys.path is now the device's (`renpy7.zip`,
  `python27.zip`, and only the compiled stdlib modules the Vita's Python 2
  has, from `cross2/Modules/config.c`). With the host's `_ctypes`, Ren'Py
  7's guarded `from ctypes import cdll` (nvdrs) reached libffi, which
  aborts Python 2.7's ctypes; on the Vita that import fails and Ren'Py
  carries on.
- **Twin results** (Mesa, WSLg): Ren'Py 7 boot fixture PASS (gles2,
  dissolve, dialogue); `renpy7_check.run_boot_fixture()` and `run_game()`
  under the device's path model (`app0:`/`ux0:data` folders, the
  launcher's path rules, a folder named "Boot Fixture é") PASS. **Echo**
  (7.2.2) played unattended (`TWIN_AUTOPLAY`: the main menu's own start
  button, 40 dismisses): main menu after 5 s, the game's say screen,
  backgrounds and fonts drawn, quits normally; image cache 80 MB as set.
  The autoplayer found that Echo's New Game runs `Start("saturday")`, not
  label start.
- **renpy7.bin** requests `selftest`, `fixture`, `game <folder>`;
  initialises VitaGL itself (the bridge needs it), sizes the image cache
  from VitaGL's free memory (`memory_budget.c`, now shared), SDL hints as
  `app.c`, VitaGL before the game clocks (`eboot.bin`'s order).
  `pyhost2.c`: `renpy7.zip` on sys.path, `_renpyvita` log, heartbeat,
  frame_age, video_stats, ime_open/ime_poll; the hang watchdog with memory
  lines; `pyhost2_run_check()`. `-fno-strict-aliasing` for Python 2's
  headers. `__sce_headroom=0x4000`: `vita-elf-create` failed with "segment 1
  overlaps" (1856 bytes left before the data segment, 4800 needed).
- **Picker:** Cross on a Ren'Py 7 game asks "Try it?" (in testing; no
  Select menu, half-size images or converted movies yet) and hands the game
  to `renpy7.bin`; back in the list with the game selected, or an error
  dialog. "Test the Ren'Py 7 engine" runs the self-test and then the Ren'Py
  7 test game (copied to `ux0:data/RenPy-Vita/r7fixture`, outside the games
  list). The list says "Ren'Py 7 support is in testing, X to try it".
- **Vita3K (emulator only):** self-test 16/16 with the real pygame_sdl2
  package; the Ren'Py 8 fixture still runs. **Open:** `renpy7.bin` crashes
  Vita3K 0.2.1-4278 inside `vglInitWithCustomSizes` (Windows: `abort()` in
  ucrtbase, 0xc0000409), started by hand-off or directly (`-S
  renpy7.bin`), with or without VitaGL in the earlier process, while
  `eboot.bin` runs the same code. Ruled out: the relaunch, leftover GPU
  state, memory (identical pool sizes), clock order, the shader-compiler
  hooks (same symbols), VitaGL's title-ID buffer overrun (stack pad).
  Unattended Ren'Py 7 autostarts now hand over before VitaGL starts
  (`picker_autostart_renpy7`). The device decides (run B).
- **Device run B pending:** `RenPyVita-phase34-renpy7-games.vpk` (42,631,762 bytes,
  sha256 `79350268c8c8d0664deb1e498711467bf19c980641df4c8dc044311faa79fe18`): Options > "Test the Ren'Py 7 engine" (self-test, then the
  Ren'Py 7 test game), then Echo (Cross, "Try it").
- **Host:** 379 OK (1 skipped): `test_vita_launcher_py2` (new, 6),
  `test_renpy7_native` (+4: renpy7.zip, staged data, both device entry
  points), picker and library tests for the new action and wording.

### 7cp. Device run B (Ren'Py 7, R7-3): sys.argv missing; main stack (D-068)

**Physical Vita, `RenPyVita-phase34-renpy7-games.vpk`, 2026-11-28.** Echo
and Summertime Saga, each by Cross and "Try it": a brief black screen,
back to the picker with the error dialog.

- **Works on the device:** the switch to `renpy7.bin` with a game request;
  **VitaGL starts in `renpy7.bin`** (pool probe 96 + 68 MiB, `vglInit`
  normal, proof frame), so the Vita3K crash of §7co is the emulator's; image
  cache 67 MB from VitaGL's free memory; clocks 444/222 MHz; Python 2 up in
  0.36 s with 63 native modules and UTF-8; the result back to the picker
  ("game FAIL 0.4 <folder>"), the game selected, the error dialog.
- **Failed:** `vita_launcher.boot_game` line 2069, `saved_argv = sys.argv`:
  `AttributeError: 'module' object has no attribute 'argv'`, before Ren'Py
  started. Python 2 creates `sys.argv` only in `Py_Main` or
  `PySys_SetArgv`; an embedded Python 3 always has `['']`. The host twin
  starts through `Py_Main` and the self-test never looked, so neither
  showed it.
- **Fixes:** `pyhost2.c` sets `sys.argv = ['']` (`PySys_SetArgvEx`, no path
  update) and `sys.executable = 'app0:/renpy7.bin'` (Python 2 derived
  `app0:/app0:/renpy7.bin`); the launcher tolerates a missing argv; the twin
  runner and the host tests set `sys.argv = ['']` after reading their own
  arguments, as the device has it; self-test check "interpreter" asserts it
  and logs argv, executable and cwd (Vita3K: `cwd 'app0:'`, so the
  launcher's device-path rules apply).
- **Main stack (found while checking what else differs from the twin):**
  Python 2 recurses on the C stack for every Python call, up to the
  recursion limit of 1000, where 3.12 does not; `renpy7.bin` ran on the
  loader's default main stack. Now `sceUserMainThreadStackSize` = 4 MiB.
  `--gc-sections` dropped the symbol (the compiler folds the value where
  it is logged), so it is kept with `-Wl,--undefined`; the `.velf` process
  parameters point at it (0x81df5d34 = 0x00400000). New self-test check
  "main thread recursion": 950 nested calls (17 checks).
- **Host:** 379 OK (1 skipped). **Vita3K:** self-test 17/17, "main stack
  4096 KiB" logged.

Pending: device run B again with `RenPyVita-phase35-renpy7-games.vpk`
(42,632,068 bytes, sha256 `3c5394f063fac6d4b867f4b5c0559e3145ba2a09713527f0c54ac6c6b205fe12`).

### 7cq. Device run B again (phase35): Echo's first start; Summertime Saga too large (D-068)

**Physical Vita, `RenPyVita-phase35-renpy7-games.vpk`, 2026-11-28.** Echo:
the VitaGL logo, then a black screen for minutes (stopped by the owner).
Summertime Saga: its presplash for about four minutes, then back to the
picker with an error.

- **Now working on the device:** `sys.argv`, the launcher under Python 2,
  upstream `renpy.py main()`, Ren'Py's own log (`vita-3.73-armv7l-32bit`,
  "Ren'Py 7.8.7.25031702"), the stack watchdog, the hang watchdog's memory
  lines, a game's presplash (Summertime Saga's), Ren'Py's traceback.txt.
- **Echo (7.2.2):** "Early init took 28.63s", then minutes of script
  loading with the heap rising from 20 to 120 MiB until stopped. Cause, found
  on the twin: 39 of Echo's 48 `.rpy` do not match the digest in their
  `.rpyc` (edited after compiling), so Ren'Py recompiles them, on any
  platform; and 7.8.7 does not read the bytecode cache earlier 7.x versions
  wrote (`cache/bytecode.rpyb`; 7.8.7 reads `bytecode-27.rpyb`, key `MAGIC
  + '_v2.1'`), so the first start also compiles every Python block. On the
  twin: cold "Loading script" 8.7 s, warm 0.8 s; peak memory 17 percent
  higher cold. The Vita runs Python 2 about 32 times slower than the PC (the
  self-test's zlib check: 3026 ms against 94 ms), so about 5 minutes once,
  which matches when the run was stopped: most likely not a hang. Early
  init: 7.x's `walkdir` stats every entry (`os.path.isdir`), ~15 ms each on
  the memory card, 1515 files.
- **Summertime Saga (7.3.5):** "Could not load from archive
  scripts/locations/diane_s_home/garden/dialogues.rpyc" with the heap at
  170.6 of 173 MiB (script 993 of 1625): a MemoryError inside the
  unpickling, which Ren'Py reports that way. Measured on the twin after a
  warm start: 5.4 M Python objects, about **541 MB at the Vita's 32-bit
  sizes** (dicts 296 MB: Ren'Py 7's AST nodes each carry a `__dict__`;
  Echo: 91 MB). The game does not fit in the Vita's memory with Ren'Py 7
  (about 330 MiB of user RAM for everything): a limitation, not a bug. On
  the twin it also needed two fixes, kept for other 7.3-era games:
  `renpy.loadsave.dumps` (removed after 7.3, called by its core.rpy: now in
  `ENGINE_COMPAT`) and an empty `im.Composite` (7.8.7 bug, upstream fix
  backported: `runtime/renpy/python_patches_7/0001`).
- **Changes:** `renpy7.bin` shows the launcher's starting screen for the
  game (icon, title, "Starting…", and that the first start of a Ren'Py 7
  game compiles its scripts for several minutes, once) until Ren'Py's
  first frame; the picker's renderer back-end moved to
  `app/picker_backend.c` for that. `_renpyvita.listdir_types` (sceIoDread
  gives the entry type) and `WALKDIR_7`, 7.8.7's walkdir without the stat
  per entry (host test: identical to upstream's but for those lines, same
  listing on a tree with unicode and hidden names). Log lines per script
  compiled and when no bytecode cache exists yet. Python 2 built with
  `--with-computed-gotos` (no change on the PC; the A9 should gain).
- **Host:** 381 OK (1 skipped). Twin: Echo cold start with the new hooks
  (21 of its scripts and renpy/common compiled and logged, cache written,
  game reached). **Vita3K:** self-test 17/17.

Pending: device run B again with `RenPyVita-phase36-renpy7-games.vpk`
(42,680,666 bytes, sha256 `40ce6d64442e9b073c181b43c4b52a266ea38ca507ca7afbbda1a02331435721`).

### 7cr. Device run B, phase36: Echo plays on Ren'Py 7 on the Vita; Select menu for Ren'Py 7 (D-068)

**Physical Vita, `RenPyVita-phase36-renpy7-games.vpk`, 2026-11-28.** Echo
(7.2.2) from the picker ("Try it"): the starting screen, then the game,
played for about 11 minutes with saves; the owner: smooth, no hangs. **R7-3's exit (a real Ren'Py 7 game reaches its
main menu and plays on the device) is met.**

- Echo's log: "Early init took 3.19s" (28.63 s before `WALKDIR_7`),
  "Loading script took 81.80s" (3 scripts left to compile, the rest done by
  the interrupted phase35 run; the bytecode cache then saved, "Save
  bytecode took 1.36s"), "Running init code took 6.05s", "Interface start
  took 15.92s". The bridge: 16.2 fps over 11.3 s at the end, longest frame
  2.5 s (a save's file rename).
- Memory: Python heap in use 104-159 MiB of 173 over the session, going up
  and down as Ren'Py collects garbage (129 MiB at the end); VitaGL free
  memory low at times (vram 2-17 MiB). Within 15 MiB of the heap's limit at
  its peak: watch in longer sessions (R7-6).
- Harmless: VitaGL `glTexParameteri` GL_INVALID_ENUM for 0x813D
  (GL_TEXTURE_MAX_LEVEL, not supported by VitaGL).
- **The Select menu was off for Ren'Py 7 (owner noticed).** It was gated
  with the 8.5.3 engine hooks since R7-3. It uses only public Ren'Py
  settings and screens, all present in 7.8.7 (`config.map_pad_event`,
  `display_start_callbacks`, `always_shown_screens`, `overlay_functions`,
  `underlay`, `keymap`, `screen.define_screen`, `invoke_in_new_context`,
  `Input.render`/`update_text`), so it is now installed for both engines.
  Two Python 2 faults found on the twin: the overlay's rounded corners came
  out as "Error reading the PNG file" (`bytes((r, g, b, a))` is
  `str(tuple)` in Python 2; now `bytearray`), and the keyboard's input
  filter used `re.Pattern` (3.7+). Twin (`TWIN_OVERLAY=1`): Select opens
  the menu (shown 5 ms after), drawn correctly (window capture), Circle
  closes it. Host: `test_vita_launcher_py2` covers both faults.

Pending: device run with `RenPyVita-phase37-renpy7-select.vpk` (42,680,791 bytes,
sha256 `4d283603ce13c39eeb533598f6c1c30b9fa923f8e77f210d185359705a8f4739`).

### 7cs. Ren'Py 7, R7-5: Ren'Py 7 games are playable from the picker (D-068)

- `game_library.c`: a Python 2 game of engine 7.x is **playable**, "made
  with Ren'Py 7.2.2: runs on this app's Ren'Py 7.8.7" (7.9+ flagged as
  newer); Python 2 games of unknown or 6.x version stay unsupported.
- Picker: Cross on a Ren'Py 7 game (and autostart of one) draws the
  starting screen with the Ren'Py 7 note and hands it to `renpy7.bin`
  (`game <base>` + `folder <name>`); the "Try it" dialog of R7-3 is gone.
  The movie and deep-file preparation of Ren'Py 8 games is skipped (the
  Ren'Py 7 launcher does not use its results yet). Back in the list with the
  game selected; on failure the error dialog, or "This game cannot run on
  the Vita" with the reason when there is one.
- `renpy7.bin` records play time for the game (`playtime.c`, as `eboot.bin`).
- **Script size check** (`install_script_size_check`, Ren'Py 7): after
  `Script.scan_script_files`, the game's compiled-script bytes (archive
  indexes and loose files, `renpy/common` excluded) times 10 (the low end
  measured: Echo x10.4, Summertime Saga x20.3) against the Python heap
  (`RENPY_VITA_SCRIPT_LIMIT_MB` from `renpy7.bin`): over it, Ren'Py stops
  at once with a reason the picker shows; over a third of it, a log line.
  Twin with the device's 173 MiB: Summertime Saga refused in 0.6 s ("at
  least 255 MB ... cannot run here"); Echo 77 MB, warned, runs.
- Host: 382 OK (1 skipped); picker and library tests updated (a 7.4.11
  game plays).
- `docs/feature_matrix.md`: a Ren'Py 7 section.

Pending: device run C with `RenPyVita-phase38-renpy7-games.vpk` (42,683,422 bytes,
sha256 `9ab49d97a57f0e39442ad5a75c2e5c7aa4eea51ea912bd616f134ce907c4edfe`): Echo and other Ren'Py 7 games from the list.

### 7ct. Device run C (phase38): Lake of Voices' portraits and its 3 fps (D-068)

The owner's run of Lake of Voices 1.1 (Ren'Py 7.0.0, 1920x1080) with the
phase38 VPK: the character portraits drawn **twice their size and shifted**,
and the game not smooth. Logs: `startup.log`, `boot_stacks.txt`, `log.txt`.

**Portraits.** The game's `Portrait` displayable renders its layers with
`Render.render_to_texture(True)` and blits the texture with
`reverse = renpy.display.draw.draw_to_virt`, as Ren'Py documents
(`render.pyx`: "returns a texture that's at the drawable resolution").
The legacy GL renderer did; gl2's texture is laid out at the virtual size,
so the extra `draw_to_virt` scales it a second time wherever the drawable
size differs from the virtual size (960x544 against 1920x1080 on the Vita;
1:1 on a PC, where the game looks right). Reproduced on the host twin with
the screen resized to 960x544 (`TWIN_PHYSICAL`, `run_host_twin7.py`); not
caused by CPU premultiply (same with it off). Upstream would pick the
legacy renderer for this game (`config.gl2` off before 7.4.5); the Vita has
only gl2. Native patch **0103**: for `config.gl2`-off games under gl2,
`Render.render_to_texture` wraps the texture in a render at the drawable
size again (`reverse = virt_to_draw`). Only game code calls this method
under gl2 (gl2's own code calls `draw.render_to_texture`). Twin at 960x544:
portraits at their PC size and place.

**3 fps.** `glbridge` lines from 190 s to 370 s: 31 frames per 10 s,
longest ~540 ms, no uploads; the stack snapshots are in `portrait.rpy`
`render` (the render to texture above, every frame). gl2's `from_render`
draws into the shared renderbuffer framebuffer and copies out with
`glCopyTexImage2D`, which VitaGL serves with a GPU wait and a readback
(7br). Native patch **0104** (`RENPY_VITA_RTT_DIRECT=1`, set by the
launcher): the new texture is attached to a framebuffer of its own and
drawn into directly (VitaGL's FBOs are flipped like GL's, pinned source
`misc.c` viewport), without mipmaps (VitaGL's `glGenerateMipmap`
reallocates and downscales on the CPU or with an unsynchronised transfer,
ahead of the queued draws). Twin: identical pictures with it on and off
(apart from the animated fog). **Not yet run on the Vita.**

**Other stalls in the log, unchanged:** 84-112 s, the first start's
compile of screens and expressions (`slast.prepare`, `py2analysis`, up to
9 s without a frame); later 1-3 s frames while 1080p images load
(`pgrender.load_image`). The latter is R7-4's half-size images.

Ren'Py 8's `from_render` has the same copy; 0104 is not ported to it yet.

Host: 382 tests, OK (1 skipped). `RenPyVita-phase39-renpy7-rtt.vpk`
(42,689,893 bytes, sha256
`f407195303a494ffcea47263e03a73d80ca3eeac0463b4a7b1f8a14b39e96504`).

### 7cu. Device run D (phase39): the Vita powered off in Lake of Voices; boot logo order (D-068)

The owner's run of Lake of Voices with `RenPyVita-phase39-renpy7-rtt.vpk`
ended with the system message "An error has occurred. The PS Vita system
will be turned off". `log.txt` (renpy7.bin) up to 176.6 s: 8 to 14 fps
(was 3), VitaGL's free memory at a few MiB (video and RAM pools; the
phase38 run sat as low), then two failed 8,294,400-byte allocations,
the "unsafe" retry failing as well, and nothing after. 8,294,400 is a
1920x1080 RGBA texture without mipmaps: a render to texture on patch
0104's direct path. The pinned VitaGL sets no GL error when a texture's
memory cannot be allocated (`gpu_alloc_texture` leaves it without data),
so 0104 attached a texture with no memory behind it and the GPU drew into
it. On the old path the same failure only left a texture empty.

0104 now (`runtime/renpy/native/renpyvita_gl_storage.h`):
- checks that the texture got memory (`vglGetTexDataPointer` not NULL)
  before attaching it; otherwise the copy path;
- takes the direct path only with the texture, its depth buffer and 8 MiB
  free in VitaGL's pools (`vglMemFree`): VitaGL also allocates a depth
  buffer and a render target when the scene starts and cannot report
  those failing either;
- keeps one framebuffer per texture size (last four), so portraits of
  different sizes no longer rebuild a depth buffer and render target per
  frame (the pinned `_glFramebufferTexture2D` drops both on a size change);
- uses the copy path inside another direct render to texture, and binds
  back the framebuffer that was bound before.
The copy path is logged ("render to texture ... by copy"). Twin
(960x544): Lake of Voices plays its 30 steps, pictures as before. Whether
the crash is gone needs the device: the low-memory branches cannot happen
on the PC.

**Boot logo.** VitaGL's spinning logo runs from `vglInit` until the first
frame, in each executable: on opening the app, again when `renpy7.bin`
starts a game, and when the menu comes back. The owner saw their picture
(sce_sys/pic0.png, which the system shows while the app starts), the logo,
the picture again (`show_splash`), the menu; they asked for the logo first,
then the picture until the menu is ready. Now:
- `sce_sys/pic0.png` is black; the picture is `assets/splash.png`
  (`tools/make_vita_artwork.py`), drawn by `show_splash` as before;
- `renderer_set_boot_logo(0)` before `vglInit` gives VitaGL a custom splash
  that draws nothing (`vglSetupCustomSplashscreen`): always in
  `renpy7.bin`, and in `eboot.bin` when the start is a return
  (`handoff_is_return`: renpy7.bin's result waiting, or the marker
  `relaunch.txt` that `relaunch_to_picker` writes before restarting after a
  Ren'Py 8 game).
An app installed over an older one may keep the pic0 the system stored at
the first install (as the LiveArea did, 7cb): reinstall or refresh the
LiveArea if the picture still shows first. Not yet seen on the Vita.

Host: 382 tests, OK (1 skipped). `RenPyVita-phase40-rtt-safe-logo.vpk`
(42,697,790 bytes, sha256 `05066f5ca24546bf86635ed21a692a259419b710870bdc0e2336ac3d8b1fabd8`).

### 7cv. Device run E (phase40): powered off again, opening Lake of Voices' save menu; Ren'Py 7 images (D-068)

With `RenPyVita-phase40-rtt-safe-logo.vpk` the Vita powered itself off again
when the owner opened the save menu in Lake of Voices. The boot logo
changes worked (log: "VitaGL boot logo shown" in eboot.bin, "off (blank
splash)" in renpy7.bin). `log.txt` up to 165.6 s: 8-12 fps; the direct
render to texture fell back to the copy path at times (100 by 102 s, low
memory); then, opening the menu, VitaGL out of memory: 1920x1080 textures
(8,294,400 bytes), the same with mip chains (11,184,864 and 22,369,760: a
2048x1024 or 2048x2048 power-of-two chain), then 5,190,272, and nothing
after. Both power-offs (7cu, 7cv) happened inside VitaGL's out-of-memory
path: it waits for the GPU's submitted work and runs every pending garbage
collection at once, freeing the render targets and depth buffers queued for
deletion; patch 0104's framebuffers (one per portrait size, Lake has more
than four) put those in the queue while the scene being built may still use
them. The phase38 run, copy path only, ran out of memory as often and kept
going. Not proven (a power-off leaves no core dump), but the direct path is
the difference.

**Root cause of the memory exhaustion: Ren'Py 7 games had neither of the
Ren'Py 8 memory settings.**
- Mipmaps: Ren'Py 8 games run with `config.mipmap = False` (D-041); 7.8.7
  has no such setting, so every Ren'Py 7 texture got a mip chain, which
  VitaGL builds at power-of-two sizes (2048x2048 for 1920x1080: 22 MB).
  Now `config.max_mipmap_level = 0` for Ren'Py 7 (`RENPY_VITA_MIPMAP=1`
  keeps them).
- Half-size images (D-063) were among the R7-4 hooks not yet ported. Now
  `IMAGE_HALF_7`: 7.8.7's `Cache.get` with the same marked changes as the
  8.5.3 copy; the helpers (texture sizes, the half-size render, the log)
  are shared. `install_image_half` picks the version (7.8.7's im has no
  `Cache._make_render`). Same per-game and global switches (D-064).
Twin (960x544, `TWIN_SAVE_MENU=1`, new: opens the game menu at step 6 and
totals the image textures): Lake of Voices' save screen drawn correctly;
image textures alive at it **55.5 MiB, 133.1 MiB with VitaGL's chains**
with the old settings (the pool is 96 MiB), **21.8 MiB** now (43 textures,
more cached). Scenes and main menu as before.

**Direct render to texture off by default** (`RENPY_VITA_RTT_DIRECT=0`;
`=1` still turns it on): Lake of Voices' portraits are back to the copy
path, 3 fps where they redraw (7ct), until it can be tried with memory to
spare.

Host: 385 tests, OK (1 skipped); new: the 7.8.7 copy equals upstream apart
from the marked changes, the installer picks the engine's version, and the
hook compiles under Python 2. `RenPyVita-phase41-renpy7-half-nomip.vpk`
(42,698,689 bytes, sha256
`4c95bda30c80e3e7965836e85912a9420ea48b7112bee83cbd9868b1bef93c54`).

### 7cw. Device run F (phase41): no power-off, slow; Ren'Py 7 script paging (D-068)

**Run F** (`RenPyVita-phase41-renpy7-half-nomip.vpk`, Lake of Voices): no
crash; not one failed VitaGL allocation (dozens in each of 7cu/7cv); VitaGL
free video memory 7-52 MiB; images at half size. 5-18 fps in portrait scenes
(the copy path's readbacks, 7ct), 20-37 fps elsewhere; 14 freezes of 1-10 s
(image decode and the copy path). The direct render to texture (0104) stays
off until it can be tried with memory to spare.

**Script paging** (owner's request: only for games that do not fit, with a
warning). `vita_launcher.py`, SCRIPT PAGING, Ren'Py 7 only:
- Turned on by the script size check (R7-5) instead of refusing: estimate
  (compiled bytes x 10) over the Python heap (`RENPY_VITA_SCRIPT_LIMIT_MB`),
  or `RENPY_VITA_PAGING=1`. Budget: a quarter of the heap
  (`RENPY_VITA_PAGING_MB`). The owner's warning ("This game requires more
  RAM than the Vita has. RenPy-Vita will try to go around this limitation,
  but the game might be slower as a result.") is drawn on renpy7.bin's
  starting screen under the note: `_renpyvita.starting_note` (pyhost2.c) ->
  renpy7_main.c redraws it (`renderer_resume`, the app renderer is idle but
  VitaGL is up while Ren'Py loads the scripts); `picker_view_set_starting_warning`.
- Every file loads once at start as upstream (init, screens, styles run as
  usual); files over the budget, and every `tl/<language>/` file, drop their
  statements right after. namemap and the translator keep markers (labels,
  dialogue identifiers); other statement names are tuples whose first item is
  the .rpy name, found through it. A lookup reads the .rpyc again (archive or
  folder), rebuilds bytecode and maps; least recently used files go over the
  budget, never the running one; no reads while Ren'Py predicts (its loader
  refuses: prediction stops at what is loaded). Translations are chained to
  the dialogue they follow when looked up. Statements kept for init
  (creator-defined statements, translate blocks) are copies with next None.
  Script.all_stmts off; expressions compile on first use.
- Host tests: `tests/host/test_script_paging.py` (7, stand-ins for the
  engine's parts). Host suite 392 OK (1 skipped).

**Host twin, Butterfly Soup** (Ren'Py 7.3.5; 19.9 MB of .rpyc, of which
1.68 MB is the game and the rest 21 languages of translation): Python heap
estimate for the Vita (32-bit) while playing **182 MB without paging** (over
the 173 MB heap) and **78-82 MB with it** (10 files kept, 185 paged out, no
reads in English). Budget 1 MB (forces reads): `script.rpyc` and
`1_diya.rpyc` read again in 63-78 ms each on the PC, 40 steps played; Polish:
`tl/polish/1_diya.rpyc` read at the first translated line. Save, load and a
forced rollback behave identically with and without paging (the forced
rollback from a periodic callback fails in both: a twin artefact). Twin
artefacts, not paging: resizing the twin window to 960x544 mid-run
(`TWIN_PHYSICAL`) segfaults in `take_screenshot` when a menu opens, with or
without paging; Butterfly Soup's language menu needed the autoplay to end the
interaction with the chosen value (fixed in `run_host_twin7.py`).

**Host twin, Summertime Saga**: paging alone does not make it fit. With
paging, about **448-467 MB** after init (541 without): statements were only
~75 MB. The rest is init data (`TWIN_DICT_OWNERS=1`, 32-bit MB): Transform
instances 83 (47,272 of them), ImageReference 35 (63,537), layered image
attributes 34 (62,204), im.Image 15 (27,333), screen language 10, parsed
Python (`_ast`) ~18, plus the bytecode cache (46,223 entries) and the
expression compile cache (30,983). These are the game's image definitions,
created by its init code. With phase42 the game is no longer refused; it is
expected to run out of memory during init on the Vita.

Twin additions: `TWIN_FIRST_CHOICE` (a menu before the main menu),
`TWIN_SAVE_LOAD`, `TWIN_CALL_TRACE`, `TWIN_DICT_OWNERS`, paging counters at
the end.

`RenPyVita-phase42-renpy7-paging.vpk` (42,704,726 bytes, sha256
`d54ec12b12454e970706d36673e36eee3999b761d1c1e4b9b5ed28be9fbd291c`). Not run
on the Vita.

### 7cx. Device run G (phase42): Butterfly Soup plays on the Vita; slow start; Summertime Saga's memory (D-068)

**Run G**: Butterfly Soup (paging on, English) ran very well, hardly different from a lighter game (owner). The start is slow: `Loading script
took 110.17 s` of 157 s to the first frame. Stack snapshots during it: about
a third in unpickling (`pickle.loads` -> `ast.__new__`), the rest in
`finish_load` (namemap checks through the pager's `__contains__`, the
translator) - every one of the 195 files is read and registered at every
start, all 21 languages included, before the pager drops them. This log is
of a start without the 7.8.7 bytecode cache (`bytecode-27.rpyb`) and it
recompiled `tl/None/common.rpym`; whether both persist to the next start is
not yet known (the owner's first start was not kept). To do: do not read at
start what will be dropped (other languages' files; files with no init
code), from an index written at the first start.

**Summertime Saga on the twin** (memory after init, estimated for the Vita's
32-bit Python; heap 173 MB):

| | MB |
|---|---|
| no paging (7cw) | 541 |
| paging (7cw) | 448-467 |
| + lazy layered images (attributes build their displayable when first shown; `auto` attributes keep the image name) | 289 |
| + analysis caches emptied after they are saved, and kept empty | 253 |
| + attribute defaults on the class, smaller instance dicts | 247 |

Where the objects came from (`TWIN_ALLOC_SITES`): 46,766 of 47,889
Transforms and 60,458 of 62,395 ImageReferences from layered image
definitions (00layeredimage.rpy, `auto` groups and attributes with
properties); 24,417 im.Image from Ren'Py's automatic image definitions
(`_scan_images_directory`) and 12,204 from the game's `backgrounds.rpy`.
Still large: 62,204 layered image attributes (28.8 MB of instance dicts,
most with 6-7 entries), 27,306 im.Image (13 entries each, 15 MB), the
bytecode cache (46,223 entries), the expression compile cache (30,983),
screen language (9 MB), strings (40 MB). Not verified: lazy layered images
drawing correctly in play (the twin's autoplay does not get past Summertime
Saga's main menu; host tests cover the mechanism, `test_script_paging.py`
TestLazyLayeredImage, and the auto-attribute copy against 7.8.7).

Host: 396 tests OK (1 skipped). No VPK.

### 7cy. Faster paged starts; Summertime Saga to ~200 MB; big-heap mode (D-068)

Owner's go-ahead for both: memory savings and, if needed, moving RAM from
VitaGL's reserve to Python (as long as it does not hard-crash the console again).

**Starts** (paging on):
- Other languages' scripts are read when the game switches to that
  language: Ren'Py's own `config.defer_tl_scripts` (`script_filter`,
  `change_language` -> `load_language`, which runs their init code).
  Butterfly Soup on the twin: script loading 3.35 s -> 0.31 s (10 files of
  195), memory 72 -> 50 MB; Polish still works (read at the choice).
- PAGING INDEX (`game/cache/renpyvita-paging.json`): a file whose loading
  runs nothing is registered from the index on later starts, not read; its
  digest still feeds Script.digest. Helps little in practice: 91 of
  Summertime Saga's 1,625 files qualify (story files define images and
  defaults).
- Summertime Saga's start stays long: 4.5 s of script loading and 7.5 s of
  init code on the PC; the Vita was ~33x slower than the PC on Butterfly
  Soup (110 s vs 3.35 s), so several minutes per start.

**Memory** (Summertime Saga after init, twin, 32-bit estimate):
541 (no paging) -> 247 (7cx) -> 232 (layered attributes: the fields that
differ in one tuple, 28.8 -> 9.1 MB) -> 223 (image file displayables keep
filename, identity and style; ten shared values on the class, 15 -> 4 MB)
-> 199 with an 8 MB paging budget (219 files were kept at a quarter of the
heap). At the end of init the pager now sets the budget from what is free
(`_renpyvita.heap_info`: a quarter of the free heap).

**Big-heap mode** (renpy7.bin only): `platform/vita/heap.c` reads the
pending request before main() and, when the game's cache holds
`renpyvita-bigheap.txt`, leaves 96 MiB of user RAM instead of 160 (heap ~234
MiB instead of ~170); VitaGL's RAM pool is then what is free minus 48 MiB
instead of minus 88 (~48 MiB: VitaGL's own ~36 MiB plus spill room; Ren'Py
7 games no longer spilled textures there after 7cv). The marker is written
when the scripts are over 1.25x the heap (renpy7.bin then starts again at
once with the same request, `_renpyvita.relaunch`; a marker already there
never restarts it again) or when init leaves the heap over 70% full (for
the next start). In big-heap mode paging stays on and keeps a tenth of the
heap of files during init.
Risk: less RAM for VitaGL's texture spill and for large image buffers
(which fall back to the heap); allocation failures there were survivable on
the copy path (7cv). Not run on the Vita.

Host: 403 tests OK (1 skipped). Twin, Butterfly Soup: plays, save and load,
~50 MB. `RenPyVita-phase43-renpy7-bigheap.vpk` (42,711,546 bytes, sha256
`accabe6cdcdaa1418414f9ef823a7b3df7aa97ba312685aaa83624014fe5afee`).

### 7cz. Device run H (phase43): Butterfly Soup fine; Summertime Saga out of memory at the end of init (D-068)

Owner: Butterfly Soup worked, including loading a save; Summertime Saga failed to load after a while. Log: big-heap mode worked (renpy7.bin
restarted itself; "Python heap 237 MiB (big-heap mode)"; VitaGL RAM pool 44
MiB). Loading script 237.9 s (all 1,625 files read; 91 can be skipped next
time), init code 259.9 s, heap in use 185 MiB at the end of init, then 228.6
MiB after "Loading analysis data" (6.5 s), ATL analysis and clean stores,
and MemoryError while preparing screens (542 s). User RAM free stayed 39-43
MiB throughout; VitaGL's RAM pool had 7.5 MiB free.

Changes (phase44):
- Paging no longer loads Ren'Py's analysis compile cache
  (`cache/pyanalysis.rpyb`: the parsed Python of ~38,700 expressions) and
  keeps none (`_NoStoreDict` from the start). Twin, Summertime Saga: peak
  VmHWM 722 -> 583 MB (64-bit), Vita estimate after init 223 -> 195 MB;
  preparing screens 0.74 -> 1.59 s on the PC.
- Big-heap mode: reserve 96 -> 80 MiB (heap ~253 MiB); VitaGL's RAM pool
  asks for 48 MiB (44 kept, as in run H) instead of "free minus 48".
- Big-heap mode keeps 4 MB of script files during init (was a tenth of the
  heap).
Summertime Saga's start stays ~8-9 minutes on the Vita (scripts 238 s, init
260 s): the next problem after memory.

Host: 406 tests OK (1 skipped). `RenPyVita-phase44-renpy7-ss-init.vpk`
(42,710,458 bytes, sha256
`3a4c0acdc4bdcf7798122c7e0cfdd2ef5c9715f256821b85311d0ece64b1ee96`).

### 7da. Device run I (phase44): Summertime Saga plays, unplayably slow; layer index; Ren'Py 8 experiment (D-068)

Owner: Summertime Saga reaches gameplay, but almost everything takes about 30 seconds to appear. Log (phase44): heap 253 MiB in
big-heap mode; loading script 230 s, init 255 s, prepare screens 39 s,
interface start 129 s; "paging: init done, heap 195 of 253 MiB"; in game the
heap stayed 200-207 MiB, user RAM free 22 MiB.

Not paging: 18 script files read again in ~14 minutes of play, 3.8 s in all
(longest 1.0 s). The hang watchdog logged 49 freezes of 2 s or more (295 s in
all); of its 140 main-thread samples, 116 (83%) were in
`LayeredImage._duplicate` (00layeredimage.rpy: per show, a rollback-logged
`set.discard` and a `default` check for every attribute, a `get_displayable`
call for every layer; Summertime Saga has 62,204 attributes over 134 layered
images, up to 1,015 in one), 13 (9%) in image loading; 28 of the 116 in the
lazy-layer field properties (7cx). One 18 s freeze is the game's own state
machine setup after the menu.

Change (phase45, every Ren'Py 7 game; `RENPY_VITA_LAYER_INDEX=0` turns it
off): `LAYERED_FAST_7`, 7.8.7's `_duplicate` and `_choose_attributes` with the
attribute and layer walks replaced by a per-image index (attribute names,
defaults, variants, layers by attribute; rebuilt when layers are added).
Installed from `config.display_start_callbacks` through an importable module
function (renpy.backup pickles config). Checks: `tests/host/test_layer_index.py`
runs 7.8.7's own layered image block on stand-ins against the index (every
set of up to three attributes, conditions, attribute_function, variants, an
Attribute subclass, layers added later, with and without lazy layers; four
deliberate breakages each fail it) and checks the copy against upstream;
twin, Summertime Saga, `TWIN_LAYER_CHECK=1`: 134 layered images, 22,553
attribute sets, 0 differences (layers asked, order, unknown attributes,
`_choose_attributes`); `TWIN_LAYER_TIMING=1` (no paging, same 6,473 shows,
displayables stubbed): upstream 7.36 s, index 0.73 s on the PC. Not run on the
Vita.

Experiment (owner's question: run a Ren'Py 7 game on Ren'Py 8?), PC twin
only, tools in `tests/device/renpy_native/r7_on_r8/`: Summertime Saga on Ren'Py
8.5.3 from its Ren'Py 7 `.rpyc` files, on a hardlinked copy of the game.
Ren'Py 8 loads the old `.rpyc` files and retries Python 2 syntax through
`renpy/compat/fixes.py`; still needed, in order of discovery:
1. `fix_octal_numbers` turns any number starting with 0 into an octal (`0.0`
   -> `0o.0`, an upstream bug); `except X, e:` is not handled: 4 of 14,905
   Python blocks fail to compile.
2. A class named `nonlocal` (a keyword in Python 3).
3. Python 2 names: `time.clock` (75 uses), `file` (15), `itertools.izip`,
   `collections.Iterable`, `sys.maxint`, `cmp`, `reduce`.
4. Python 2 semantics with no error at compile time: `/` on integers (214
   sites), `.keys()/.items()` changed while iterated, `.keys()[0]`,
   `sort(cmp=)`, `__nonzero__`, classes with `__eq__` losing their hash.
With these (source fixes, builtins, and an AST pass for code whose PyCode/
PyExpr has py == 2) the game initialises, reaches its menu, runs its intro and
first dialogue, and stops in the bedroom free-roam (the probe only dismisses
and picks first choices), with no error. Same PC, both engines, a second
start: script load + init 18.2 s (Ren'Py 7) vs 12.6 s (Ren'Py 8); upstream
`_duplicate` on the same shows 7.36 s vs 5.32 s; Python heap estimate for a
32-bit Python after init ~541 MB (Ren'Py 7, no paging savings; 195 MB with
them, 7cz) vs ~208-224 MB (Ren'Py 8, none of them). Semantic differences that
raise nothing (division, comparisons, string types) are not covered by
running to the first room.

Host: 416 tests OK (1 skipped). `RenPyVita-phase45-renpy7-layer-index.vpk`
(42,712,679 bytes, sha256
`d6da439a6dc11ef6bfb981aa8c2b08637a238e27cd3577b1ae3c65fc7857c8d2`).

### 7db. Device run J (phase45): faster, a crash, hangs at room changes, keyboard hint; start time (D-068)

Owner: much faster, but many hangs when leaving conversations or changing rooms; the first run crashed right after "skip to
new content" (new game menu); the second (new game with cheats) worked; the keyboard prompt (Triangle) disappears too quickly. Log (phase45,
both runs in one log.txt): no freeze in `LayeredImage._duplicate` any more;
start 583 s (loading script 132 s, init 246 s of which
`backgrounds.rpyc` 51 s and `00images.rpy` 12 s, prepare screens 39 s,
interface start 129 s); in game 28 freezes of 2 s or more, most 6.1-6.5 s.

1. Crash: `ScriptError: could not find label (bedroom.rpy, 1572118328,
   97954)`. "Skip to new content" is the game's `StartRecap`: it loads
   `scripts/data/official.log`, a save made by a 2019 build, whose one
   rollback entry is at that statement (the shipped bedroom.rpy has stamp
   1667235258). Upstream rollback asks `has_label` until a statement exists;
   paging answered "yes" for any statement of a paged-out file
   (`_ScriptPager.has_name`). Now exact: each file keeps its statement names
   as runs of serials, `(file, stamp, first, last, suffix)` (Ren'Py adds
   `(file, stamp, serial, "translate"/"end_translate")` names at load); runs
   come from the start index (format 3) for files it skips, are computed
   when a file is paged out, and a file without them is read once to answer.
   Twin: with the bedroom script paged out before "Skip to new content" (as
   on the Vita, where it was read only during the restore), the old answer
   reproduces the crash with the same files read in the same order
   (bedroom, 01global_lock_check, hooks, map, pizzeria x3, hallway); the fix
   plays the recap (25 steps, a choice).
2. Room changes and the end of conversations run the game's
   `Game.main()`, which calls `renpy.free_memory()`: upstream empties every
   cache (textures, images, fonts, text layouts) and runs `gc.collect(2)`.
   Twin, `PROBE_WALK` (game_main from the bedroom, 8 times): 0.45 s each, of
   which the collection 0.29 s (~1 million objects; ~6 s on the Vita, as its
   "Initial gc took 4.95s"), then every image read again (~150 ms each on
   the Vita). `vita_free_memory` (Ren'Py 7; `RENPY_VITA_FREE_MEMORY=0` turns
   it off): images trimmed (least recently used first) to the image cache
   budget and to what leaves 40 MiB of the VitaGL VRAM pool free
   (`_renpyvita.gpu_free`, new in pyhost2.c), fonts and text layouts kept,
   released textures deleted, and the full collection only when the heap
   grew by 8 MiB since the last one or has less than 16 MiB free (else a
   young collection; Ren'Py's own idle collections still run). Twin: 0.15 s
   a room change.
3. Text layout rounds with python-future's `newround` (Decimal, pure
   Python). `fast_round` gives Python 3's round from the float itself below
   2**52 and hands everything else to newround: 0 differences over 102,848
   values (types included) against newround under the twin's Python 2, 21x
   faster there; `tests/host/test_fast_round.py`.
4. Keyboard hint: it showed while an editable input had been drawn in the
   last 0.5 s; Ren'Py 7 draws Summertime Saga's name input once. It now also
   shows while the input is part of the running interaction (Input
   per_interact, counted per interaction through
   `input_pre_per_interact`). Twin, the game's own name screen: hint
   reported up 0 of 7 seconds with the old rule, 7 of 7 with the new one;
   `tests/fixtures/input_game` now checks the hint after 4 s and runs on
   Ren'Py 7 as well.
5. Start: screens were prepared four times (main.run, change_language's two
   style rebuilds, the style preferences' update), 39 s each on the Vita.
   Style rebuilds outside init now only mark the screens unprepared, as
   upstream's rebuild does during init, and main.run leaves them for the
   first interaction, which prepares them (core.interact_core) once; a
   rebuild from an interact callback restarts the interaction before
   anything is drawn, as upstream (`RENPY_VITA_DEFER_SCREENS=0` turns it
   off). Twin: prepare + interface start 7.2 s -> 2.8 s (one pass). Loading
   a save still prepares them once (upstream: three times).
6. Start: `renpy.loader.transfn` stats every search folder for every name
   before the archives; Summertime Saga's backgrounds init asks
   `renpy.loadable` about 54 names per location. The loose file index
   answers from Ren'Py's own start listing (`listdirfiles`); names in it are
   still checked with isfile; `cache/`, `saves/`, hidden names, backslashes
   and folders added later go upstream (`RENPY_VITA_LOOSE_INDEX=0`). Twin:
   os.path.isfile 56,078 -> 3,304 calls for the same 30 steps;
   `tests/host/test_loose_file_index.py` against 7.8.7's transfn.

Also: the twin probe (`tests/device/renpy7_native/summertime_probe/`) and
`TWIN_HEAP_INFO` / `TWIN_COUNT_ISFILE` in run_host_twin7.py. Butterfly Soup
and Lake of Voices: 25 autoplay steps each on the twin, no error. None of this
has run on the Vita yet.

Host: 433 tests OK (1 skipped; `RENPY_VITA_BUILD` set).
`RenPyVita-phase46-renpy7-hangs-start.vpk` (42,718,930 bytes, sha256
`bfafdeaa6f8836b4ef55810edd3cfb6470f0277bd3c226d7117e32d5b60a0184`).

### 7dc. Device run K (phase46): errors from the loose file index; start caches (D-068)

Owner: "much faster, ... getting into somewhat playable timings. Not for
the loading though"; errors during play that could be ignored, but no way to
pick the kind of new game and no saving. Log (phase46): start 447 s (was
583): loading script 135 s (the index was rebuilt: format 3), init 220 s
(backgrounds 51 -> 16 s), screens prepared once (45 s), first
`free_memory` 4.7 s; in game 19 freezes of 2-5 s in ~10 minutes (was 28 of
~6 s), one of 18.8 s (the game's state machines at a new game).

1. Errors: `Could not find font 'app0:/fonts/Montserrat-Bold.ttf'` (10x) and
   then `NameError: name 'cheating' is not defined`. The keyboard hint (up
   for as long as an input is shown since 7db) draws with the app's font,
   an absolute device path; the loose file index (7db) answered "missing"
   for every name not in the game folders. The name screen's error skipped
   the new game choice (start_clean / start_cheat define `cheating`); the
   save screen has an input too. Absolute names (os.path.isabs: device
   paths on the Vita) now go to upstream's transfn;
   `tests/host/test_loose_file_index.py` uses the launcher's device path
   rules on a copy of posixpath and a folder named `dev:` (fails without the
   fix). The "not found" message is upstream's again. The twin could not
   show it: there the app fonts are missing and DejaVuSans is used.
2. Layered image `auto` groups walked every image name defined so far
   (78% of init samples on the Vita, `player` 34 s): `_images_with_prefix`,
   a sorted (name, position) index of renpy.display.image.image_names that
   grows with it during init (append-only until main.run sorts it), each
   answer checked against the list; outside init, the walk. Twin: init 8.5
   -> 3.9 s; 1,550 queries compared with the walk, 0 differences;
   `tests/host/test_image_prefix.py`.
3. Init cache (`renpyvita-init.bin`, paging on): a file whose loading ran
   init code (Init blocks, user statements) and early work that can be
   replayed (Python/Transform/Default create their store; Define is called
   again) is pickled once; later starts register it from the index and take
   its init entries from the pickle (md5-checked; else the file is read).
   Twin, Summertime Saga: 1,191 of 1,626 files; loading script 5.5 -> 0.9 s.
   Fingerprint after init (`tests/device/renpy7_native/init_fingerprint/`):
   image names and kinds, screens, layered image attributes, styles, store
   names and types, init entries: identical with and without the cache;
   plain store values differ only in a random seed and the state of the
   moment (also between two uncached starts). Played from the cache: new
   game to free roam, room changes, save and load, "Skip to new content".
4. Screen expression cache (`renpyvita-screens.bin`): parses (upstream's
   analysis cache key, plus the file's compile flags) and the code compiled
   from them (marshal), read for a preparation pass and released after it
   (6.4 MB file). Twin: pass 1.6 -> 0.9 s; `RENPY_VITA_SCREEN_CACHE_VERIFY=1`
   recomputed all 13,139 parses and their code: 0 differences;
   `tests/host/test_screen_expression_cache.py`.
5. Loading a save: `_after_load` forces a change to the language in use,
   which prepared every screen again (twin 1.6 of 2.4 s; ~45 s on the
   Vita). With the same language, screens prepared before, and no constant
   name rebound since the last preparation (Ren'Py requires constants not to
   change outside define/init/translate code), they stay prepared
   (`RENPY_VITA_LOAD_KEEPS_SCREENS=0` turns it off). Twin: load 2.4 -> 1.0 s.
6. The first `free_memory` takes the heap after Ren'Py's own "Initial gc"
   as its baseline instead of collecting again (4.7 s on the Vita).

Tried and dropped: not recording init-time objects in the rollback log
(the log is replaced after init): no measurable change on the twin.
Butterfly Soup's TWIN_SAVE_LOAD rollback step fails ("Couldn't find a place
to stop rolling back") with paging off and with the launchers of 41122b6 and
fdb2d7e as well: the twin's forced rollback right after a load, not these
changes. Butterfly Soup and Lake of Voices: 25 steps with save and load, no
error. The first start after installing writes both caches (slower); the
second is the one to time. Not run on the Vita.

Host: 443 tests OK (1 skipped).
`RenPyVita-phase47-renpy7-start-cache.vpk` (42,724,786 bytes, sha256
`d329ab540e706f5f9d9758d06231571844e4557bbd345d7eec11f2de007d6cc1`).

### 7dd. Device run L (phase47): out of memory at the main menu (D-068)

Owner: Summertime Saga crashed on reaching the main menu. Log (phase47,
the first start, which writes both caches): loading script 184 s (1,191
files pickled into the init cache), init 111 s (was 220), heap 210 of 253
MiB at the end of init (206 before); the first screen pass (recording the
screen expression cache) took 57 s and the heap went 213 -> 232 MiB in use,
arena 249 of 253; then, entering the game menu, `renpy.take_screenshot`:
`error: Out of memory` (a 960x544 surface, 2,088,960 bytes, just under
heap.c's 2 MiB LARGE_MIN, so from the heap).

Cause: the screen expression cache (7dc) kept every tree of the pass alive
(to match compile_expr to its parse) and every record in memory until the
pass ended, ~20 MiB on the Vita. Now: the last 32 trees only; the file is
read in one piece (a block outside the heap) with a heap index of 64-bit
hashes, each record holding its full key (compared on read); a new file is
written record by record, only by a pass that parsed something, copying
the records it reused. Twin, VmHWM after the first interaction: old cache
621/636 MB (recording/cached), new 584/596, cache off 582/594 (runs vary
by ~10 MB); pass 1.6 -> 0.9 s as before; VERIFY 0 differences;
`tests/host/test_screen_expression_cache.py` (5). The phase47 file has the
old format and is ignored. Not run on the Vita.

Host: 445 tests OK (1 skipped).
`RenPyVita-phase48-renpy7-screen-cache-memory.vpk` (42,725,650 bytes, sha256
`d988243b5c16c7ceca2ff555a8d64246bc2cf585d16f412bb556e6b46147760f`).

### 7de. Device run M (phase48): first cached start; out of memory in long image runs (D-068)

Owner: two sessions; the first crashed during or right after the game's
"previously in..." (Skip to new content), the second much later in the game, first failing to decode some images, then crashing.

Start (one log.txt, both sessions): loading script 29 s (init cache: 1,191
files; was 135-184 s), init 113 s (was 220 s), screens: 117 s in session 1
(recording the screen cache), 25 s in session 2 (all 13,139 parses from it);
session 2 reached the main menu at ~212 s (phase46: 447 s, phase45: 583 s).

Both crashes: the Python heap and the VRAM pool ran out. Session 1, during
the recap: in 15 s the heap went 226 -> 248 MiB and VitaGL's VRAM 40 -> 4
MiB (VitaGL "forcing garbage collection cycles"), then `error: Out of
memory` drawing a transition. Session 2 after ~30 minutes: heap 229 ->
245 MiB, VRAM 5 MiB, `WebPDecodeRGBAInto ... OUT_OF_MEMORY`, then
`KeyError: u'school_bissette_challenge_531e0de7_1'` from the pager, the
error screen itself out of memory.

1. Cause: Summertime Saga sets config.image_cache_size = 64 (384 MB of
   images) and Ren'Py's preload thread fills the cache with predicted
   images up to that. Upstream free_memory emptied everything at each room
   change; since 7db it trims, and a long run without room changes (the
   recap) keeps filling. Twin, recap, image cache: 145-200 of 384 MB
   uncapped. Now Cache.init caps the limit at the Vita's image budget
   (RENPY_VITA_IMAGE_CACHE_MB, 40 MB on the owner's Vita;
   `RENPY_VITA_IMAGE_CACHE_CAP=0` turns it off); twin recap: 36-40 of 40 MB
   for 90 steps. `tests/host/test_image_cache_cap.py`.
2. The KeyError: every .rpyc has slot 2 (dialogue already in Translate
   statements, this one included); Ren'Py falls back to slot 1 silently when
   slot 2 fails (out of memory), wraps the dialogue again, and, the file's
   identifiers being registered already, names them `<id>_1`. page_in now
   checks the identifiers it read against the registered ones, reads once
   more after a collection, and stops with a clear message the second time;
   `tests/host/test_script_paging.py` (2 tests).
3. Screen cache keys: Python's hash of the key tuple instead of an md5 of
   its repr, writes through a 1 MiB buffer (format 3). Twin: recording 2.2 s,
   cached 1.1 s, VERIFY 0 differences.

Twin with all of it: walk (0.15 s a room), save and load, the recap to the
bedroom (90 steps), no pager re-reads. Not run on the Vita.

Host: 449 tests OK (1 skipped).
`RenPyVita-phase49-renpy7-image-cache-cap.vpk` (42,726,652 bytes, sha256
`6634ca3c4ee883bb80c15dec469731e14da3ab63938bd1289c1ab4dec72b8578`).

### 7df. Device run N (phase49): the pizza minigame ends after one delivery (D-068)

Owner: the game worked well for the whole session; the pizza delivery
minigame (click the pizza matching a passing house, three pizzas) always stopped after the first pizza was clicked. No error in either log.

The game: `show screen minigame_pizza(level) with fade`, then
`call screen empty()` (an empty screen) until the minigame's
`timer game.eta action Return(game.status.values())`. game.eta starts as
intro + outro (7.5 s at level 2) and the minigame's sprite update raises it
on its first frame (19.3 s) and restarts the interaction. Twin (probe
PROBE_PIZZA): the minigame returned after 6.5 s every time, with or without
a tap, with the screen preparation changes off as well.

Cause: Ren'Py 7.5.0 starts a timer at its first render (Timer.render; up
to 7.4.11 at its first event: checked in 7.3.5.606, 7.4.4, 7.4.8, 7.4.11,
7.5.0, 7.5.3), and a screen update keeps the timer's state; 00compat.rpy
does not restore the old start. Under 7.8.7 the timer had started with
7.5 s before the update. Fix: for games whose config.script_version is
7.4.11 or older, Timer.render only renders (`RENPY_VITA_OLD_TIMERS=0` turns
it off). Twin: level 2 returned after 17.6 s, level 1 after 38.3 s, three
deliveries attempted; `tests/host/test_old_timers.py` runs 7.8.7's own Timer
(fails without the shim). Butterfly Soup and Lake of Voices: 25 steps, no
error.

Also: the loose file index (7db) said "missing" for a .rpyc written after
the start scan (a .rpy compiled at start), which paging then could not read
again (the twin probe's own file); compiled scripts now go to upstream's
lookup (`test_a_script_compiled_after_the_scan_is_found`).

Not run on the Vita. Host: 452 tests OK (1 skipped).
`RenPyVita-phase50-renpy7-old-timers.vpk` (42,727,312 bytes, sha256
`25f74463d0eb9df8c5468e65ab5eea25560609eaf384e0b96746f68f92d91d91`).

### 7dg. Summertime Saga 21.0 preview (Ren'Py 8.5.3) stops at boot: modules shipped as .pyc (D-068)

Owner (phase50): Summertime Saga 0.20.16 ran well; the 21.0.0-wip.8194 preview crashes on boot. Device log: `game/src/+config.rpy` line 2, an
early `python` block, `ModuleNotFoundError: No module named 'saga'`.

The game is a Ren'Py 8.5.3.26051504 build (the pinned version). Its Python
package `saga` (482 modules) is in `lib.rpa` as CPython 3.12 bytecode only
(`saga/**/*.pyc`, magic 3531, unchecked hash-based). Upstream's
`renpy.importer.RenpyImporter` imports `name.py` only ("TODO: add bytecode
handling?"). The game ships its own engine build: bytecode-compared with the
pinned source compiled at `-OO`, 159 of 165 modules are identical; the
importer is rewritten to import `.pyc` from the game files; `im.Image`
(no "@" modifiers), `loader` (no resource tree, no directory prefixes),
`renpy.pause` (`keep_rollback=delay is not None`) and the updater differ
too. The app runs its own `renpy.zip`, not the game's `renpy/` folder.

Fix (`install_pyc_imports`, Ren'Py 8 only, `RENPY_VITA_PYC_IMPORTS=0` turns
it off): `name.pyc` in the game files counts as module `name` when there is
no `name.py` (same package / namespace rules as upstream's `.py`);
`get_code` checks the magic number and unmarshals; `__file__` names the
`.py`, `__cached__` the `.pyc`, `get_source` is None.

The "@" names (2,588 files such as `pose@01.png`, `anim@12/...`,
`touch@01+&_belly.png`, which upstream reads as 1/12 size or rejects): the
game replaces `Image.__init__` itself at init (`saga/display/image.py`
`_load_data`, its own `oversample`, no "@" parsing), so nothing is needed
here; a hook for it was written, found dead on the twin, and removed. The
`renpy.pause` difference is not mirrored.

Twin (Ren'Py 8, `games-r8/ss21`: the game's archives symlinked, read only;
`tests/device/renpy_native/ss21_probe`, `SDL_VIDEODRIVER=offscreen`):
without the fix the same `No module named 'saga'`; with it the age gate,
the main menu, New game (`mode` -> `name` -> `NameInputValue.enter`), the
prologue, the first scene (`ano01`, sprites) and the tutorial, 90 steps, no
error. Script load 4.7 s, init 3.2 s on the PC (the Ren'Py 7 start caches,
paging and screen deferral of 7da-7dd are not used by Ren'Py 8 games).

Also: `live()` writes the boot lines to stderr on the PC twins when
`RENPY_VITA_LIVE_STDERR=1` (they were lost there). Not run on the Vita.

### 7dh. Sprites drawn over the bars of a 4:3 game (D-068)

Owner (phase50): sprites spill over the game's 4:3 frame. Summertime Saga 0.20 is 1024x768: on 960x544 the game is a 725x544
viewport with bars left and right.

Cause: upstream draws the screen into `glViewport(drawable_viewport)` and
relies on OpenGL clipping primitives to it. VitaGL's `glViewport`
(source/misc.c) only sets the transform (`sceGxmSetViewport`); SceGxm clips
to the render target, and VitaGL's region clip follows the scissor only. So
anything placed past the screen's edge (sprites half off screen, wide
pans) is drawn over the bars. Ren'Py 7 and 8 alike. VitaGL's scissor was
not used for the fix: its `glClear` ignores the stencil part of the scissor
(tile-sized region clip only), and the render-to-texture passes run inside
the same `draw_screen`.

Fix (`install_screen_clip`, both engines, `RENPY_VITA_SCREEN_CLIP=0` turns
it off): `renpy.display.render.render_screen` sets `xclipping`/`yclipping`
on the screen render while the GL2 draw's `physical_box` is not the whole
display; Ren'Py's own clip (the one viewports use) then crops every mesh to
the screen on the CPU. The replacement is a function of `_renpyvita_layers`
(renpy.backup pickles module globals by reference: the first version, a
closure, stopped the twin at boot with "Can't get local object").

Twin (`tests/device/renpy_native/screen_clip_check`: 800x600, a red box
past the left edge, a blue one past the right edge; the screen render drawn
at half size into a screenshot, so what lies past its edges shows),
Ren'Py 7.8.7 and 8.5.3 identical: window the game's size: not clipped;
960x544 (bars): clip on, past both edges transparent, inside unchanged;
`RENPY_VITA_SCREEN_CLIP=0`: red and blue past the edges. Cost, Summertime
Saga 0.20 on the Ren'Py 7 twin at 960x544, frames alternating on/off, 3,135
each: median `Interface.draw_screen` 0.45 vs 0.41 ms, mean 1.85 vs 1.89 ms
(PC, llvmpipe). `tests/host/test_game_engine_compat.py`: 10 tests (pyc
imports on the pinned importer.py, the clip's conditions, pickling).

Not run on the Vita. Host: 462 tests OK (1 skipped).
`RenPyVita-phase51-screen-clip-pyc-imports.vpk` (42,729,136 bytes, sha256
`409bd5d4e128db801227b573784545dcf95e861ac9af8f979fd57190080279b7`).

### 7di. Summertime Saga 21.0: data abort in VitaGL's glLinkProgram on a game shader with .p/.q swizzles

Owner (phase51, 2026-12-01): 21.0 crashed after it seemed to finish loading. Logs: `docs/logs/2026-12-01/phase51-ss21/` (`log-previous.txt` is
an older 0.20 run, 01:26, before phase51 was built). Core dump
`psp2core-1796155614-0x001bc12c2b-eboot.bin.psp2dmp` (sha256
`56a21d86...1ab89f`, not archived), ELF = the phase51 build (VPK sha256
matched).

What the device did: the 7dg `.pyc` import fix worked. Script load 37.1 s,
init 22.5 s (`game/src/+saga.rpy:1` alone 18.6 s), interface start 9.1 s,
first images of the age gate loaded at 135 s, then the crash:

- Thread `RPVT00001`, data abort, PC `SceGxm + 0x135c4`, R0 = 0, LR in
  VitaGL `glLinkProgram`, right after
  `sceGxmProgramGetParameterCount(p->fshader->prog)`: the fragment shader
  had no program.
- VitaGL's default `VGL_MODE_POSTPONED` compiles GLSL inside
  `glLinkProgram`; `glGetShaderiv(GL_COMPILE_STATUS)` reports GL_TRUE for
  every GLSL shader until then. When the compile fails, `glLinkProgram` goes
  on and reads the NULL program, so a shader that does not compile kills the
  app instead of raising Ren'Py's ShaderError. The compiler's error lines
  were dropped by `stall_diag.c`'s filter (only "source/..." lines were
  kept).
- The game registers 23 shaders of its own (`saga/init/glsl.pyc`,
  `saga/display/{blur,sdf}.pyc`, `saga/vfx/{radial,split}.pyc` in
  `lib.rpa`). VitaGL translates GLSL to Cg with macros
  (`source/shaders/glsl_translator_hdr.h`): `#define s x`, `#define t y`,
  nothing for p and q, and Cg has only the .xyzw/.rgba sets.
  `saga.frame` (the nine-slice frame drawn behind the menus, age gate
  included) reads `border.p`/`border.q`; `saga.split` reads
  `u_mode.p` on a `bvec3`. Both are valid GLSL ES 1.00 (§5.5).

Fixes:

1. `renderer/vitagl/glsl_fixup.c` (both engines): the bridge's
   `glShaderSource` rewrites every .stpq swizzle as .xyzw before VitaGL sees
   it. Not after a number (`1.`), not for longer names (`.size`, `.s2`),
   and nothing at all when the source has a `struct` (fields could be named
   s/t/p/q). Logs the first 20 rewrites.
2. VitaGL patch `0004-link-failed-shader-no-crash.patch`: `glLinkProgram`
   leaves the program unlinked when a shader has no program, so
   `GL_LINK_STATUS` is GL_FALSE; `glGetProgramInfoLog` now writes a
   terminated message (it wrote nothing, and Ren'Py printed its uninitialised
   buffer). The bridge's `glLinkProgram` logs the failure.
3. `stall_diag.c` keeps the compiler's `Shader Compiler: E]` lines.

Checks:

- Host: `tests/host/test_glsl_fixup.py` (5 tests, synthetic shaders) and
  the full suite: 467 tests OK (1 skipped) with
  `RENPY_VITA_BUILD=$HOME/APP_DEV/Vita/build-cpython`. Run over the
  text of all 23 game shaders (scratch copy, not committed): exactly the
  20 swizzles of `saga.frame` and `saga.split` change, nothing else.
- PC twin, `tests/fixtures/shader_game` (synthetic: a vec4 read through
  .s/.t/.p/.q, then a shader with an undefined name): the box draws as
  expected (top-left 600x200 green, the rest blue), the broken one raises
  ShaderError.
- Vita3K (emulator only; it runs the console's own `libshacccg.suprx`, the
  GPU is emulated), phase52 VPK: the fixture's shader is rewritten (8
  swizzles), compiles and draws the same picture as the PC (window capture);
  the broken one logs `Shader Compiler: E] unexpected undeclared identifier
  'no_such_name'`, `program 5 left unlinked`, Ren'Py's `Error linking
  shader ('fixture.broken', ...)` and shows Ren'Py's exception screen; the
  app keeps running.
- Vita3K, a scratch game (never committed, built from the owner's copy:
  `register_shader` arguments read from the bytecode without running it)
  that compiles each game shader through `renpy.display.draw.shader_cache`
  as `(name,)` and `(name, "renpy.texture")`: all 23 link with
  `renpy.texture` (the way the game draws them). The 6 single-part failures
  (`saga.trap`, `wipecc2`, `wipeccw`, `wipemiddle`, `wipetex`, `glow`: no
  `v_tex_coord` without `renpy.texture`) fail on the PC twin too, and
  `saga.flashback` fails there alone, so none of them is a Vita difference.
  First compiles took 100-270 ms each.

Not run on the Vita. Not checked: whether the uniforms of these shaders
(`bvec3 u_mode`, `float step` shadowing `step()` in `saga.radial`) behave at
draw time; the 0.20 bar clipping of 7dh (no 0.20 run on phase51 in these
logs). 21.0 start-up is slow (about 2 min 15 s to the age gate on the
device) because the Ren'Py 7 start caches do not apply to Ren'Py 8 games.
`RenPyVita-phase52-shader-swizzles.vpk` (42,734,907 bytes, sha256
`56c351fe42b3faba58441ac6f3440e8f38776e052e569bcda4a7d32bfd4e0aeb`).

### 7dj. Device run M (phase52): Summertime Saga 21.0 out of graphics memory a few minutes in (D-068)

Owner: the game crashed after a few minutes of play: first a broken dialogue showing black images with text over them, then a crash at the next scene. Logs: `docs/logs/2026-12-02/phase52-ss21/`
(`log-previous.txt` is the phase51 run of 7di again). No core dump: Ren'Py
stopped with exit status 1 after 355.9 s.

The shader fix of 7di works on the device: `glbridge: shader 8: 2 .stpq
swizzle(s) rewritten`, the age gate and menus drew, the game started.

Cause: Summertime Saga 21.0 sets a 512 MB image cache ("image cache limit
in effect: 512.0 MB"). The app's 64 MB budget (from the VRAM free at game
start) is only Ren'Py's default, and the cap of 7de was installed for
Ren'Py 7 games only. Ren'Py's preloader filled the cache: VitaGL free VRAM
81 -> 0.1 MiB and its RAM pool 31.5 -> 0.2 MiB within about 3 minutes of
play, VitaGL forced its own collections (`gpu_alloc_mapped_aligned_for_gpu
failed ... 5592544 bytes`), decoded images waiting for upload held the heap
(arena 169 of 170 MiB). Then `MemoryError` in `hbfont.io_func` (the font
reads: the broken dialogue text the owner saw) and `Out of memory` creating
a surface for `art/cast/debbie/body/stove_cook/normal/robe/default.png` in
`ano01.rpy:84`; the error screen itself ran out too.

Fix: `install_image_cache_cap` applies to both engines (8.5.3's
`Cache.init` is 7.8.7's; `RENPY_VITA_IMAGE_CACHE_CAP=0` turns it off).
`tests/host/test_image_cache_cap.py`: a 512 MB case. The SS21 probe logs
the image cache size.

Twin (Ren'Py 8, `games-r8/ss21`, `RENPY_VITA_IMAGE_CACHE_MB=64`, probe with
240 steps): "cache limited to 64 MB for the Vita (the game asks for 512
MB)"; the cache stayed at 54-64 MB through the menu, the prologue and
`ano01` to the free-roam map (`loop.rpy:27`), no error. The twin cannot
show the Vita's memory; whether the heap also stays within bounds there is
not checked.

Not run on the Vita. Host: 468 tests OK (1 skipped).
`RenPyVita-phase53-ss21-image-cache.vpk` (42,735,004 bytes, sha256
`a387e0f01b63b76803c8566ba76c6bb795cb1d6c89662aaf9dea14f14e62accb`).

### 7dk. Device run N (phase53): the same crash with the cache capped; mipmaps from config.mipmap = "auto" (D-068)

Owner: the same crash at the same moment, after the same visual glitches. Logs: `docs/logs/2026-12-02/phase53-ss21/`
(`log-previous.txt` was the phase52 log of 7dj, not copied again).

The cap of 7dj was in effect ("cache limited to 64 MB for the Vita (the
game asks for 512 MB)", "image cache limit in effect: 64.0 MB"), and the
run went as before: VitaGL free VRAM 81.6 -> 0.4 MiB and its RAM pool
31.5 -> 0.2 MiB, heap arena 168 of 170 MiB, `MemoryError` in the font
reads, `Out of memory` at the same image in `ano01.rpy:84` (233 s of game).
VitaGL's failed requests were 5,592,544 bytes (a 1024x1024 RGBA mip chain)
and 2,073,600 (960x540 RGBA).

Cause: the game sets `config.mipmap = "auto"`, which replaces the app's
`False` (D-041 addendum). Ren'Py 8 resolves "auto" to `GL2Draw.auto_mipmap`,
true whenever the game is drawn below 75% of its size: 1920x1080 on 960x544
is 50%. Every image texture got a mip chain, and VitaGL builds the chain of
an NPOT texture at the next power of two (7bd): a 960x540 half-size image
takes 5.6 MB instead of 2.1 MB. Ren'Py counts a texture with mipmaps as 1.34
times its size, so its 64 MB cache held about 2.7 times that in VitaGL.
Twin, `PROBE_TEXTURES=1` (live GL textures by size and mipmap property):
"config.mipmap 'auto', auto_mipmap True", all image textures `mipmap=True`.

Fix (`install_no_auto_mipmap`, with config.mipmap off, both engines;
`RENPY_VITA_NO_AUTO_MIPMAP=0` turns it off): when Cache.init runs with the
game's final config, `config.mipmap` "auto" becomes False, and an interact
callback keeps `GL2Draw.auto_mipmap` False (recomputed on a display reset);
a game or image asking for `mipmap=True` keeps it.
`tests/host/test_no_auto_mipmap.py`: 4 tests.

Twin (64 MB, 240 steps): "config.mipmap 'auto' -> False"; every texture
`mipmap=False`; Ren'Py's texture total in the prologue 63.4 MB at most (79.5
before), in `ano01` 63.1 (81.8); prologue, `ano01` and the free-roam map
with no error. The twin cannot show VitaGL's power-of-two chains, so the
saving on the Vita is expected to be larger than on the twin; the broken
dialogue text is explained by the font reads failing for lack of heap, not
checked further. Not run on the Vita. Host: 472 tests OK (1 skipped).
`RenPyVita-phase54-no-auto-mipmaps.vpk` (42,735,609 bytes, sha256
`f5a4fe249cccbfe8a02b9bb64f79a67c935723f6bbff56f922e3b1b70084cecf`).

### 7dl. Device run O (phase54): plays much longer; heap full: empty squares, then a crash in the save screenshot (D-068)

Owner: a much better run, long and smooth; in several scenes one or more elements showed as squares, as if they had failed to load, and the crash came in a scene with many such squares. Logs:
`docs/logs/2026-12-02/phase54-ss21/` (`log-previous.txt` was phase53's log,
not copied again). Core dump `psp2core-1796244345-0x001b7b20a5-eboot.bin.psp2dmp`
(1,615,472 bytes, sha256 `4360adad...fce22`), not archived.

The fixes of 7dj/7dk hold: VitaGL VRAM stayed 3-20 MiB free, its RAM pool
5-28 MiB, over about 23 minutes of play. The heap ran out instead: in use
139 MiB at the main menu, 155 MiB after 8 minutes, then flat at 156-160 MiB
(no leak) in the 170 MiB heap (arena 166-168.5 MiB), while 67-75 MiB of
user RAM stayed free outside it all session. Images then failed to decode
(`WebPDecodeRGBAInto failed: libwebp status OUT_OF_MEMORY`, 749 s and 1039
s; the squares), fonts failed to read (`MemoryError` in `hbfont.io_func`).
Crash (core dump, phase54 ELF): data abort in SceLibKernel's copy, R0 = 0,
called from VitaGL `glReadPixels` (framebuffers.c:865) <- `bridge_glReadPixels`
<- `GL2Draw.screenshot`: Ren'Py's save screenshot does not check its
`malloc` of the 960x544 pixel buffer.

Fixes:
1. `runtime/renpy/native_patches/0009-gl2draw-screenshot-no-memory.patch`:
   without the buffer the screenshot is black and the Ren'Py log says so;
   the bridge's `glReadPixels` also skips a NULL destination (logged).
2. Big-heap mode for Ren'Py 8 games (eboot.bin), as renpy7.bin's (7cy): the
   launcher's heap watch (`install_heap_watch`, every 5 s,
   `RENPY_VITA_HEAP_WATCH=0` turns it off) writes the game's
   `game/cache/renpyvita-bigheap.txt` when more than 85% of the heap is in
   use (WaniGame peaked at 80%, Summertime Saga 21.0 at 94%); the picker
   then plays that game after restarting eboot.bin with
   `handoff-eboot-game.txt`, which makes `platform/vita/heap.c` reserve 120
   instead of 160 MiB (heap 170 -> about 210 MiB on the owner's Vita), and
   `renderer_vitagl.c` gives VitaGL's RAM pool free minus 48 MiB (the same
   68 MiB as before). Once per start (no second restart, even if the bigger
   heap is not granted); back to the menu with the normal heap.
   `_renpyvita.heap_info()` in eboot.bin. Big-heap mode leaves about 35 MiB
   outside the heap for large blocks (Summertime Saga peaked at 35; they fall
   back to the heap when there is no room).

Vita3K (emulator only, `docs/logs/2026-12-02/vita3k/big-heap-restart-log.txt`):
boot_game with the marker in its cache, autostart: "needs the bigger Python
heap ... restarting eboot.bin", heap 205 -> 245 MiB, RAM pool 68 MiB both
times, "started for ... (big-heap mode)", game exited normally. The marker
was removed afterwards. Host: `tests/host/test_heap_watch.py` (3 tests);
475 tests OK (1 skipped).

Not run on the Vita. Not checked: that 210 MiB is enough for Summertime
Saga 21.0 for long sessions (it held 157-160 MiB in use plus fragmentation);
the black screenshot path itself (needs the heap full). The first start of
21.0 with phase55 writes the marker (at about 85% in use, a few minutes in);
the next start of the game gets the bigger heap.
`RenPyVita-phase55-ss21-big-heap.vpk` (42,735,669 bytes, sha256
`9ba6d04d9f461a87fa56c97499021bcc6a5dc315ece75d89865537f53c7862fb`).

### 7dm. Device run P (phase55): plays better; a save runs the heap out and the app dies (D-068)

Owner: it played much better, but crashed on saving. Logs:
`docs/logs/2026-12-02/phase55-ss21/` (`log-previous.txt` was phase54's
log, not copied again). No core dump was returned.

This was phase55's first start of Summertime Saga 21.0, so it still had the
normal 170 MiB heap: the heap watch wrote the big-heap marker at 261 s (146
of 170 MiB in use), for the game's next start. VRAM stayed 1-16 MiB free.
The heap went on growing: 146 MiB at 261 s, 156 at 704 s, 164 at 734 s
after a burst of image predictions (111 images in 23 s). At about 733 s the
owner saved: `rollback.py purge_unreachable` alone held the frame for 4 s,
then `renpy.save` -> `pickle.dump` raised MemoryError (in the rollback log,
entry 86 or later). Ren'Py's error screen then ran out of memory drawing its
own text (`renpy.pygame.error.error: Out of memory` in `Surface.__init__`,
`hbfont.io_func` MemoryError, "deallocated bytearray object has exported
buffers"), one exception inside another, and the log stops at 751 s (heap
168.2 MiB in use, arena 169.9 of 170).

Twin (Ren'Py 8, `games-r8/ss21`): the game sets
`config.rollback_length = 512`, four times Ren'Py's default 128. Every
rollback entry keeps that step's scene lists and changed store values, and
every save pickles the whole log.

Fixes (`runtime/python/vita_launcher.py`, both engines):
1. ROLLBACK CAP: once the game's config is final (`Cache.init` wrapper, as
   7dj/7dk), a `config.rollback_length` above 128 becomes 128
   (`RENPY_VITA_ROLLBACK_LENGTH`, 0 = off); upstream's `RollbackLog.begin`
   then drops the oldest steps. Known limitation: rollback reaches back 128
   steps on the Vita (feature matrix).
2. LOW-MEMORY SAVES: a save the player asked for that fails with
   MemoryError drops all but the newest 32 rollback steps (with `begin`'s
   hard-checkpoint bookkeeping), collects garbage and tries once more; if
   that fails too the game goes on unsaved, says so with `renpy.notify`
   ("Not saved: the Vita ran out of memory.") and the log says so. The slot
   is untouched (upstream writes a new file and renames it after a whole
   save). Autosaves keep upstream's handling (their thread ignores errors).
   Every save is logged with its time and rollback size. The wrapper
   replaces `renpy.loadsave.save` and `renpy.exports.save`, under that
   module and name so Ren'Py's reload backup can pickle it.

Twin checks (`ss21_probe`, new `PROBE_SAVE_AT` / `PROBE_SAVE_OOM`, which
injects MemoryError into the save's pickling; `RENPY_VITA_ROLLBACK_LENGTH=10`
so the name screen leaves the log): "rollback: limited to 10 steps for the
Vita (the game asks for 512)"; save at step 75 written (163,874 bytes, 0.1 s,
peak 1.8 MB extra on the 64-bit host); step 85 with one injected failure
"saved on the second try", file written; step 95 with two "not saved: still
out of memory; the game goes on", no file, the probe went on to 110 steps.
Probe fix: the action it pressed (the game's `InputValue`, whose
`__reduce__` raises NotImplementedError on purpose, `saga/store.py:52`) was
kept in a store variable, so every probe save failed; it is now held
outside the stores. The twin's rollback log stays at about 32 entries (the
probe idles on the map), so the size of a save after a long session is not
measured.

Host: `tests/host/test_low_memory_save.py` (7 tests);
`test_vita_launcher_py2.py` runs the wrapper under Python 2.7 and pickles
it; 483 tests OK (1 skipped).

Not run on the Vita or Vita3K. Not checked: the big-heap restart on the
device (the owner's Summertime Saga 21.0 now holds the marker, so its next
start should log "big-heap mode" and a heap of about 210 MiB); how much the
128-step cap saves on the device; the "not saved" note while the heap is
really full. `RenPyVita-phase56-ss21-save-memory.vpk` (42,737,212 bytes,
sha256 `2d210e96ddf3fe282c9eb0e70e38f766e04c52111f518d884be5e54df066d55a`).

### 7dn. Device run Q (phase56): Summertime Saga 21.0 saves; ZATO sent to the wrong engine

Owner: saving now works and sprites no longer disappear; ZATO would not launch.. Logs:
`docs/logs/2026-12-04/phase56-zato/` (`log-previous.txt` is the Summertime
Saga run, `log.txt` the ZATO one).

Summertime Saga 21.0 (phase56, on the Vita): the picker restarted eboot.bin
for it ("started ... (big-heap mode)"), Python heap 210 MiB; "rollback:
limited to 128 steps (the game asks for 512)"; two saves, "'1-2' saved in
3.0 s" and "2.6 s" (rollback log 129 entries each); heap in use at most
160.4 MiB (arena 166.1 of 210); no image decode or MemoryError failures; the
owner quit normally after 961 s. This verifies on the device the big-heap
restart of 7dl and the rollback cap of 7dm. The out-of-memory retry of 7dm
was not needed, so it is still unverified on the device.

ZATO: the picker listed it as "Ren'Py 7.5.3 py2" and started renpy7.bin;
Ren'Py 7.8.7 stopped before loading the script: `loader.read_index` ->
`ValueError: unsupported pickle protocol: 5` (the archives' index was
pickled by Python 3). ZATO is Ren'Py 8.0.3 (`lib/py3-*`, `lib/python3.9`,
`game/script_version.txt` "(8, 0, 3)"). Ren'Py 7.5/8.0 (and 7.6/8.1)
shipped one source tree for both Pythons, and its `renpy/__init__.py` holds
`if PY2: version_tuple = (7, 5, 3, ...)` then `else: version_tuple = (8, 0, 3,
...)`. `app/game_library.c` took the first, and a version 7 also overrode
the `lib/` check into Python 2. Twofold (8.0.3) was misread the same way
(the 8.0.3 noted in D-068 R7-3).

Fix (`detect_engine_version`): with several `version_tuple`s, the one
matching the game's Python wins: `lib/` first, then
`game/script_version.txt` when there is no `lib/`; one tuple is used as
before. Scan of the owner's game copies on the PC: ZATO and Twofold now
"8.0.3, Python 3, playable" (eboot.bin); every other game keeps its version
and Python. Host: `test_game_library` (ZATO layout, the same source built
for Python 2 -> 7.5.3 on renpy7.bin, no `lib/` -> script_version.txt); 484
tests OK (1 skipped).

Twin (Ren'Py 8.5.3, `games-r8/zato`, the archives symlinked read only):
ZATO boots (init code 84 ms) and plays from `script.rpy:35` to
`script.rpy:209` in 160 s of probe steps (snow, school, classroom scenes),
no exception; "Failed to initialize steam" (no `_ctypes`) is logged and
ignored by Ren'Py, as for other games.

Not run on the Vita or Vita3K. `RenPyVita-phase57-zato-renpy8.vpk`
(42,737,864 bytes, sha256
`9160e497f771a1343bf338e4d4b5870c009fece14eaea315f3c44c73eb4871f2`).

### 7do. South Scrimshaw (Ren'Py 7.6.0) listed as "not supported"

Owner: the picker calls South Scrimshaw incompatible, as a Ren'Py 7.0 game. The picker
reason was "made with Ren'Py 7 or older (Python 2); not supported yet": no
version was read. South Scrimshaw is Ren'Py 7.6.0 (`lib/py2-*`,
`lib/python2.7`, `game/script_version.txt` "(7, 6, 0)"). Ren'Py 7.6/8.1
write `version_tuple = VersionTuple(7, 6, 0, vc_version)` (and
`VersionTuple(8, 1, 0, ...)` for Python 3), and `detect_engine_version` only
matched `version_tuple = (`. With no version, a Python 2 game fell into the
"Ren'Py 6 or unknown" branch, which stays unsupported.

Fix: `version_tuple = VersionTuple(` is read like `version_tuple = (`; the
choice between the 7.x and 8.x tuples (7dn) is unchanged. Scan of the
owner's game copies on the PC: South Scrimshaw now "7.6.0, Python 2,
playable" (renpy7.bin); every other game keeps its version, status and
Python. Host: `test_game_library` (7.6.0 Python 2 layout, the same source
built for Python 3 -> 8.1.0); `unittest discover -s tests/host`: 440 tests
OK (9 skipped).

Not run on the Vita or Vita3K; whether Ren'Py 7.8.7 runs South Scrimshaw is
untested. `RenPyVita-phase58-versiontuple.vpk` (42,737,065 bytes, sha256
`c75b430c8600bb801818294834c117c44fa10febc7a71f013144814223d6e7cc`).

### 7dp. Version detection reworked from the upstream release history

Owner: version detection has failed repeatedly; make it reliable. After 7dn (ZATO) and 7do (South Scrimshaw), the picker's version
and Python detection was rebuilt from a survey of every upstream release
rather than patched one form at a time. The method and the per-era table are
in `docs/VERSION_DETECTION.md`.

Survey (blobless clone of renpy/renpy, 607 release tags): five ways of
recording the version (`version = "Ren'Py 6.x"` to 6.12.0; one
`version_tuple = (...)`; a 7.x and an 8.x tuple from 7.4.10; the same as
`VersionTuple(...)` in 7.6.0/8.1.0; `vc_version.py` `version = '...'` from
7.6.1/8.1.1, unchanged in 8.6). Owner's games: Summertime Saga 21 ships the
engine as `.pyc` only (version was "unknown"). Methods (8.3.0, Python 3) has
`script_version.txt` `(7, 3, 5)`, and Echo (7.2.2) has `(6, 99, 8)`, so
`script_version` is a compatibility level, not the engine
(`_set_script_version`). Archive indexes are pickle protocol 2 in every
Python 2 game and 5 in every Python 3 one; `.rpyc` files are protocol 2 in
both.

Change (`app/game_library.c`): the Python comes from `lib/`, then
`renpy/` bytecode (`__pycache__`, `.pyc` magic, `.pyo`), then the smallest
archive's index protocol (protocol 3+ also overrides `lib/`: Python 2 cannot
read it), then `game/cache/bytecode-NN.rpyb`, then the version, then
`script_version`. The version comes from `vc_version.py`, then
`vc_version.pyc/.pyo`, then `__init__.py` (both tuple forms, or the 6.x
string). A Python 2 game with no version is Ren'Py 7 when `lib/py2-*` (7.5+
layout) or a 7.x `script_version` says so, else still "7 or older, not
supported yet". New `GameEntry.detected_by`, logged by the picker
(`py3 (version: vc_version.py; python: lib/)`).

Results:

- Every release tag rebuilt as a fake game (its `__init__.py`, the
  `vc_version.py` its build writes), with `lib/` and with only
  `script_version.txt`: 1214/1214 right. The code before 7do misread 146
  (6.7-6.12.0 and 7.6.0/8.1.0), 7do's 118 (6.7-6.12.0).
- The owner's 12 games as shipped: same versions as before, plus Summertime
  Saga 21 now 8.5.3.26051504 (from `vc_version.pyc`). Copies without `lib/`:
  all 12 the same. Copies of `game/` only: the Python right in 12/12 (archive
  index or `game/cache`); Echo there is "not supported" (its
  `script_version` 6.99.8 cannot rule out Ren'Py 6).
- Host: `test_game_library` (one fixture per era and fallback; `py2only`,
  `lib/py2-*` without a version, is now Ren'Py 7, playable);
  `test_picker` links zlib. `unittest discover -s tests/host`: 441 tests OK
  (9 skipped). Vita build: no new warnings.

Not run on the Vita or Vita3K. `RenPyVita-phase59-version-detection.vpk`
(42,741,562 bytes, sha256
`29991c1816ede3a6a2b2309b1c8ca4919a91b0cb3dcf083388e0b6537223f062`;
replaces phase58).

### 7dq. Device: South Scrimshaw (Ren'Py 7.6.0) plays on renpy7.bin

Owner's report (2026-12-06, a 7dp build, no logs sent): South Scrimshaw,
listed as Ren'Py 7.6.0 since 7do/7dp, starts on renpy7.bin and plays
acceptably; some scene changes are slow to load. First device evidence of a
7.6 game on Ren'Py 7.8.7. Not measured: load times, memory, which scenes.

### 7dr. Converted movies on Ren'Py 7 (host only)

Ren'Py 7 games now get the movie handling of Ren'Py 8 games (D-069):

- `picker.c` `start_renpy7` asks the movie question (`movies_before_play`,
  D-059) before handing over; `renpy7_main.c` sets `RENPY_VITA_MOVIE_CACHE`
  to the game's cache folder before Python starts.
- `vita_launcher.py`: the movie cache helpers run under Python 2 (io.open,
  IOError, float division, byte iteration, `open()` where 7.8.7's loader has
  no `open_file`). `overlay_install` already ran on both engines, so the
  file callback that swaps in the converted copy is installed there too.
- Ren'Py 7.8.7 has no `find_oversampled`: `MOVIE_SCALE_7` wraps
  `Movie.render` and enlarges the frame of a converted copy by
  original/converted width (forward/reverse matrices, as upstream's
  `resize_movie`). Movies with `size=` and start/fallback images are left
  alone. Frame counts (`MOVIE_STATS`) are installed on Ren'Py 7 too.
- Hardware H.264: `renpy7.bin` has had the `avcodec_open2` wrap since D-068
  (`__wrap_avcodec_open2`, `video_hw_open2`, `ff_h264_vita_decoder` are in
  its ELF; 7.8.7's ffmedia opens codecs with `avcodec_open2`). No change.

Results:

- Host, Python 3: `TestMovieScale7` (fake 7.8.7 Movie) pass; full suite 488
  tests OK (1 skipped).
- Host, Python 2.7.18: `test_vita_launcher_py2` 11 tests OK, including the
  same cache file name as Python 3 for a non-ASCII path, the callback with
  a byte-string name and no `renpy.loader.open_file`, and pickling of the
  wrapper by reference.
- Host twin (real Ren'Py 7.8.7, 1280x720 game, a 640x360 VP9 movie with a
  320x180 H.264 copy in the cache): the copy played ("playing the converted
  copy of intro.webm") and the movie rendered at 640x360. Control, the same
  copy listed as not smaller: 320x180.
- Vita cross-build and VPK: built, no warnings.
- Vita3K, device: not run.

### 7ds. MPEG-1/2 movies (.mpg): decoders added to the Vita's FFmpeg (host only)

South Scrimshaw (Ren'Py 7.6.0) ships three loose movies in `game/video/`
(`eelScan.mpg`, `eggBreak.mpg`, `motherScan.mpg`): MPEG program streams with
MPEG-2 video at 1920x1080 and MPEG audio. Our FFmpeg allow-list
(`build_ffmpeg.sh`) had no `mpegps` demuxer, no `mpeg2video` decoder and no
`mp2` decoder (checked with `nm` on both executables), so these could neither
play nor be converted on the Vita. Upstream renpy-build (`tasks/ffmpeg.py`)
enables all three.

D-070 adds the demuxers `mpegps`, `mpegts`, `mpegvideo`, the decoders
`mpeg1video`, `mpeg2video`, `mp2` and the `mpegvideo` parser.

Results:

- Vita FFmpeg rebuilt (same 9.0.2 tarball and patch); the new decoders and
  demuxers are in `libavcodec.a`/`libavformat.a` and in both linked
  executables (`RenPyVita`, `RenPyVita7`). libavcodec.a +46 KB (the MPEG
  video code is mostly shared with the MPEG-4 decoder already present); VPK
  +100 KB. App and VPK build with no warnings.
- Host check with the Vita's exact codec lists: FFmpeg 9.0.2 and x264
  b35605ac built for x86-64 with `build_ffmpeg.sh`'s decoder, demuxer and
  parser lists (no `h264_vita`, no x86 assembly), `assets/movie_convert.c`
  linked against it. `eelScan.mpg`: probed as mpeg2video 1920x1080, 11.6 s,
  one audio stream, not hardware-playable; converted to H.264 960x540, 276
  frames, flagged hardware-playable; the copy decodes completely with these
  decoders (h264 video, the copied MP2 audio). The copy's container duration
  is 11.95 s against 11.57 s (the audio stream runs longer than the video).
- Vita3K, device: not run. Not measured: software playback speed of 1080p
  MPEG-2 on the Vita, conversion time on the Vita.

### 7dt. Twofold: black behind the text on the Vita; Echo's converted intro (device)

Logs: `docs/logs/2026-12-06/phase61-echo-twofold/` (`log.txt`, the app log of
an Echo session then a Twofold session; `Twofold-log.txt`, Ren'Py's log).

**Echo (Ren'Py 7.2.2, renpy7.bin), first device run of 7dr.** The picker
asked about the VP9 1920x1080 intro; converted on the Vita in 108 s (301
frames, 2.8 fps). In the game: "playing the converted copy of
images/EP_EchoSplash.webm"; the YUV self-test passed; "H.264 960x540 on the
hardware decoder", 2.0 ms per hardware call, 8.4 ms copy out. But Ren'Py
took only 89 of the 299 frames decoded in 10 s ("210 dropped unseen"): each
frame it took cost 34.1 ms of premultiply and 15.4 ms of upload on the main
thread, so the intro showed at about 9 frames a second. Not addressed here.

**Twofold (Ren'Py 8.0.3 game, eboot.bin).** Owner: on the Vita, Twofold
shows black behind its text wherever text appears; on a PC the text is shown
over an animated scene. Ren'Py's log has no error.

Cause: the scenes use Ren'Py's 3D stage camera (`camera master:
perspective True`, `zpos`, images with `zpos -200 zzoom True`, a `blend
"multiply"` texture), not `gl_depth`. The 7dh screen clip sets Ren'Py's
own clipping (`xclipping`/`yclipping`) on the screen render while the
screen has bars, and that clipping crops a layer drawn through a
perspective projection away entirely. On the Vita a 16:9 game has 2-pixel
bars (physical box 0,2,960,540 of 960x544), so the clip was on in every
Twofold scene and the whole master layer was dropped: only the screens
layer (the text) was drawn.

Found on the Ren'Py 8 twin (`games-r8/twofold`, the game's archives linked
read only, a probe copied into the twin copy only): master layer contents
dumped during the intro (black, intro_foreground_anim, intro_olive, texture,
eye_overlay, shadow, all present); hiding them one by one changed nothing;
replacing the camera with a plain `Transform(perspective=True)` still blank,
no camera: drawn. A minimal game (Solid background, a box, `camera:
perspective True`) is drawn at 960x540 and blank at 2377x1337 (a 1-pixel
bar from rounding) and drawn there with `RENPY_VITA_SCREEN_CLIP=0`. With the
7dh launcher at the Vita's geometry (`renpy.set_physical_size((960, 544))`):
Twofold's intro blank; with the fix: the intro and its animation.

Fix (`screen_clip_render_screen`, both engines): while there are bars, the
screen render is wrapped in a new render with four black solids over
everything outside the game's screen (one screen size deep), and that render
becomes `renpy.display.render.screen_render` (mark_sweep keeps what it
reaches). Nothing is cropped any more; what is drawn past the edges is
covered instead.

Results:

- Twin, Ren'Py 8 and 7: `tests/device/renpy_native/perspective_check` (new;
  1280x720, window 960x544 with bars, `camera: perspective True`, a box at
  `zpos -200`): box and background drawn, as with the clip off; with the 7dh
  launcher, grey instead of both. `screen_clip_check` (7dh, 4:3 at 960x544):
  inside unchanged, past both edges black (was transparent with the 7dh
  clip, red/blue with none).
- Twin, Twofold at 960x544 with bars: the intro drawn (text over the scene).
- Host: `test_game_engine_compat` rewritten for the painted bars (12 tests);
  full suite 490 tests OK (1 skipped).
- Vita build and VPK: no warnings. Vita3K, device: not run.

### 7du. Twofold's first-run setup menu with touch and d-pad (twins)

Owner, on the phase62 build: Twofold plays well, but its first-run setup
(font, text colour, volume) cannot be answered. With the d-pad only the top
option (up) or the bottom one (down) can be highlighted, never one between;
a tap on any option highlights it and the highlight goes away at once.

Cause (the game's choice screen, Ren'Py's focus code; nothing of ours):
each button has `hovered [..., With(Dissolve(.15)), SetScreenVariable(
"current_hover", t)]`, `unhovered [..., With(Dissolve(.2)), ...]` and
`SensitiveIf(current_hover == t or current_hover == -1)`.

- D-pad: once a button is hovered the others are insensitive, and
  `focus_nearest` only sees sensitive buttons: nothing below or above.
  On a PC, a mouse leaving the button unhovers it first.
- Touch: SDL turns a touch into a mouse move then a press. The move hovers
  the button and starts its 0.15 s dissolve; a transition passes no events
  on until it has run (`Dissolve.events`), so the release of a tap is
  dropped; the touch release then unfocuses (Ren'Py 8, core.py), so the
  highlight goes away. On a PC the pointer hovers long before the click.

Fix (D-071, `install_focus_fixes`, both engines, `RENPY_VITA_FOCUS_FIX`):
hover and unhover actions run for a touch event start no transition; a d-pad
move that finds nothing from a button with an `unhovered` action unfocuses
it and is tried again on the next layout.

Results:

- Twin, Twofold (8.0.3 on 8.5.3; persistent data removed so the setup
  runs; a probe in the twin copy only posts touch-flagged mouse events or
  `focus_*`/`button_select` events): a 0.1 s tap on the third font sets
  `persistent.accessibility_textfont` to Atkinson Hyperlegible and the menu
  moves on; without the fix, nothing is chosen. D-pad down, down, down, up,
  A: top, middle, bottom, middle, Nunito chosen; without the fix, focus
  stays on the top option.
- Twin, `tests/device/renpy_native/focus_check` (new; the same button
  pattern, a tap on the third button, then d-pad down x3, up, A):
  Ren'Py 8 and 7 with the fix: both ok. Without: Ren'Py 8 both fail;
  Ren'Py 7 the tap fails, the d-pad passes anyway (7.8.7 moved off the
  first button here; not investigated). On the Ren'Py 7 twin the check also
  moves SDL's pointer: 7.8.7 refocuses at the real pointer after a restart,
  which on the Vita follows the finger.
- Host: `test_game_engine_compat` 20 tests (8 new); full suite 498 OK
  (1 skipped).
- Vita build and VPK: no warnings. Vita3K, device: not run.

### 7dv. Twofold slowdowns: images never predicted in animated scenes (device log, twin)

Logs: `docs/logs/2026-12-06/phase62-twofold-slowdowns/` (`log.txt`, the app
log; `Twofold-log.txt`, Ren'Py's log). Build: phase62 (before 7du). Owner:
many slowdowns during play.

Device log, 10 minutes of Twofold:

- 415 `freeze:` lines; freezes of 2-17 s (no frame), nearly all with the main
  thread in `pgrender.load_image` under `Cache.get` from `predict_one`
  (images loaded synchronously because they were needed now).
- `images:` lines: 5-10 images loaded per 10 s through play, 450-1125 ms each
  on average (max 2.4 s); textures halved (D-063), so decode is the cost.
- Frame rate from 60 fps (static scenes) down to 23-39 fps, and from 515 s to
  613 s 0.7-10 fps: decoding took most of each 10 s on the main thread.
- No crash; VitaGL free VRAM 4-21 MiB, image cache 64 MB.

Twofold's images: sprites drawn as stacks of full-canvas 1600x3300 WebP
layers (body, outlines, eyes, eyebrows, mouth, glasses, overlay), pictures of
2560x1440 and 3840x2160, all WebP.

Twin (Ren'Py 8, the game's archives linked read only, persistent data
removed; a probe in the twin copy logs every image load with its thread:
960x544 window as on the Vita, 64 MB cache, a line a second from
`olive_A1S1`):

- 252 of 263 loads on the main thread, 11 on Ren'Py's preload thread; 93
  reloads. With a 400 MB cache: still 41 of 51 first loads in play on the
  main thread, so the cache size is not the cause.
- Statement prediction (`Context.predict`) ran four times in ~50 s of play;
  each interaction's prediction coroutine stayed at its first step.
  `idle_frame` ran ~200 times a second, never "expensive", and broke off at
  once each time: an event was waiting, a REDRAW in 630-830 of ~1000 calls.
  In an animated scene the next frame's REDRAW is queued before the idle
  step runs, so upstream's look-ahead never runs (`config.debug_prediction`:
  no exceptions).

Fix (D-072, `install_predict_slice`, both engines): after upstream's
`idle_frame`, the statement look-ahead gets 4 ms (at least one step) even
with an event waiting; screen prediction still waits for an idle frame.

Results:

- Twin, Twofold, same run, 64 MB: gameplay loads on the main thread 35 -> 14
  of 45-47 (preload thread 10 -> 33). Every phone-call picture (3840x2160)
  and every sprite layer but one is now loaded by the preload thread before
  it is shown; left on the main thread: small interface images from screens
  (textbox pieces, buttons) and one outline layer.
- Twin, `focus_check` on Ren'Py 7 and 8 with the slice: both checks ok
  (the Ren'Py 7 `idle_frame(can_block, expensive)` signature).
- Host: `test_game_engine_compat` 27 tests (7 new); full suite 505 OK
  (1 skipped).
- Vita build and VPK: no warnings. Vita3K, device: not run.

Expected on the device, to be checked: big images are decoded on the preload
thread while the player reads, so they no longer stop the frames; when lines
are clicked through faster than about one big image a second, the image is
still decoded on the main thread when shown. Decoding cost itself (full-size
WebP decode, then halved) is unchanged: shrinking images ahead of time
(D-063's open question) would cut it to about a quarter.

### 7dw. Game preparation on a PC: movies and Ren'Py 7 first starts (D-073; host, twin)

The owner asked for one plug-and-play script, at the top of the repository,
that converts movies and prepares big games such as Summertime Saga so that
their first start on the Vita is short, downloading Python and FFmpeg when
they are missing. What was built:

- `prepare-games.bat` / `prepare-games.sh`, which run
  `tools/prepare_games.py`.
- `tools/renpy7_prepare.py`, which runs under Ren'Py 7.8.7's Python 2.7.
- On the Vita, `install_prepared_files` (both engines' launcher).
- The starting note, which says when a game was prepared on a PC.

What the first start of a Ren'Py 7 game costs on the Vita, from earlier
device runs:

- Echo: about 5 minutes recompiling 39 out-of-date `.rpyc` (§7cq).
- Summertime Saga 0.20: script loading 184 s plus the first screen pass 117 s
  (§7dd, §7de).

Checks, with the Ren'Py 7 PC twin (our 7.8.7 build on 64-bit Linux CPython
2.7.18) standing in for renpy.org's SDK:

- **SDK sources against ours:**
  - `diff -r` of renpy.org's `renpy-7.8.7-sdk.tar.bz2` (SHA-1 `0615dc0a...`,
    as in renpy.org's signed `checksums.txt`) against our pinned tree differs
    only in `vc_version.py` and `angle/`.
  - The SDK's standard library is `.pyo` only, so its Python runs with `-O`.
- **Read-only games:** copies of Echo 1.01 and Summertime Saga 0.20.16 with
  every file and folder made read-only (`chmod -R a-w`).
  - The first try failed because the scratch copies kept the read-only flag.
    The fix copies contents and times only.
  - Ren'Py's `compile` command recompiled every script, and 7.8.7's parser
    rejected Echo's `extras.rpy` ("the yalign keyword argument was not given
    a value"). The Vita keeps that file's `.rpyc`, because its digest
    matches. The fix uses `quit`, which recompiles only what doesn't match.
- **Echo:**
  - 10 s on the PC.
  - 39 `.rpyc` recompiled, the same 39 as on the Vita.
  - 5 cache files; init cache: 11 files.
  - 3,486 screen expressions.
  - 44 files to copy (7.8 MB).
- **Summertime Saga 0.20:**
  - 22 s on the PC, peak RSS 729 MB.
  - Init cache: 1,191 files; 91 files can be skipped.
  - 13,139 screen parses.
  - Every count matches the Vita's own first start (§7dd, §7de).
  - The start index has the same 1,282 entries as the one the twin wrote
    while playing. 69 init-cache entries hold different bytes, and each
    matches its own md5, which is what the reader checks.
- **Started from the prepared files**, on the twin, as the Vita would start
  them: a hard-linked copy of each game, `RENPY_VITA_MOVIE_CACHE` set to the
  output, and the script-size limit of a 170 MiB heap.
  - Summertime Saga: "5 cache files ... copied into the game", "1625 script
    files, 91 not read this start, 1191 from the init cache", "Loading script
    took 0.91s", "13139 parses from the cache, 0 parsed", autoplay to the main
    menu: PASS.
  - Echo: 39 compiled scripts copied in, "Loading script took 1.54s" (8.1 s
    when it compiles), PASS.
  - The read-only originals are unchanged.
- **Windows (`prepare-games.bat`)**, from a folder named with spaces and
  parentheses, with movies and scripts off:
  - It found the PC's Python 3.13 through `py -3`.
  - The three dropped folders arrived as arguments.
  - Echo was read as Ren'Py 7 (7.2.2), Summertime Saga 21.0 as Ren'Py 8
    (8.5.3.26051504), and South Scrimshaw as Ren'Py 7 (7.6.0).
- **Interactive mode** (Linux, pseudo-terminal): a quoted dropped path was
  accepted, a missing one was refused with a message, and an empty line
  started the run.
- **Host:** `tests/host/test_prepare_games.py`, 27 tests:
  - The installer's rules, under Python 3 and the host's CPython 2.7.
  - The headers.
  - A model of CPython 2.7's string, int and tuple hashes, checked against
    the host's real 64-bit `hash` for 205 screen-cache keys. The launcher's
    digest there equals the model's 32-bit value.
  - Detection, downloads refused on a wrong SHA-256, archive members kept
    inside, and movies reused.
  - The scratch copy.
  - Full suite: 532 OK (1 skipped).
- **Vita3K:** not usable. With the prepared Ren'Py 7 boot fixture
  (autostart `renpy7-request:` plus a new `folder` line), the emulator closed
  twice while `renpy7.bin` started, before Ren'Py ran. This is the
  emulator-only crash of §7co and §7cp.
- **Downloads:** pinned, and their SHA-256 recorded from downloads made here:
  - Python 3.12.10 embeddable (Windows).
  - python-build-standalone 3.12.16 (Linux, macOS; one of the four
    downloaded here and checked against GitHub's digest).
  - FFmpeg 7.1.1 essentials (Windows) and 6.0.1 static (Linux x86_64 and
    arm64; both readme files list libx264).
  - The Ren'Py 7.8.7 SDK.

**End to end with the real downloads** (Linux, owner's go-ahead to run
renpy.org's Python; empty tools folder, no system FFmpeg, both read-only
games):

- FFmpeg 6.0.1 (39.3 MB) and Ren'Py 7.8.7 (148.3 MB) downloaded and checked.
  One movie per game converted with that FFmpeg (Echo's VP9 1920x1080 splash
  to H.264 960x540, Summertime Saga's 512x336 menu movie).
- Echo: prepared in 11 s, the same counts as with the twin.
- Summertime Saga, first try: **failed** in its init code,
  `scripts/defines/common.rpy` line 1, `IndexError` in `im.Composite`.
  The game defines an empty `im.Composite((0, 0))`, which renpy.org's 7.8.7
  rejects and our `renpy7.zip` accepts through engine patch 0001 (§7cq). The
  earlier "same sources" check compared renpy.org's tree with the pinned one,
  not with the patched copy the Vita runs.
- Fix: the tool applies `runtime/renpy/python_patches_7` to its copy of
  Ren'Py (`apply_engine_patches`, in Python because Windows has no `patch`),
  from the shipped file each time. Tests: 5 new (applied once, `.pyo`
  removed, CRLF files, a removed patch restores the file, a file that does
  not fit is refused, and the result equals `renpy7-stage`'s file byte for
  byte).
- Second run, downloads reused: Echo 10 s; Summertime Saga 22 s, 1,625
  scripts, 1,191 init-cache files, 13,139 screen expressions, 5 files
  (18.4 MB). Whole run 34 s.
- **Started from that output on the twin** (fresh hard-linked copies):
  - Echo: "5 cache files and 39 compiled scripts ... copied", script 2.26 s,
    3,482 screen parses from the cache and 4 parsed (the same as with the
    twin's own output), PASS.
  - Summertime Saga: "5 cache files and 0 compiled scripts ... copied",
    "91 not read this start, 1191 from the init cache", script 1.69 s,
    "13139 parses from the cache, 0 parsed", init code 4.08 s (as with the
    twin's own output, so the `-O` bytecode cache is used), PASS.
  - The read-only originals are unchanged.

Not run:

- `prepare-games.bat` with downloads (Windows had Python; no Ren'Py 7 or
  FFmpeg download there).
- `prepare-games.sh` on macOS.
- Any device run.

Expected on the device:

- The starting note says the game was prepared on a PC.
- `log.txt` has "prepared: N cache files and M compiled scripts from the PC
  copied into the game (D-073)".
- Echo's first start is as quick as its later ones.
- Summertime Saga 0.20's first start takes about as long as its cached
  starts (§7de: about 3.5 minutes, mostly init code, which stays on the Vita).

`RenPyVita-phase65-prepare-games.vpk` (42,854,231 bytes, sha256
`58c4586c71bb667c4d11f832299cf1c031fb7ac0a0afb37b963d79b2ea7f3fd1`).

### 7dx. Options menu without the engine test and diagnostics (D-074; host, device)

- Host: `test_picker` (9 tests OK). Options > the 4th item is now Close and
  returns no action; moving further down stops at Close. The rendered
  options panel shows the four items (Rescan games, Convert movies, Images,
  Close) inside the panel.
- Vita build: no warnings.
- **Device (2026-12-06): PASS.** The owner installed this VPK and reported
  that it works on the Vita. No logs were returned; the menu change is
  checked by the owner's report only.

`RenPyVita-phase66-options.vpk` (42,854,323 bytes, sha256
`ca4faffed79a3444d103b7ae0a0d82f3bfe53ecf94dae5ca4027d530283c4777`): phase65
plus this menu change.

### 7dy. Licence texts in the VPK (D-075; host, device)

- Vita build: no warnings. The VPK has 821 files (779 before): 42 new under
  `licenses/` (39 upstream texts, `README.txt`, `LICENSE.txt`,
  `THIRD_PARTY_NOTICES.md`).
- Compared file by file with `RenPyVita-phase66-options.vpk` (§7dx, device
  PASS): nothing removed, nothing changed (`eboot.bin`, `renpy7.bin` and
  every engine file byte-identical); only the `licenses/` files are new.
- **Device (2026-12-06): PASS.** The owner installed this VPK: the app works,
  and the licence texts are present in the app's `licenses/` folder.
  No logs were returned.

`RenPyVita-phase67-licences.vpk` (43,017,587 bytes, sha256
`4e9aa8e8f1ff13041b185552746f90b3377df1c21d33a10356cb925c07130934`).

### 7dz. Release 0.1.0: VPK and source archive (D-075; host)

- ZATO (Ren'Py 8.0.3): the owner played it on the Vita and reports that it
  plays smoothly (no logs returned). README's tested-games row updated.
- Release VPK: rebuilt from this tree. Compared file by file with
  `RenPyVita-phase67-licences.vpk` (§7dy, device PASS): only
  `licenses/README.txt` (SceShaccCgExt added) and
  `licenses/THIRD_PARTY_NOTICES.md` differ; `eboot.bin`, `renpy7.bin` and
  every engine file are byte-identical. Not installed on the device
  (documentation-only difference, `docs/RELEASING.md` step 3).
  43,017,790 bytes, sha256
  `28350f7d4d3b8c86cb479a66d9a2c66cfad367f8d2804980c221d758f4111672`.
- Source archive: `tools/make_source_bundle.py` test run on the
  pre-release tree, 276,172,800 bytes: the repository, 20 upstream
  archives from `build-cpython/`, 16 vdpm packages' recipes and sources.
  All 14 downloaded vdpm sources matched their recipes' sha256sums; libpng
  and math-neon were exported from git at the recipe's tag/commit.
- Host: `test_source_bundle` (3 tests OK).

### 7ea. Game preparation kit (D-076; host, Windows `cmd.exe`)

- `RenPy-Vita-0.1.0-prepare-games.zip` built from tag `v0.1.0` (111,581
  bytes, 10 files), extracted to an empty folder outside the repository.
- Linux, from the kit: `./prepare-games.sh --yes --no-pause` on Echo
  (Ren'Py 7.2.2) and the `PrepFixture` game, downloads reused
  (`RENPY_VITA_TOOLS_DIR`): Echo's WebM splash converted (vp9 1920x1080 to
  H.264 960x540), 39 scripts compiled again, 44 files (7.7 MB) to copy;
  the fixture 4 files; whole run 14.5 s, exit 0. Output in the kit's own
  `RenPy-Vita-cache/`.
- Windows, from the kit copied to the Windows disk: `cmd.exe /c
  "prepare-games.bat --help"` found Python and ran the kit's
  `tools/prepare_games.py` (default output: the kit's `RenPy-Vita-cache`),
  exit 0. Not run on a game on Windows from the kit.
- Python's `zipfile` does not restore file modes on extraction; the zip
  records 0755 for `prepare-games.sh`. The kit's README gives
  `sh prepare-games.sh` for unzip tools that drop it.
- Host: `test_prepare_kit` (4 tests OK); all host tests 494, OK (12
  skipped).

## 8. Unverified / blocked items

| Item | Status |
|---|---|
| Vita3K boot and rendering | not run for the renderer app |
| Physical-device boot and rendering | **complete**: startup (§7l), benchmark (§7p), pools + Python-in-app (§7r/§7t) |
| Renderer benchmark numbers | **measured on device** (2026-11-18, §7p / `docs/benchmarks/renderer-baseline.md`); reproduced twice (§7r/§7t) |
| Explicit pool sizes (D-027) | **verified on device** (§7r): 93 MiB user RAM retained, zero benchmark regression |
| Python in the main app (phase 9) | **PASS on device** (§7t), all 7 steps incl. allocator |
| Phase 2/4 fusion milestone | **CLEARED on hardware** (§7t) |
| `.rpyc` container on device (phase 10) | **PASS on device** (§7w): parse, slot selection, bounded decompress, corrupt container rejected |
| Controller input on device | untested in manual mode |
| Long-session stability / memory high-water | 30-minute run not yet done; 26 s run clean |
| Suspend/resume | not tested |
| Shader compiler availability | **found on device**: `ur0:data/libshacccg.suprx` (2026-11-18, §7l) |
| Post-init memory budget | default `vglInit` starves the app (§7p); **resolved by D-027, verified §7r/§7t** |
| Python/Cython Vita cross-build | CPython 3.12.8 rebuilds (persistent path, §7i); `renpy.pydict`, `renpy.cslots` and `renpy.astsupport` cross-compile and link |
| CPython probe execution | **Vita3K PASS** (2026-11-09) and **physical Vita PASS** (2026-11-18, §7l) |
| Cython probe execution | **Vita3K PASS** (2026-11-15) and **physical Vita PASS** (2026-11-18, §7l) |
| VPK installation on hardware | **works** (2026-11-15); the 0x8010113D icon defect is fixed |
| Probe link flags | **defects found and fixed**: `-Wl,-q` (§7c) + PIC helper archives (§7i, D-024); guards verify `.sce.rel` at build time |
| `vglInit` return semantics | **defect found and fixed** (§7m): return value is "resolution clamped", not success; D-025 |
| Queued-GL-error misattribution | **defect found and fixed** (§7n): `glPixelStorei(GL_UNPACK_ALIGNMENT,…)` unsupported; drain queue before status checks |
| Remaining Ren'Py `.pyx` modules | 3 of 52 engine modules cross-built (`renpy.pydict`, `renpy.cslots`, `renpy.astsupport`); rest unverified |
| `.rpyc` loading on device | **container PASS** (§7w) and **payload PASS** (§7z): a decompressed slot unpickles into real `renpy.ast.Say`/`Menu`; no statement executed |
| Upstream `renpy` package on device | **PASS on device** (§7z): `renpy/__init__.py` runs on the Vita, reports `8.5.3.26051504+unofficial` / `script_version=5003000`; `renpy.object`, `renpy.ast` import |
| Device paths in `sys.path` | **defect found and fixed** (§7y): `site.main()` rewrote `app0:/x.zip` to `app0:/app0:/x.zip` (cwd is `app0:`); `-S` + re-assertion, verified §7z |
| Whitelisted unpickling | **PASS on device** (§7z): `renpy.*` payload loads, `os.system` payload refused |
| Startup cost of the pure-Python engine | **measured** (§7z source 8.78 s; §7aa bytecode 8.29 s): precompiled `.pyc` is used (`renpy.__file__` ends `.pyc`) but most cost is module-body execution, not compilation |
| Upstream `.rpyc` loader (phase 12) | **PASS on device** (§7ab): `renpy.script.Script.read_rpyc_data` parses both fixtures, slot 2 unpickles into `Say`/`Menu` under the whitelisted `renpy.compat.pickle.Unpickler`; hostile slot refused |
| Bounded `.rpyc` decompression | **implemented for the device path**: C reader enforces a 4 MiB cap before Python sees a slot, and rejects a 2 MiB bomb at a 1 MiB cap (host cross-check; device pending §7ac). Upstream `read_rpyc_data` itself remains uncapped, so phase 12's path must not be used on real game files |
| Real compiler output on device | fixture compiled by the pinned upstream parser, both slots checked (built, device pending §7ac) |
| `.rpa` archives on real games | reader implemented; only synthetic fixtures tested |
| Vita-side virtual filesystem | host provider only |
| Ren'Py engine integration | **synthetic fixture boots and renders on device** (§7aq); real games untested |

## Reproduce

```bash
# Host tests
PYTHONPATH=. python3 -m unittest discover -s tests/host -p 'test_*.py' -v

# Host CMake target
cmake -S . -B build-host -DCMAKE_BUILD_TYPE=Release
cmake --build build-host --target host_tests

# Vita build (requires VitaSDK + VitaGL installed)
cmake -S . -B build-vita \
  -DCMAKE_TOOLCHAIN_FILE="$VITASDK/share/vita.toolchain.cmake" \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build-vita --parallel

# Phase 4 probes (requires the CPython cross-build; see
# docs/CPYTHON_VITA_PROBE.md and tests/device/cpython_probe/build_cpython.sh)
B=$HOME/APP_DEV/Vita/build-cpython
CPYTHON_BUILD=$B/cross ./tests/device/cpython_probe/build.sh $B/probe-build

CPYTHON_BUILD=$B/cross \
RENPY_SRC=$B/renpy-src \
CYTHON=$B/cyvenv/bin/cython \
  ./tests/device/cython_probe/build.sh $B/cython-probe-build

# Pure-Python stdlib archive
$B/host-python/bin/python3.12 \
  ./tests/device/make_stdlib_zip.py \
  $B/host-python/lib/python3.12 \
  $B/python312.zip

# Installable probe VPKs
./tests/device/make_probe_vpk.sh \
  $B/probe-build/cpython_probe.self \
  RPVT00002 "RenPy-Vita CPython Probe" $B/vpk $B/python312.zip
./tests/device/make_probe_vpk.sh \
  $B/cython-probe-build/cython_probe.self \
  RPVT00003 "RenPy-Vita Cython Probe" $B/vpk $B/python312.zip
```
