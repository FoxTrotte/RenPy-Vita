# Execution strategy and fallback ladder

Owner directive (2026-11-07): the goal is to play real Ren'Py games with as
much compatibility as possible. If CPython cannot be built for Vita within
acceptable limits, the project must find another way to execute the games
rather than abandoning the runtime goal.

This document turns that directive into an ordered, measurable strategy. It
does not claim that any fallback is proven.

## What must be preserved

Compatibility is defined by observable Ren'Py behaviour, not by the choice of
interpreter. Any execution path must preserve, as far as possible:

- `.rpyc` RPYC2 loading: zlib-compressed pickled object graphs and trailing
  MD5 validation.
- Python semantics used by games: the store, `init` ordering, `exec`/`eval`,
  imports, exceptions, classes, closures and dynamic attribute access.
- Ren'Py displayables, screens, ATL, transitions and image cache behaviour.
- Save/load and rollback, which are themselves pickled Python object graphs.
- Third-party Python code shipped by games, including creator-defined
  statements, displayables and screens.
- Non-destructive handling of original game files.

A path that cannot preserve these may still be useful, but it must be labelled
as a **reduced-compatibility** mode and must not be reported as full support.

## Why the execution model dominates

Ren'Py is not a data format with a small interpreter. It is a Python
application whose scripts compile to Python object graphs. The hardest part of
a Vita port is therefore not drawing sprites; it is executing the exact Python
semantics that the engine and games depend on.

## Binary and data boundary

Published Windows games contain two different kinds of files:

| Kind | Examples | Vita treatment |
|---|---|---|
| Portable game payload | `game/**.rpyc`, `game/**.rpa`, images, audio, fonts | Read and execute with the Vita runtime. |
| Windows platform layer | `renpy.exe`, `*.dll`, `lib/**.pyd` | Ignore; replace with the Vita-native runtime. |
| Game-specific native code | a custom `.pyd`/`.dll` under `game/` or `lib/` | Cannot run on Vita; recompile from source if available, otherwise report unsupported. |
| Android platform layer | APK `.so` files, APK container | Deferred; not part of the Windows target. |

Key points:

- `.rpyc` is **not** a Windows executable. It is Ren'Py's compiled-script
  format: an RPYC2 header, zlib-compressed pickle slots and a trailing MD5.
  It is platform-independent and is the format the runtime must load.
- The Windows `.exe`/DLLs are the engine and its libraries, not the game.
  Rewriting or emulating them is not the plan. The Vita app supplies its own
  engine/platform layer and consumes the portable payload.
- A game that relies on a custom native extension is only supported if that
  extension can be rebuilt for Vita from available source. Without source, the
  affected feature is unsupported.
- The host inventory tool reads PE/ELF headers only to classify binaries and
  flag game-specific native code. It never loads or executes them.

This boundary is what makes "already published games" tractable: we do not
need the original Windows engine, only its game data and compatible Ren'Py
semantics.

## Primary path: port CPython 3.12

Status: **probe complete (link and host execution); device execution
unverified.** CPython 3.12.8 cross-builds with the VitaSDK toolchain, links
statically (6.5 MiB text+data+bss) and an embedding probe packages to a
bootable `.self`. One real Ren'Py Cython module (`renpy.pydict`) also
cross-compiles, links and passes a host import test. Nothing has been executed
on hardware or an emulator. See `docs/CPYTHON_VITA_PROBE.md`.

Why first: it is the only path that natively satisfies Ren'Py's pickles,
Cython-generated C extensions and Python 3.12 semantics.

Known work items:

- CPython assumes a POSIX-like platform. VitaSDK provides newlib and selected
  POSIX shims, not a full Linux userland. Expect work for filesystem, time,
  threading, locale, environment, process and dynamic-loading assumptions.
- Build statically (`--disable-shared`), freeze the standard library, and
  compile only required modules.
- Disable or stub modules that make no sense on Vita (subprocess, socket,
  ctypes, multiprocessing) unless a game requires them.
- Port or replace `zlib`, `hashlib`, `struct`, `math`, `time`, `random`,
  `_thread`, `_io` and filesystem modules.
- Build Ren'Py's Cython/C extensions against the Vita Python ABI.
- Port SDL2, FreeType, HarfBuzz, FriBidi and the required FFmpeg surface, or
  provide deliberate shims.

## Fallback ladder

Evaluate in order. Do not skip a step without a recorded failure from the
previous one.

### A. Reduced CPython build

Preserve CPython semantics, reduce footprint:

- static interpreter, no shared modules;
- frozen stdlib and `.pyc`-only modules;
- remove unused encodings, test modules, `ensurepip`, `venv`, `distutils`,
  `tkinter`, `curses`, `idlelib`, `lib2to3`;
- lazy imports for optional engine paths;
- measure `.text/.data/.bss`, heap after `Py_Initialize`, import time and
  peak memory.

This is still the primary path; it is a build configuration, not a different
interpreter.

### B. CPython + host-side precompilation

Keep CPython, move work to the host:

- precompile Ren'Py Python modules and game `.py` files to `.pyc`;
- freeze engine modules into the binary;
- pre-validate `.rpyc` and `.rpa` on the host where possible;
- ship a precomputed asset manifest/cache.

