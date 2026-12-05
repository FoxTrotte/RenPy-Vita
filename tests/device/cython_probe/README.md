# Ren'Py Cython module probe

Status: **PASS on Vita3K (2026-11-15).** Cython generation, host execution,
Vita cross-compile/link and Vita3K import + checks are verified. The first
Vita3K run failed because of a probe-driver bug, which is fixed and recorded
below. No hardware run.

This probe extends `tests/device/cpython_probe/` by taking one real Ren'Py
Cython module from the pinned source tree and putting it through the whole
toolchain:

1. Cython generates C from `renpy/pydict.pyx`.
2. The generated C is compiled for the host and imported by Python 3.12, so
   the module's API is exercised on a machine where we can see the result.
3. The same C is cross-compiled with `arm-vita-eabi-gcc` against the Vita
   CPython headers and linked into a Vita ELF with `libpython3.12.a`.
4. `renpy` and `renpy.pydict` are registered with
   `PyImport_AppendInittab`, the mechanism the runtime will use for its
   statically linked engine modules.
5. `vita-elf-create` and `vita-make-fself` package a bootable `.self`.

Step 2 is a real execution, but it is **not** a Vita result. On Vita3K the
module imported successfully; the checks after the import failed because of a
probe bug, not a Ren'Py or Vita problem (see `docs/TEST_REPORT.md` §6b).

## Why `renpy.pydict`

`renpy/python.py` uses `DictItems`/`find_changes` to compute store deltas for
rollback and save data. The module is small (183 lines), depends only on
CPython's dict API and libc, and has a behaviour we can assert:

- changed keys keep their **old** value (that is the rollback data);
- removed and added keys map to the caller's `deleted` sentinel.

`DictItems` also exercises object allocation, `PyDict_Next`, reference
counting, `__dealloc__`, `calloc`/`free` and a recursive sort — a useful
sample of what Ren'Py's other Cython modules need.

## Prerequisites

| Item | Value |
|---|---|
| CPython cross-build | see `docs/CPYTHON_VITA_PROBE.md` |
| Ren'Py source | pinned commit in `docs/UPSTREAM_BASELINE.md` |
| Cython | any Cython 3.x that compiles the pinned `.pyx`; the spike used 3.3.1 |
| VitaSDK | 2026.08.1-1, `VITASDK` set |

## Build

```bash
CPYTHON_BUILD=/tmp/opencode/cpython-probe/build-vita \
RENPY_SRC=/tmp/opencode/renpy-src/renpy-<commit> \
CYTHON=/tmp/opencode/cyvenv/bin/cython \
  ./build.sh /tmp/opencode/cython-probe-build
```

`PYTHON_SRC` defaults to `$CPYTHON_BUILD/../Python-3.12.8`; set it if the
CPython source tree lives elsewhere.

Host check:

```bash
RENPY_SRC=/tmp/opencode/renpy-src/renpy-<commit> \
HOST_PYTHON=/tmp/opencode/cpython-probe/host-python/bin/python3.12 \
CYTHON=/tmp/opencode/cyvenv/bin/cython \
  ./host_check.sh /tmp/opencode/cython-host-build
```

Host run of the **exact probe driver** (same `probe.c`, with
`-DRENPY_VITA_PROBE_HOST` and `host_stubs.c`):

```bash
RENPY_SRC=/tmp/opencode/renpy-src/renpy-<commit> \
HOST_PYTHON=/tmp/opencode/cpython-probe/host-python/bin/python3.12 \
CYTHON=/tmp/opencode/cyvenv/bin/cython \
  ./host_probe.sh /tmp/opencode/cython-host-probe
```

`host_probe.sh` is the check that would have caught the first device failure:
it runs the same `PyRun_String` calls against a static host `libpython3.12.a`.

## Results (2026-11-10)

Host driver run:

```text
=== RenPy-Vita Cython module probe ===
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov 10 2026, 08:57:02) [GCC 15.2.0]
[ OK ] imported renpy.pydict
[INFO] (old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})
[ OK ] renpy.pydict DictItems/find_changes
=== RESULT: PASS ===
```

The simpler `host_check.sh` (plain Python script, no driver) prints:

```text
HOST_IMPORT_OK {'beta': 2, 'gamma': 3, 'delta': 'DELETED'}
```

Vita3K (v0.2.1 4278-295d4abf, stock settings, 2026-11-09), old build:

```text
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] Py_InitializeFromConfig, Python 3.12.8 ...
[ OK ] imported renpy.pydict
[FAIL] running pydict checks failed
=== RESULT: FAIL ===
```

The import worked; the checks failed because the driver used `Py_eval_input`
for statements. The fix is in this directory and the host driver now passes.

Fixed build, Vita3K (2026-11-15) — **PASS**:

```text
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov 10 2026, 09:00:24) [GCC 15.2.0]
[ OK ] imported renpy.pydict
[INFO] (old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})
[ OK ] renpy.pydict DictItems/find_changes
=== RESULT: PASS ===
```

Hardware execution is still unverified.

Vita cross-build (warning-free):

| Artifact | Size |
|---|---:|
| generated `pydict.c` | 423 KiB |
| `pydict.o` (ARM) | 53 KiB |
| ELF text / data / bss | 5,610,240 / 945,166 / 298,128 B |
| in-memory image (`dec`) | 6,853,534 B (6.54 MiB) |
| compressed SELF | 2,886,291 B |

Compared with the plain CPython probe (6,824,390 B), the module adds about
28 KiB to the image. That is one small module; Ren'Py has 55 `.pyx` files.

## Package

```bash
./tests/device/make_probe_vpk.sh \
  /tmp/opencode/cython-probe-build/cython_probe.self \
  RPVT00003 "RenPy-Vita Cython Probe" \
  /tmp/opencode/vpk /tmp/opencode/python312.zip
```

The VPK bundles `python312.zip`, so the installed app finds the stdlib at
`app0:/python312.zip`. The probe also accepts
`ux0:data/RenPy-Vita/python312.zip` and a loose
`ux0:data/RenPy-Vita/python3.12/` directory.

## Running on a device

See `docs/DEVICE_TEST_RUNBOOK.md`. Install `cython_probe.vpk` (Vita3K or
VitaShell), launch it, and read `ux0:data/RenPy-Vita/cython-probe.log`. The
expected result is `=== RESULT: PASS ===` plus an `[INFO]` line with the
observed store delta. A failure now logs the Python exception type, message
and traceback.
