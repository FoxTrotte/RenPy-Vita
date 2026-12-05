# CPython 3.12 embedding probe (Vita)

Feasibility spike for Phase 4. It answers one question: **can a VitaSDK
program link CPython 3.12.8, reach a bootable `.self`, and run it?**

**Vita3K 0.2.1: PASS** (2026-11-09, stock settings). It has not been run on
physical hardware.

## What it does

1. Calls VitaSDK functions (`sceKernelGetProcessTimeWide`,
   `sceKernelGetSystemTimeWide`, `sceIoOpen`/`sceIoWrite`).
2. Initialises CPython with `Py_InitializeFromConfig` and an explicit
   `module_search_paths` pointing at the on-device stdlib.
3. Runs Python source and reads a `str` back via `PyRun_String`.
4. Imports statically built C extensions (`zlib`, `_struct`).
5. Allocates and frees 8 MiB with `PyMem_RawMalloc`/`PyMem_RawFree`.
6. Calls `Py_FinalizeEx` and writes a `PASS`/`FAIL` line to
   `ux0:data/RenPy-Vita/cpython-probe.log`.

## Build

Requires the CPython cross-build from `docs/CPYTHON_VITA_PROBE.md`.

```bash
export VITASDK=/usr/local/vitasdk
export CPYTHON_BUILD=/tmp/opencode/cpython-probe/build-vita
./build.sh /tmp/opencode/cpython-probe/probe-build
```

The script compiles `probe.c`, links `libpython3.12.a` plus the helper
archives (`libmpdec.a`, `libHacl_Hash_SHA2.a`, `libexpat.a`) and the static
module libraries (`-lz -lbz2 -llzma -lm -lpthread`), then runs
`vita-elf-create -s` and `vita-make-fself -c`.

## Measured result (cross-build only)

| Artifact | Size |
|---|---:|
| ELF text | 5,583,800 B (5.3 MiB) |
| ELF data | 944,006 B (922 KiB) |
| ELF bss | 297,744 B (291 KiB) |
| In-memory image (text+data+bss) | 6,825,550 B (6.5 MiB) |
| Compressed SELF | 2,871,280 B |

The static image is ~6.5 MiB. Runtime heap, the stdlib and the game itself are
additional and unmeasured.

## Package

```bash
./tests/device/make_probe_vpk.sh \
  /tmp/opencode/cpython-probe-build/cpython_probe.self \
  RPVT00002 "RenPy-Vita CPython Probe" \
  /tmp/opencode/vpk /tmp/opencode/python312.zip
```

The VPK bundles `python312.zip` next to `eboot.bin`, so the installed app finds
the stdlib at `app0:/python312.zip` without a manual copy. The probe still
accepts `ux0:data/RenPy-Vita/python312.zip` and a loose
`ux0:data/RenPy-Vita/python3.12/` directory.

## Device run

See `docs/DEVICE_TEST_RUNBOOK.md`. In short:

1. Install `cpython_probe.vpk` (Vita3K or VitaShell).
2. Launch it and read `ux0:data/RenPy-Vita/cpython-probe.log`.
3. Report the full log and the emulator/console model and firmware.

The log distinguishes:

- `[WARN] no stdlib found` — the interpreter image is fine but the pure-Python
  stdlib is absent; init will fail.
- `[FAIL] Py_InitializeFromConfig: ...` — record the exact message. This is the
  most likely first hardware failure and the most valuable result.