This can reduce startup time, compiler footprint and first-scene latency, but
it does not remove the need for a Python bytecode interpreter. It is a
performance/size optimisation, not an escape from CPython.

### C. CPython-compatible alternative interpreter

Only if CPython cannot be built at all. Candidates include interpreters such as
RustPython, which implement Python semantics in a language that can be
cross-compiled to ARM. This is an **evaluation**, not a recommendation.

Major risks:

- CPython C-extension ABI is not available. Ren'Py's Cython modules would need
  native reimplementation or replacement.
- Exact Python 3.12 semantics, pickles, `exec`/`eval`, metaclasses, descriptors
  and exception behaviour may differ.
- Performance and memory are unknown on Vita.

Decision gate: can it load a real `.rpyc`, import a representative set of
Ren'Py modules and run a minimal init/label without source changes?

### D. Hybrid AOT + interpreter

Translate selected engine modules to C ahead of time, keep an interpreter for
game-supplied dynamic code. This may reduce interpreter pressure, but Ren'Py's
dynamic screens, `exec`, pickles and creator Python make whole-program AOT
unrealistic. Treat as an optimisation inside A or B, not a replacement.

### E. Custom Ren'Py-compatible VM

Last resort. A custom VM could execute a defined subset of `.rpyc`/script
semantics without CPython. It would necessarily cap compatibility:

- pickled engine objects would need a compatibility loader;
- Python store semantics, screens and rollback would be reimplemented;
- third-party Python and C extensions would be unsupported or require shims.

If this path is chosen, it must be presented as **reduced compatibility**, with
a per-feature matrix and no claim that arbitrary released games work.

### F. Stop the runtime port

If A–E all fail and the owner agrees, keep the project as an asset/renderer
toolkit. Do not silently pretend this is a runtime.

## Decision triggers

| Trigger | Next action |
|---|---|
| CPython configures and builds for Vita | Continue to A/B; measure size, startup and memory. |
| CPython builds but exceeds memory/size budget after A/B | Evaluate C, and reduce engine scope explicitly. |
| CPython cannot build due to platform assumptions | Document exact failures; evaluate C. |
| C cannot run Ren'Py Cython modules or `.rpyc` | Evaluate D; if insufficient, ask owner about E/F. |
| Any path cannot preserve save/rollback or screens | Label it reduced compatibility; do not claim parity. |

No fallback is adopted silently. Each switch is recorded in
`docs/DECISIONS.md` and `docs/TEST_REPORT.md` with the failure that triggered
it.

## Phase 4 experiment (next smallest task)

Work in a disposable directory outside the project tree. Do not modify the
Vita app until results are recorded.

1. Cross-configure CPython 3.12 for `arm-vita-eabi` with a minimal static
   build. Capture every configure error.
2. If it configures, build and record `.text/.data/.bss` and final binary size.
3. Run the smallest possible Vita program that:
   - calls `Py_Initialize`;
   - executes a Python script;
   - imports one native extension;
   - allocates and frees memory;
   - calls a VitaSDK function;
   - shuts down cleanly.
4. Measure startup time, free memory before/after and peak allocation.
5. Repeat with one real Ren'Py Cython module (start with a small one such as
   `renpy.pydict` or `renpy.display.matrix`).
6. Probe SDL2 availability and the exact calls Ren'Py needs.
7. Attempt to import a minimal Ren'Py module subset and run an `init` block.

## Provisional acceptance criteria

These are planning thresholds, not measured Vita facts. Adjust only with
recorded measurements and owner agreement.

- The interpreter plus required engine modules must leave enough memory for a
  960x544 RGBA scene, decoded image cache and audio buffers, with a safety
  reserve.
- Startup to first script execution should be short enough for a handheld
  experience; record the actual number before setting a hard limit.
- No required game feature may depend on a host-only call.
- A real `.rpyc` fixture must load and execute, not merely parse.

## What "execute differently" must not mean

- Running a small script subset and calling it Ren'Py compatibility.
- Rewriting game files or silently changing their semantics.
- Fetching or executing arbitrary code from a game package without bounds and
  path checks.
- Requiring a network service or a desktop companion at runtime.
- Hiding fallback limitations in release notes.

## Current status (2026-11-10)

| Step | Status |
|---|---|
| 1. Cross-configure CPython | done (documented workaround triplet) |
| 2. Build and record sizes | done; reproducible byte-for-byte |
| 3. Run the probe on Vita | **Vita3K PASS (2026-11-09)**; hardware still not run |
| 4. Measure startup and memory | not measured; the probe currently reports PASS/FAIL only |
| 5. One real Ren'Py Cython module | `renpy.pydict` generated, cross-compiled warning-free and linked. **Vita3K PASS (2026-11-15)**: inittab registration, import and `DictItems`/`find_changes` with the expected store delta. Hardware not run. |
| 6. SDL2 availability probe | not started |
| 7. Minimal Ren'Py subset and `init` block | not started |

The renderer spike and asset inventory tool are independent deliverables, not
evidence for any execution path. CPython has run under Vita3K; nothing in this
project has run on physical Vita hardware.
