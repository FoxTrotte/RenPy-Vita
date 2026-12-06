# Architecture decision log

## D-001 — Reuse upstream Ren'Py rather than invent a language clone

**Status:** Accepted as project direction; feasibility still needs proof.

Reason: released games may contain `.rpyc` bytecode, Python code, screens, displayables, saves and engine-specific behaviour. A small parser for visible script statements would not provide broad Ren'Py compatibility.

## D-002 — VitaGL is the initial graphics backend

**Status:** Accepted for prototype only.

Reason: it offers an OpenGL subset translated to SceGxm, which is a useful starting point for porting renderer concepts. The renderer remains abstracted so direct SceGxm can be considered later. Actual feature compatibility must be measured.

## D-003 — No global JPEG-50 conversion

**Status:** Accepted.

Reason: JPEG does not preserve alpha; lossy recompression can damage UI, sprites, text and gradients; and compressed file size does not determine decoded RGBA texture memory. Use a content-aware, configurable, non-destructive cache.

## D-004 — Preserve unknown/high-resolution asset usage

**Status:** Accepted.

Reason: assets may be zoomed, panned, cropped, used as shader inputs, oversampled, or serve as maps/panoramas. The default for unknown usage is preserve rather than degrade compatibility.

## D-005 — Prove Python/Cython portability before runtime integration

**Status:** Accepted as a required gate.

Reason: upstream Ren'Py contains Cython and C extensions and current mainline desktop dependencies. The Vita toolchain does not make those modules automatically portable.

## D-006 — No experimental VitaGL texture swapping as the only memory strategy

**Status:** Accepted.

Reason: upstream documents `HAVE_TEXTURE_CACHE=1` as experimental. Implement and measure application-level decoded-surface/GPU texture cache management independently.

## D-007 — Pin Ren'Py 8.5.3.26051504 for the first audit

**Status:** Accepted.

Reason: it is a stable `fix` release with a source tag, a Python 3.12
requirement and a matching documentation family. Do not silently track
`master`.

## D-008 — Use straight-alpha blending in the renderer spike

**Status:** Accepted for the spike only.

Reason: the first goal is to prove decode, upload and compositing. Ren'Py uses
premultiplied alpha (`GL_ONE, GL_ONE_MINUS_SRC_ALPHA`), so a future
Ren'Py-compatible renderer must add premultiplied mode and validate edge
pixels. The renderer enum reserves the mode but does not yet implement it.

## D-009 — Fixed-function OpenGL for the spike; no custom shaders yet

**Status:** Accepted for the spike only.

Reason: it reduces the number of unproven VitaGL features in the first
milestone. Shader compilation, FBOs and multiple texture units remain gated
on physical-hardware capability tests.

## D-010 — `stb_image` for PNG/JPEG decode in the spike

**Status:** Accepted for the spike only.

Reason: it is small, vendored and easy to cross-build. It is not a claim of
Ren'Py format parity. WebP, AVIF, SVG and animated formats need separate,
tested decoders or upstream SDL2_image integration.

## D-011 — Host inventory is report-only; no conversion

**Status:** Accepted.

Reason: the first asset milestone must prove metadata parsing, cache-key
determinism and safe path handling before any lossy or resizing behaviour is
enabled. The manifest records `action: preserve` for every entry.

## D-012 — Do not auto-select the Vita toolchain in CMake

**Status:** Accepted.

Reason: auto-setting `CMAKE_TOOLCHAIN_FILE` from `$VITASDK` made a plain host
configure silently become a cross-build. The Vita build must pass the
toolchain file explicitly, as documented in `README.md`.

## D-013 — Host tests are Python-only and runnable without VitaSDK

**Status:** Accepted.

Reason: metadata, cache keys and CLI behaviour are pure host logic. Keeping
them independent of VitaSDK makes them runnable in CI and on any developer
machine. The CMake `host_tests` target only invokes Python.

## D-014 — Compatibility-first execution policy

**Status:** Accepted (owner directive, 2026-11-07).

Reason: the goal is to play real Ren'Py games with as much compatibility as
possible. CPython 3.12 remains the primary execution path because it is the
only path that natively preserves Ren'Py's pickles, Cython extensions and
Python semantics. If it cannot be built within acceptable limits, follow the
ordered fallback ladder in `docs/EXECUTION_STRATEGY.md` rather than abandoning
the runtime goal or silently substituting a reduced VM.

A custom Ren'Py-compatible VM is a last-resort option and must be labelled as
reduced compatibility. Every switch of execution path must record the failure
that triggered it, the measured constraints, and the compatibility lost.

## D-015 — Target Windows Ren'Py builds as the primary game corpus

**Status:** Accepted (owner decision, 2026-11-07).

Reason: Windows builds are the widest distribution format for Ren'Py games and
use the canonical `game/` + `renpy/` + `lib/` layout documented by upstream.
The Vita runtime replaces the platform layer, so the Windows `.exe`, DLLs and
`.pyd` extensions are **not executed or loaded**; only the game data, scripts
and Ren'Py semantics are used. Windows builds are therefore the primary
compatibility corpus.

Scope:

- accept an extracted Windows build folder containing `game/`, `renpy/`,
  `lib/` and a launcher `.exe`;
- do not execute or load Windows binaries;
- do not claim installer extraction (Inno Setup, NSIS, etc.) in the first
  milestone; the user supplies an extracted folder;
- the host inventory tool detects and reports the layout and offers
  `--require-windows-layout` for scripts;
- Android APK/ZIP input is deferred, not rejected. It can be added later as
  another provider behind the same virtual filesystem.

Compatibility is still defined by game data and Ren'Py version, not by the
host platform binary. A Windows build that depends on a native `.pyd` extension
still requires a Vita rebuild of that extension; the Windows binary is not
usable.

## D-016 — Replace the Windows engine; do not emulate or rewrite PE binaries

**Status:** Accepted.

Reason: published Windows Ren'Py builds contain x86/x64 PE executables, DLLs
and `.pyd` modules. The Vita is ARM and uses VitaSDK, so those binaries cannot
be loaded or executed. Binary translation or emulation of the full Python +
SDL2 + OpenGL stack is impractical for performance, size and legal reasons.
The portable payload is `game/` (`.rpyc`, `.rpa`, assets) plus the game's
Ren'Py version and Python-level engine modules.

Policy:

- ignore `renpy.exe`, Windows DLLs and engine `.pyd` modules; provide a
  Vita-native runtime instead;
- load `.rpyc` and `.rpa` directly using the selected upstream formats;
- inventory native binaries read-only and flag game-specific native code;
- a game-specific `.pyd`/`.so` requires a Vita rebuild from source; without
  source, that feature is unsupported and must be reported honestly;
- never ship, load or require Windows binaries at runtime.

`.rpyc` is **not** a Windows PE binary. It is Ren'Py's platform-independent
compiled-script format (RPYC2 header, zlib-compressed pickle slots). Reading it
is expected and does not require rewriting Windows executables.

## D-017 — Inspect `.rpyc` pickles statically; never unpickle untrusted data

**Status:** Accepted.

Reason: a `.rpyc` payload is a Python pickle. Calling `pickle.load` on game
data executes `GLOBAL`/`REDUCE`/`NEWOBJ` opcodes and can run arbitrary code.
Game packages are untrusted input.

Policy:

- the host tool parses the container and walks the pickle opcode stream with
  `pickletools.genops`;
- plain scalars and containers are reconstructed; class references become an
  inert `Opaque` and constructor calls become an inert `PickleObject` that
  keeps arguments, `BUILD` state and appended items without importing or
  calling anything (`--tree` prints the result);
- nothing is imported, instantiated or called;
- decompressed size, opcode count, stack depth and container sizes are bounded;
- the runtime may only unpickle through an explicit, audited loader that
  restricts `find_class` to the Ren'Py class set and runs in a constrained
  context. That loader does not exist yet; the inert reconstruction above is
  the host-side foundation it will build on.

The same rule applies to the `.rpa` archive index, which is also a pickle.
`tools/rpa` uses the same `reconstruct_pickle` walker, so archive inspection
is equally non-executing.

This gives us real format validation and compatibility metadata without
creating a code-execution path from a downloaded game.

## D-018 — Carry minimal, documented CPython patches for the Vita port

**Status:** Accepted (probe stage).

Reason: CPython 3.12.8 targets POSIX platforms with a fuller libc than
VitaSDK/newlib. The cross-build currently needs a small set of platform
patches.

Policy:

- keep patches minimal, upstream-shaped and stored in
  `third_party/patches/`;
- record the exact configure/make command in `docs/CPYTHON_VITA_PROBE.md`;
- do not claim a supported CPython target: the configure triplet
  `arm-linux-gnueabihf` is a diagnostic workaround, not a Vita target;
- modules that cannot work on Vita (process execution, symlinks, multiprocessing,
  BSD sockets with the current newlib headers) are disabled explicitly, not
  silently dropped;
- every disabled module and missing feature is listed in the probe document.

## D-019 — Link Ren'Py Cython modules statically and register them in the inittab

**Status:** Accepted (probe stage).

Reason: the Vita build disables shared objects (`--disable-shared`) and
extension `.so` links hit `dangerous relocation` errors. Ren'Py's engine
modules are Cython extensions; the runtime still has to import them.

Policy:

- generate C from the pinned `.pyx` sources with Cython, using Ren'Py's own
  flags (`-X profile=False -X embedsignature=True
  -X embedsignature.format=python`);
- cross-compile that C with `arm-vita-eabi-gcc -DSSIZE_MAX=2147483647`
  against the Vita CPython headers;
- link the objects into the application together with `libpython3.12.a`;
- register each module with `PyImport_AppendInittab` before
  `Py_InitializeFromConfig`, using its real dotted name (`renpy.pydict`);
- a host build of the same generated C must import and exercise the module,
  so a device failure can be attributed to the Vita runtime rather than to
  bad Cython output;
- do not treat a successful link as a successful import.

The probe in `tests/device/cython_probe/` validates this for `renpy.pydict`.
It does not establish that all 55 modules compile or fit.

## D-020 — Device probe drivers must also run on the host from the same source

**Status:** Accepted.

Reason: the first Vita3K run of the Cython probe imported `renpy.pydict`
successfully and then failed its own checks because the driver used
`PyRun_String(..., Py_eval_input, ...)` on a block of statements. The
existing host check ran a different code path (a normal Python script), so
the defect could not be reproduced where it was readable. A probe failure
must be attributable to the device runtime, not to the probe.

Policy:

- every device probe keeps its driver logic in one source file that compiles
  for both targets;
- the host build defines `RENPY_VITA_PROBE_HOST` and uses `host_stubs.c` for
  the VitaSDK calls, and links the same generated extension C and a static
  `libpython3.12.a`;
- the host run must pass before a device failure is treated as a Vita issue;
- probes must log Python exception type/message and a best-effort traceback
  to their own log file, because `sys.stderr` is not reliably captured on the
  device;
- a host PASS never substitutes for a device run, and the two are reported
  separately.

## D-021 — LiveArea artwork must be 8-bit indexed PNG

**Status:** Accepted.

Reason: the first hardware install of both probe VPKs failed in VitaShell with
`0x8010113D`. The cause was `sce_sys/icon0.png` being a 32-bit truecolour
RGBA PNG. The Vita system installer requires LiveArea images to be 8-bit
indexed (palette) PNGs, non-interlaced and within Sony's size limits. Vita3K
does not enforce this, so emulator-only testing cannot catch it.

Policy:

- every VPK ships `sce_sys/icon0.png` as a 128×128, 8-bit indexed,
  non-interlaced PNG;
- icons are produced by `tools/vita_icon.py`, which builds an exact palette
  and refuses images with more than 256 colours instead of quantizing them
  silently;
- `tests/host/test_vita_icon.py` asserts the committed icon stays compliant,
  and the conversion is pixel-exact;
- emulator results never substitute for an install test on hardware, because
  the emulator does not validate packaging metadata the console enforces.

## D-022 — Bisect hardware start-up faults with stage probes, not by rebuilding large components

**Date:** 2026-11-15
**Status:** Accepted.

Reason: both Phase 4 probes install and launch on a physical Vita, then die
with a prefetch abort (`0x30003`) before `main()` — before any probe log can be
opened. Vita3K runs the same binaries correctly. Rebuilding CPython (hours) to
add logging inside the engine would be the slowest possible first move, and it
would still be unclear whether the fault is in our packaging, the C runtime
start-up, or the CPython image.

Policy:

- hardware faults that occur before the program's own logging exists are
  bisected with a dedicated stage probe that writes one line per stage using
  only `sceIo*` syscalls (no stdio, no malloc), so it can report from inside
  the first C constructor;
- the stage probe is built in at least two shapes: a small control image and
  one padded to the failing image's size/segment layout, so "our image is too
  big / badly laid out" is separated from "something a large library links in";
- packaging is matched to the failing artefact (`vita-elf-create` flags,
  `vita-make-fself -s`, authid) so a probe failure cannot be blamed on a
  packaging difference, and the control is the known-good app where one exists;
- `MODULE_INFO` per-segment `start` fields in a Vita core dump are **not** load
  addresses; use the thread stack's return addresses to establish the runtime
  base instead;
- `vita-elf-create -s` strips section headers only and does not drop
  `.sce.rel`; do not suspect relocation loss from `-s` without re-checking;
- emulator results never substitute for a hardware stage log.

## D-023 — Link with the official VitaSDK flags, and repack a SELF instead of rebuilding for a flag-only change

**Date:** 2026-11-15
**Status:** Accepted.

Reason: the renderer app runs on hardware while both Phase 4 probes die before
`main()`. The only structural difference found is the link line. The renderer
is built by CMake, and `$VITASDK/share/vita.toolchain.cmake` adds `-Wl,-q`
(`--emit-relocs`) and `-Wl,-z,nocopyreloc` to every link. The probe scripts call
`arm-vita-eabi-gcc` by hand and pass neither, so their relocation table has 138
entries where the renderer has 23,898. A Vita module is an `ET_SCE_RELEXEC`
image that the kernel relocates at load time; without relocation records the
absolute addresses baked into `movw`/`movt` pairs cannot be fixed, and the first
absolute read in C start-up (`__init_array_start`) yields garbage that is then
called. That matches the crash exactly: prefetch abort, `PC == R3`, `LR` inside
`.rodata`, `0xE0` bytes of stack, before `main()`.

Policy:

- every Vita link goes through the official toolchain file, or passes
  `-Wl,-q -Wl,-z,nocopyreloc` explicitly. A hand-written `arm-vita-eabi-gcc`
  command line is a defect waiting to happen; check `.sce.rel` size when a build
  behaves differently from a CMake build;
- a hand-written link script must assert the relocation table, not merely pass
  the flags. `tests/device/{cpython,cython}_probe/build.sh` fail the build if
  `.sce.rel` is under 12,000 bytes, so the defect cannot come back unnoticed;
- `-Wl,-q` is not optional and must not be dropped to shrink the image;
- when only `vita-make-fself` flags change (authid, `-na`, compression,
  memory budget), do **not** rebuild the program. A SELF keeps the program
  headers and segment bytes, so `tools/vita_self.py` rebuilds a VELF that
  `vita-make-fself` accepts, and `tests/device/repack_self.sh` re-packages it.
  Rebuild only when code, relocations or section layout change;
- a repacked SELF must be validated before use: segments, module info and
  `.sce.rel` byte-identical to the input, with only `elf_filesize`, the
  control-info size copies and `dbg_fingerprint` (module-info `+0x34`)
  differing;
- `-na` (disable ASLR) is a diagnostic, not a fix: it hides missing
  relocations by pinning the image to its link address. Do not ship it as a
  substitute for a correct link;
- emulator results never substitute for a hardware run of the repacked binary.

## D-024 — libmpdec/libexpat must be built non-PIC for the Vita; never run `vita-elf-create -s` before the relocation guard

Date: 2026-11-17. Scope: CPython cross-build and any hand-written probe link.

Adding `-Wl,-q` to the probe link (D-023) exposed a second defect in the same
builds:

1. CPython builds `Modules/_decimal/libmpdec/libmpdec.a` and
   `Modules/expat/libexpat.a` with `$(CCSHARED)` = `-fPIC`. PIC code on ARM
   addresses external symbols through the GOT, which produces
   `R_ARM_BASE_PREL` (25) and `R_ARM_GOT_BREL` (26) relocations. The static
   linker resolves them, but `-Wl,-q` keeps them in the final ELF, and
   `vita-elf-create` cannot translate them: `Invalid relocation type 25!`.
   The renderer never hits this because it does not link those archives;
   its ELF contains only types `vita-elf-create` supports
   (0, 2, 10, 30, 38, 41, 42, 47, 48).
2. The probe scripts called `vita-elf-create -s`. That `-s` strips the VELF's
   section headers, which the build-time relocation guard reads
   (`arm-vita-eabi-readelf -S`). The guard therefore reported "no .sce.rel"
   for a build that had one. The stage-probe script and the CMake renderer
   path call `vita-elf-create` without `-s`, which is the proven-good form.

Resolution:

- `tests/device/cpython_probe/build_cpython.sh` strips `$(CCSHARED)` from the
  two archive targets after `configure` and verifies with
  `check_no_got_relocs.sh` (fails the build if types 25/26 appear).
  Nothing shares these archives at runtime, so PIC is pure cost — removing it
  also removes a GOT indirection from every decimal/expat call on the Vita.
- The probe scripts run `vita-elf-create` without `-s`.
- Policy: if a future archive produces GOT-based relocations, build it
  non-PIC too. Do not teach the pipeline to rewrite relocation types; that
  would mask real incompatibilities between GCC and `vita-elf-create`.
- The host driver check (D-020) needs `HOST_PYTHON_BUILD` pointing at the
  CPython build tree when `HOST_PYTHON` is a `--disable-shared` build: the
  helper archives are not installed with the interpreter, and a static
  `libpython3.12.a` also needs `-lz -lbz2 -llzma -lcrypt` (added conditionally
  by `host_probe.sh`).

## D-025 — Never treat an undocumented library return value as success; verify by observable effect

Date: 2026-11-18. Scope: renderer and all third-party library calls.

The 2026-11-18 device run confirmed both Phase 4 probes PASS, and also caught
the diagnostics app "failing" at `vglInit` after VitaGL had demonstrably
started (the splash screen draws only after GXM init, memory pools, context,
render target and shader patcher all complete). Reading the pinned VitaGL
source: `vglInit` returns `res_fallback` — true only when the requested
resolution was clamped — not a success flag, and its header documents no
return semantics. Our `if (!vglInit(...))` read every normal startup as
failure, put up the error screen, and the app sat there until the owner closed
it manually. On every machine except one needing no clamp, this check fails a
successful init.

Policies:

- For third-party calls whose return semantics are not documented in the
  pinned headers, read the pinned source before testing the value. If a return
  value is ambiguous, log it verbatim and verify success by an observable
  effect instead (here: a proof frame that clears and swaps).
- Never convert a possibly-benign status flag into a hard failure. Log and
  continue when the effect can be checked directly.
- Graf Zahl rule of record: the renderer's own proof frame, later the visible
  scene, is the success signal — not a library status code.

## D-026 — GL errors queue; drain before trusting any status check (2026-11-18)

Evidence: TEST_REPORT §7n. `renderer_init` called
`glPixelStorei(GL_UNPACK_ALIGNMENT, 1)`. Pinned VitaGL (e119b3ec) only accepts
`GL_UNPACK_ROW_LENGTH` there (source/textures.c:1711) and raises
`GL_INVALID_ENUM` (0x0500) for anything else. That error sat in the queue;
`glGetError` pops the oldest entry, so the first status check later in the
program — after `glTexImage2D` in `renderer_texture_create` — popped the stale
init error instead. A healthy texture upload (a `fast_store` path VitaGL fully
supports: GL_RGBA + GL_UNSIGNED_BYTE) was therefore judged broken, the texture
deleted, and the error screen shown. Every texture "failure" in the project up
to this point, including the §7f "renderer renders" ambiguity, traces to this
one misattribution.

Policies:

- Treat the GL error queue as a queue: an error belongs to the call that
  raised it, no matter where `glGetError` next reports it.
- Drain and log the queue (`gl_clear_gl_errors()` / `gl_log_pending_errors()`)
  immediately before any call whose status we check, and at the end of every
  state-setting block (e.g. end of `renderer_init`).
- Name GL errors in logs (INVALID_ENUM, OUT_OF_MEMORY, …) alongside the hex.
  0x0500 was misread as "out of memory" during diagnosis; names prevent that.
- Before using any GL enum or pname, check it against the pinned VitaGL
  source, not desktop-GL habit. VitaGL's `glPixelStorei` accepts exactly one
  pname; our uploads are unaffected (fast_store reads rows tightly packed).

## D-027 — VitaGL memory pools must be sized explicitly (2026-11-18)

Evidence: TEST_REPORT §7p memory figures and the pinned VitaGL source.
`vglInit(pool)` expands to `vglInitExtended(pool, w, h, ram_threshold=0x1000000,
SCE_GXM_MULTISAMPLE_4X)`, which calls `vglInitWithCustomThreshold`
(source/vgl.c:496-509). In non-system-app mode that sizes every pool as
"all currently free memory minus that threshold": the user-RAM pool gets all
free user RAM down to 16 MiB, the CDRAM pool gets ALL free CDRAM, and the CDLG
pool gets `SCE_KERNEL_MAX_MAIN_CDIALOG_MEM_SIZE` — which is what consumed the
entire 27 MiB PHYCONT region in the §7p run (0x01A00000 free at launch, 0
after init). Measured consequence: 15 MiB user RAM left for the whole
application.

Policies:

- The application uses `vglInitWithCustomSizes` with explicit pool sizes; the
  sizes and their rationale live in a comment right at the call site in
  `renderer_init` (current split: legacy 1 MiB, ram 12 MiB, CDRAM 96 MiB,
  phycont 2 MiB, cdlg 1 MiB, MSAA 4X unchanged from the 7p baseline for
  comparability).
- CDRAM is useless to Python and to our CPU surfaces, so the GPU side keeps
  nearly all of it; user RAM is what must be hoarded for CPython.
- Every change to pool sizes requires a fresh device re-measure of the same
  benchmark phases; never assume a size translates.
- MSAA mode stays pinned to the baseline value until a run justifies changing
  it, to keep benchmark numbers comparable.

## D-028 — Verify memory content per byte, not by aggregate functions (2026-11-18)

Evidence: TEST_REPORT §7r. The phase-9 allocator check XORed sampled bytes of
an 8 MiB block and compared against the fill value 0xA5. XOR over an even
number of identical values is 0, so the check could never pass; the device
run reported a good `PyMem_RawMalloc` allocation as corrupt and failed the
phase. The 7l probe it was adapted from omits read-back entirely and passed
on the same hardware.

Policies:

- A memory-retention check must compare bytes directly (a mismatch count);
  never use XOR/sum/hash aggregates over sampled offsets, whose algebra can
  void the check regardless of what the memory actually holds.
- When adapting a proven sequence, widen the verification, don't replace it:
  a new check is new risk. Any check invented for the app must be evaluated
  for the values it can produce on a GOOD allocation before it runs on
  hardware.
- An aggregate check that fails on hardware is presumed a check defect until
  a per-byte check confirms the memory itself is bad.

## D-029 — The embedded interpreter must not let `site.main()` rewrite `sys.path` (2026-11-18)

Evidence: TEST_REPORT §7y. Phase 11's first device run failed at
`import renpy.pydict` with `ModuleNotFoundError: No module named 'renpy'`
while `app0:/renpy.zip` demonstrably existed and `python312.zip` had already
been used during initialisation. `Py_InitializeFromConfig` imports the frozen
`site` module, whose last statement is `if not sys.flags.no_site: main()`;
`main()` calls `removeduppaths()`, which runs every `sys.path` entry through
`os.path.abspath()`. `posixpath.isabs("app0:/renpy.zip")` is False, so the
entry became `/app0:/renpy.zip` — a path the Vita cannot open. `encodings` is
imported before `site.main()` runs, which is why initialisation still
succeeded and only later imports failed.

Policies:

- Configure the interpreter with `site_import = 0` (`-S`). Device paths are
  not POSIX-absolute, so any code that "normalises" `sys.path` silently
  breaks them. `-S` also sets `sys.flags.no_site`, which stops `main()` from
  running if a later module (upstream `renpy/__init__.py` does) imports
  `site`; importing it is harmless, calling `main()` is not.
- After `Py_InitializeFromConfig`, re-assert `sys.path` from the list of paths
  the app validated and clear `sys.path_importer_cache`. Check the effect,
  never trust the flag (D-025).
- Log what the interpreter can see (`sys.path`, `sys.flags.no_site`,
  `os.getcwd()`, and per-zip `os.stat` + `zipimporter` entry counts) before
  the first import that depends on it. A failed import with no environment
  record costs a device run.
- An error logger must not import anything. The phase-11 logger used
  `traceback.format_exception`, so when the import system broke, the
  traceback was lost along with it. Walk `tb_frame`/`tb_lineno`/`f_code`
  directly.
- Never "fix" this by prefixing device paths with `/`. `app0:` is a mount
  name, not a directory; `/app0:/...` is not the same file.

## D-030 — Ship precompiled 3.12 bytecode in `renpy.zip`, emitted by a pinned host CPython (2026-11-19)

Evidence: TEST_REPORT §7z. Importing `renpy.pydict` from the source-only zip
took 8.78 s on the console, almost all of it compiling `renpy/__init__.py`,
`renpy/compat/*` and `platform.py`. A zip cannot hold a bytecode cache and the
archive is read-only, so every launch paid the full cost, and the full engine
is many more modules.

Policies:

- `renpy.zip` carries an unchecked hash-based `.pyc` beside every `.py`.
  CPython 3.12's `zipimport` searches `__init__.pyc` -> `__init__.py` ->
  `.pyc` -> `.py`, and for a hash-based pyc with the "check source" bit clear
  `_unmarshal_code` never validates it against the source. That makes the
  fixed 1980 zip timestamp irrelevant and lets the `.py` stay in the archive
  as a readable fallback and for `linecache`.
- Bytecode is version-specific, so it is produced by the pinned host CPython
  3.12.8 (`build-cpython/host-python`, same tarball and patches as the Vita
  build) through `tools/emit_pyc312.py`. `tools/pack_renpy_zip.py` hard-codes
  the 3.12 magic (`cb0d0d0a`) and fails if pointed at another minor version;
  never ship bytecode from a different Python than the one linked into the
  app.
- `co_filename` is `app0:/renpy.zip/<name>.py`, the path the module has on
  the device, so tracebacks and `linecache` name the archive entry rather
  than a build-host path.
- Verify by effect, not by presence (D-025): phase 9 and phase 11 log
  `renpy.__file__`, which must end in `.pyc`. A `.pyc` that `zipimport`
  ignores would still "work", just at the old speed.
- The packer verifies the finished archive with the same 3.12 interpreter by
  loading every compiled entry through `zipimporter.get_code()`; a corrupt
  entry, a missing source hash or a different magic fails the build.
- Keep `--no-bytecode` for A/B measurement; the source-only archive is
  `build-cpython/renpy-source-only.zip`.

## D-031 — Load `.rpyc` through upstream `renpy.script`, with the whitelist layered under `renpy.compat.pickle.Unpickler` (2026-11-19)

Evidence: TEST_REPORT §7ab (PASS on device, 2026-11-19: both fixtures parsed
by upstream, slot 2 loaded as `Say`/`Menu`, hostile slot refused in 1.96 s).

Phase 10 parsed containers with our own C reader. That is fine for a
feasibility probe, but it is not the engine's loader, so phase 12 switches to
upstream's own code path and keeps only the security layer ours:

- `renpy.script.Script.read_rpyc_data(None, io.BytesIO(raw), slot)` is called
  unbound. `Script.__init__` needs `renpy.game`/`renpy.config`, i.e. a running
  engine; `read_rpyc_data` never touches `self`. This avoids faking engine
  state just to parse a container.
- The slot is unpickled by a subclass of `renpy.compat.pickle.Unpickler`, not
  `pickle.Unpickler`. Upstream rewrites `datetime` and `_ast` names for old
  scripts; keeping that behaviour matters for real games. Its own
  `find_class` calls an unrestricted `super()`, so the subclass replaces the
  lookup with the shared `_is_allowed()` policy instead of using `loads()`.
- Import order is `renpy.object` -> `renpy.ast` -> `renpy.script`.
  `renpy/parameter.py` subclasses `renpy.object.Object` at module level and
  `renpy/ast.py` imports `parameter`, so importing `renpy.ast` first fails on
  a fresh interpreter ("module 'renpy' has no attribute 'object'").
- Known gap: upstream decompresses with `zlib.decompress` and no output cap.
  `platform_read_file` caps the compressed file at 64 MiB, which does not
  bound the slot. A bounded reader is required before real game files are
  accepted (next milestone).

## D-032 — Compile test fixtures with the pinned upstream parser, and bound decompression before unpickling (2026-11-20)

Evidence: TEST_REPORT §7ac (host PASS; device run pending).

Hand-built pickles prove the container format and the whitelist, but not that
the engine's compiler output loads. Both are needed before a real game is
attempted, so:

- `tools/gen_real_rpyc_fixture.py` compiles `tests/fixtures/game/script.rpy`
  with `renpy.parser.parse`, `Script.assign_names` and
  `translation.restructure` (the same steps as `Script.load_file`) and writes
  slots 1 and 2 with upstream's pickler. The fixture is committed; the tool is
  only needed to regenerate it.
- The statement-name timestamp is pinned so the generated file is
  byte-reproducible. Names are opaque identifiers, and upstream derives their
  version field from `time.time()` anyway.
- The device never uses upstream's `read_rpyc_data` on game files: that calls
  `zlib.decompress` with no output cap. Phase 13 reads the container with the C
  reader, which enforces a caller-supplied cap (`RPYC_ERR_OVERSIZE`) before
  Python is involved, then unpickles the bounded bytes with the phase-12
  whitelist. Phase 12 stays as a compatibility check of upstream's parser.
- The fixture set ships `fixture_game_bomb.rpyc`, whose slot inflates to 2 MiB
  from about 2 KB. The device must reject it at a 1 MiB cap; that is the
  observable proof the bound fires on hardware, not only on the host.

## D-033 — Prior art exists; the display bridge is option A (upstream `renpy.pygame` on SDL2 + VitaGL) (2026-11-21)

**Status:** Accepted (closes HANDOFF §8). Evidence: survey below; link probe
and phase 14 (TEST_REPORT §7ad).

Phases 0–13 were built without surveying existing Vita ports. Two public,
MIT-licensed ones run the real engine on hardware:

- SonicMastr/renpy-vita (Ren'Py 7, Python 2.7, based on uyjulian's
  renpy-switch): CPython + every Ren'Py Cython module + pygame_sdl2 linked
  statically, registered in the inittab, `renpy.py` run with
  `PyRun_SimpleFile`.
- Grimiku/RenPy-Vita-8 (Ren'Py 8 up to late 2024, Python 3.11; last push
  2026-04-21): same structure; a `vitagl` branch drives Ren'Py's gl2 renderer
  through VitaGL using Northfear's SDL2 fork (`6dedc1b9`) and VitaGL
  `a430b479`. Notable settings: 180 MiB newlib heap, ARM 444 MHz / GPU
  222 MHz, VitaGL built with `PHYCONT_ON_DEMAND=1 SHARED_RENDERTARGETS=2`.

Both are *per-game installers* (the game lives inside the app folder), not
a runner, and both track older engine versions. Neither replaces this
project, but they prove that option A — keep `renpy.display`, `renpy.gl2` and
`renpy.pygame` unmodified and supply SDL2 + a GL context underneath — works
on this hardware. Option B (our own display layer) would re-implement the
most game-sensitive part of the engine and violates rule 1; it is rejected.

Consequences:

- Ren'Py 8.5.3 still uses SDL2 (its own `renpy.pygame`, ex-pygame_sdl2).
  The GL surface it needs from SDL is ~15 `SDL_GL_*` calls plus
  `SDL_GL_GetProcAddress` (renpy/uguu/gl.pyx). The vdpm SDL2 package has
  no GL context support (`SDL_VIDEO_VITA_PVR*` undefined); providing one is
  the next milestone (D-037 when decided: Northfear-style SDL2 build vs a
  small `SDL_GL_*` → VitaGL shim under the stock SDL2).
- `renderer/` stays for the launcher, diagnostics and error screens only.
  It is not the game renderer.
- The prior-art repos are reference material. Nothing is copied from them;
  if that changes, their MIT notices go into THIRD_PARTY_NOTICES first.

## D-034 — Build the complete native module set from upstream's own `setup.py` (2026-11-21)

**Status:** Accepted. Supersedes the per-module list in
`tests/device/renpy_modules/` (D-019 policy unchanged).

`tests/device/renpy_native/build_renpy_native.sh` runs upstream `setup.py`
in `generate` mode with `RENPY_STATIC=1` (upstream's own static-link mode,
which renames `PyInit_x` to `PyInit_<package>_x`), reads the extension list
from `setuplib.extensions`, cross-compiles every source once, and emits
`librenpy_native.a` plus a generated inittab. The module list, extra C
sources and Cython flags are therefore upstream's, not ours. Cython is
pinned to 3.2.4 from upstream `uv.lock` (`cyvenv-3.2.4`).

Result on 2026-11-21: 62 modules generated; 60 built (72 objects); 2
deliberately skipped:

- `renpy.tfd` (desktop file dialogs; upstream imports it in
  `try/except ImportError`);
- `renpy.gl2.assimp` (needs the assimp C++ library; replaced by a pure-Python
  stub that makes `GLTFModel` fail loudly — D-035).

The link probe (libpython + all 60 modules + SDL2/SDL2_image/FFmpeg/
harfbuzz/freetype/fribidi/VitaGL) links with one missing symbol,
`posix_memalign` (declared by newlib, not implemented), now provided by
`platform/vita/posix_compat.c`. ELF: 16.9 MB text, 1.0 MB data, 2.7 MB bss;
`vita-elf-create` accepts it.

## D-035 — How the Vita differs from upstream: patches, overlays, stand-ins (2026-11-21)

**Status:** Accepted.

Three mechanisms, each with a hard rule so upstream code stays upstream code:

1. **C/Cython source patches** — `runtime/renpy/native_patches/*.patch`,
   applied only to the scratch copy in `build-cpython/renpy-native/src`,
   never to the pinned tree. Each patch is listed in the README there.
   First patch: libhydrogen gains a Vita entropy source
   (`sceKernelGetRandomNumber`); without it `renpy.encryption` fails with
   `#error Unsupported platform`.
2. **Python overlays** — `runtime/renpy/overlay/renpy/...`, packed into
   `renpy.zip`. An overlay may only stand in for an upstream `.pyx` that is
   not built; the packer refuses one that would shadow an upstream `.py` or
   that has no `.pyx` counterpart. First overlay: `renpy/gl2/assimp.py`.
3. **CPython stdlib gaps** are fixed in CPython, as D-018 patches in
   `third_party/patches/`, keyed on capabilities rather than on platform
   names. First: `cpython-3.12.8-vita-subprocess.patch` (`_can_fork_exec`
   also requires `os.waitpid`), so `subprocess` imports and `Popen` raises
   CPython's own "does not support processes" error. *(A Python stand-in for
   `_posixsubprocess` was tried first and was insufficient on device,
   TEST_REPORT §7ad; removed.)*
   Second: `cpython-3.12.8-vita-threadstack.patch`, a platform default
   rather than a capability test, in the place and style CPython uses for
   FreeBSD/AIX/VxWorks: `THREAD_STACK_SIZE` 1 MiB, because the Vita's
   pthread layer turns "no size" into 4 KiB (TEST_REPORT §7ag).
   Third: `cpython-3.12.8-vita-condclock.patch`, same style: no
   `CLOCK_MONOTONIC` condition variables, because the Vita's pthread layer
   accepts that clock and then ignores it (TEST_REPORT §7al).
   Native libraries from vdpm are fixed the same way when they are wrong:
   the upstream fix as a patch in `third_party/patches/`, the library
   rebuilt from its pinned release tarball with vdpm's recipe flags into
   `build-cpython/deps/`, linked by path, the SDK left untouched. First:
   HarfBuzz 14.5.0 + upstream `cb995b5754` (TEST_REPORT §7an).

Third-party pure-Python packages the engine imports at start-up (`six`,
`ecdsa`) are taken from wheels pinned *and hashed* in upstream's `uv.lock`;
the packer downloads them once into `build-cpython/wheels/` and verifies the
sha256 on every build.

## D-036 — Threat model: launching a game executes the game (2026-11-21)

**Status:** Accepted by the owner on 2026-11-21 (the owner agreed to running game code). Reinterprets standing rule 12 as below.

A Ren'Py game is a Python program: `init python` blocks, screens,
`define`/`default` expressions and save files (pickles of game-defined
classes) all execute or construct arbitrary game code. A game cannot run
without that. The `renpy.*`-only unpickling whitelist (D-017, D-031) is
right for *inspecting* files, but it cannot be applied to running a game, and
it would refuse every real save file.

Proposal:

- **Scanning, caching and asset preparation never execute game code.** All
  host and on-device inspection (RPA index, `.rpyc` inspection, image
  metadata) keeps the whitelist, bounds checks and decompression caps.
- **Launching a game is the user's explicit decision to run it**, exactly as
  on a PC. The engine then uses upstream's own loaders and unpicklers
  unmodified.
- Game files are still untrusted *input* to our own C code (archive parsers,
  path handling, image decoders): those keep path-traversal, bounds and size
  checks.
- Rule 12 ("do not automatically fetch/execute arbitrary scripts") is read as
  "never automatically": nothing runs without the user choosing the game.

## D-037 — SDL GL context: a VitaGL bridge under the stock SDL2 (option A2) (2026-11-21)

**Status:** Accepted; host-twin PASS, device run pending (TEST_REPORT §7af).

The vdpm SDL2 2.32.8 has no Vita GL backend, so
`SDL_CreateWindow(SDL_WINDOW_OPENGL)` fails. Reading its source
(`src/video/vita/SDL_vitavideo.c`, release-2.32.8): without
`SDL_VIDEO_VITA_PVR/PIB` the driver's `CreateWindow` only allocates a
struct, `ShowWindow` is a no-op and the framebuffer path is disabled, so SDL
never touches the display or GXM.

`renderer/vitagl/sdl_gl_bridge.c` therefore keeps the stock SDL2 for events,
input and audio, and is linked with `-Wl,--wrap=` for `SDL_CreateWindow` and
the 16 `SDL_GL_*` entry points Ren'Py uses:

- `SDL_CreateWindow` strips `SDL_WINDOW_OPENGL` and calls the real function.
  Ren'Py tolerates this: `Window.get_window_flags()` derives OPENGL from its
  own `gl_context`, and with a context it never asks SDL for a window surface.
- `SDL_GL_CreateContext` returns a token for VitaGL's single context, only if
  VitaGL is already initialised (by the app, with the D-027 pools; it is
  never torn down). `GetProcAddress` → `vglGetProcAddress`, `SwapWindow` →
  `vglSwapBuffers`, `SetSwapInterval` → `vglWaitVblankStart` (negative =
  adaptive: refused, Ren'Py retries positive), `GetDrawableSize` → 960x544.
  Attributes are stored; colour/version queries report VitaGL's real
  framebuffer (RGBA8, GLES 2.0) rather than echoing the request.
- Verified in the linked ELF: Ren'Py's call sites branch to `__wrap_*`; the
  bridge's call reaches the real `SDL_CreateWindow`.

Rejected for now: rebuilding SDL2 with a VitaGL backend (Northfear's fork,
prior art) - more code to own, an old SDL base, and its own VitaGL init would
bypass our measured pool sizes. Revisit if SDL's video driver ever needs to
own the display (e.g. IME/common dialogs over GL).

Addendum (2026-11-21, TEST_REPORT 7ah): the bridge also serves
`glRenderbufferStorage`, `glFramebufferRenderbuffer` and
`glDeleteRenderbuffers` through `SDL_GL_GetProcAddress`, backing GLES colour
renderbuffers (which pinned VitaGL does not implement) with textures. This
stays in the renderer layer: upstream Ren'Py and VitaGL remain unmodified.
Revisit if VitaGL gains colour renderbuffers.

Addendum (2026-11-21, TEST_REPORT 7ap): texture uploads. Pinned VitaGL has
no `GL_PIXEL_UNPACK_BUFFER` (bind/data reject the target), ignores
`GL_UNPACK_ROW_LENGTH` in `glTexImage2D` and rejects `GL_UNPACK_ALIGNMENT`;
Ren'Py's `GLTexture.load_gltexture*` uploads every surface through exactly
that path, so every texture arrived without pixels. The bridge now also
serves `glBindBuffer`, `glBufferData`, `glBufferSubData`, `glUnmapBuffer`,
`glDeleteBuffers`, `glPixelStorei`, `glGetIntegerv`, `glTexImage2D` and
`glTexSubImage2D` (`renderer/vitagl/gl_unpack_emul.c`): pixel-unpack buffers
live in RAM, a PBO offset becomes a pointer, non-tight rows are repacked, and
everything else passes through. Chosen over patching Ren'Py to take its
non-PBO branch because that branch still relies on ROW_LENGTH, and the
bridge keeps upstream unmodified. Cost: one RAM copy of each uploaded
surface while it uploads (a 1024x1024 RGBA surface is 4 MiB, freed at
`glDeleteBuffers`) plus a repack copy only for subsurfaces. Host-tested
against stub GL (`tests/host/test_gl_unpack_emul.py`, ASan/UBSan). Revisit if
VitaGL gains pixel-unpack buffers, or if the copy shows up in profiles (the
PBO could then alias Ren'Py's surface memory, which lives until the call
returns).

Addendum (2026-11-21, TEST_REPORT 7av): non-GL windows. Ren'Py's presplash
opens a window without OpenGL and draws through `SDL_GetWindowSurface`; the
Vita SDL returns NULL there. The bridge now also wraps `SDL_GetWindowSurface`,
`SDL_UpdateWindowSurface(Rects)`, `SDL_DestroyWindow`,
`SDL_CreateShapedWindow` and `SDL_SetWindowShape`: such a window gets a
software surface presented through VitaGL, and shaped windows become plain
ones. Revisit if SDL ever owns the display (A1).

## D-038 — Launching a game: upstream renpy.py, device paths, precompiled engine scripts (2026-11-21)

**Status:** Accepted; host twin PASS (including an emulated Vita path
model), device run pending (TEST_REPORT §7ag).

- **Start-up is upstream's.** `runtime/python/vita_launcher.py` loads
  upstream `renpy.py` unmodified as a module (so `renpy.__main__` resolves),
  sets `sys.argv = [renpy.py, <game base>]` and calls its `main()` →
  `renpy.bootstrap.bootstrap()` → `renpy.main.main()`. It catches the final
  `SystemExit` and returns the status.
- **Environment, not patches:** `RENPY_RENDERER=gles2` (VitaGL is GLES 2;
  phase 15), `RENPY_PATH_TO_SAVES=ux0:data/RenPy-Vita/saves` (upstream's own
  override), `TMPDIR`, `HOME`.
- **Device paths.** On the Vita every path is `<device>:<path>`, which
  posixpath treats as relative (`abspath("ux0:x")` = `app0:/ux0:x`).
  `install_vita_paths()` makes `isabs/abspath/join/realpath` treat a
  `device:` prefix as absolute; other paths keep stock behaviour. Installed
  only when the cwd itself is device-style (the Vita). Host tests patch a
  private posixpath copy; the host twin also runs the exact device entry
  point inside a sandbox with real directories named `app0:` and
  `ux0:data`.
- **One `import_all()` per process.** Upstream's `import_all()` is not
  idempotent: `post_import()` copies the `Backup` object into
  `renpy.exports`, and a second call fails pickling it. `bootstrap()` calls
  it, so nothing may call it earlier in the same launch. Phases 14/15 are
  therefore compiled only into diagnostics builds (`RENPYVITA_ENGINE_PHASES`);
  the boot covers both.
- **Engine scripts ship compiled.** `renpy.py` and `renpy/common` (61
  `.rpyc` + 33 `.rpymc`) are staged by `tools/stage_engine_data.py` from a
  host-twin run of the pinned engine; the module scripts are compiled by the
  build-only fixture `tests/fixtures/compile_modules` through upstream's own
  `Script.load_file` (nothing registered or executed). The stager refuses a
  tree with any uncompiled script. Ren'Py validates each compiled file
  against its source digest, so a stale one is recompiled, never trusted.
  `app0:` stays read-only: a host run verified nothing is written there.
- **Games run from a writable folder** (`ux0:data/RenPy-Vita/games/<name>`):
  Ren'Py writes `log.txt`, `cache/` and, as on PC, `game/saves/persistent`
  into the game folder. Open question for real games (CLAUDE.md "preserve
  original game files"): new files are added, none modified; redirecting
  them is possible later via the same environment/launcher hooks.

Addendum (2026-11-21, TEST_REPORT 7ah): the launcher sets
`RENPY_MAX_TEXTURE_SIZE=1024` (only if unset). Ren'Py's default 4096x4096
FBO and texture tiles do not fit VitaGL's 96 MiB CDRAM pool with 4x-MSAA
FBO depth buffers. 1024 covers the 960x544 screen; larger images are tiled
by upstream. To be re-measured together with the texture-cache work.

## D-039 — Game picker: library scan in C, games run in place (2026-11-21)

**Status:** Accepted for milestone 18. Back end done and host-tested; the
screen waits for the owner's mockup.

- **Where games live.** One folder per game under
  `ux0:data/RenPy-Vita/games/`, copied as extracted from the Windows (or
  Linux/Mac) build. A zip that adds a level
  (`games/X/X-1.0-pc/game`) is accepted: the single subfolder with `game/`
  becomes the Ren'Py base.
- **The scan is C** (`app/game_library.c`), so the picker appears without
  starting Python (≈ 0.7 s) or Ren'Py, which can run once per process
  (D-038). It only lists files and reads three small text files as text:
  `renpy/vc_version.py` (`version = '8.x...'`, Ren'Py ≥ 8.2), else
  `renpy/__init__.py` (`version_tuple = (7, 4, 11, ...)`), and
  `game/options.rpy` (`config.name`). Nothing is executed or unpickled (D-036
  inspection rule). Title: `config.name`, else the launcher name
  (`Game.exe`, not `Game-32.exe`), else the folder name.
- **Status per game.** *playable*; *unsupported*: Ren'Py ≤ 7 / Python 2
  (from the version, or from `lib/py2-*`, `lib/python2*`, pre-7.5
  `lib/windows-*`); *not a game*: no `game/` folder or no
  `.rpyc`/`.rpy`/`.rpa`. Playable games can carry one warning: version
  unknown, newer than 8.5.3, source-only scripts (compiled on first launch),
  walk capped. (Until 7ca also "movie files present; movies do not play yet":
  dropped once movies played, D-058/D-059.)
  Counts cover loose files only; archive contents are not opened.
- **Games run in place.** `renpy_check.run_game(base)` →
  `vita_launcher.boot_game`, same path as the boot fixture. Ren'Py writes
  what it writes on a desktop into the game folder (`log.txt`,
  `game/cache/`, `.rpyc` when it compiles a newer `.rpy`); saves go to
  `ux0:data/RenPy-Vita/saves`. Copying the game elsewhere first would double
  storage and minutes of copy time for the same files. Revisit if the owner
  wants the game folders strictly read-only (CLAUDE.md "preserve original
  game files"): Ren'Py's `.rpyc` writes would then need redirecting.
- **One game per launch.** When the game quits the app exits (D-038: Ren'Py
  cannot start twice in one process). Returning to the picker later means
  restarting the app (`sceAppMgrLoadExec`), not re-entering Ren'Py.
- The stack watchdog stays on for user games; its file is capped at 1 MiB
  (restarted, newest snapshots kept).

## D-040 — Game picker screen: owner's mockup, CPU-drawn UI, exe icons, play time (2026-11-21)

**Status:** Accepted; host-tested (preview renderer), device run pending
(TEST_REPORT §7as).

- **Design is the owner's** (`docs/design/picker-mockup.jpg`): slate
  background, white list panel with pill rows (yellow = selected), round game
  icons, a large rounded icon with name and details on the right, clock and
  battery top right, a dark bar with button hints. Colours and positions were
  measured from the mockup; rows are 76 px apart (the mockup's 79 would cut the
  fifth row), so five rows are visible.
- **Details shown** (owner: "show Ren'Py versions, and playable/non playable
  status"): size of `game/`, time played, Ren'Py version, Playable / Not
  playable / Not a game, and the one-line reason or warning from D-039.
- **Icons come from the game's `.exe`** (owner's choice: `window_icon.png`
  and `main_menu.png` are often unused). `app/exe_icon.c` reads the PE
  resource directory read-only, bounds-checked, and picks the largest image of
  the first RT_GROUP_ICON (PNG via stb_image, or a 1/4/8/24/32 bpp DIB with
  AND mask). Fallback: a loose `window_icon.png`, then a pink tile with the
  title's first letter (the mockup's placeholder). An exe built without a
  custom icon shows Ren'Py's default icon. Icons with transparent backgrounds
  sit on a light tile, like app icons.
- **Everything is drawn on the CPU** into textures (`ui_canvas.c`: SDF shapes
  with 1-px antialiasing, masked bilinear/box image scaling; `ui_font.c`:
  FreeType, already linked for Ren'Py) and drawn at integer positions, through
  a three-call backend (`upload`, `draw`, `fill`). The same code renders into a
  PNG on the host (`tests/host/test_picker.py`), which is how the layout was
  checked against the mockup without a device run. No new GL features.
- **Font:** Montserrat ExtraBold/Bold v7.222 (SIL OFL 1.1), the closest free
  match to the mockup's heavy geometric face; DejaVu Sans Bold (already
  shipped in `renpy/common`) as fallback. No shaping: titles in scripts that
  need it, or CJK titles, may show boxes in the picker (not in the game).
- **Play time** (`app/playtime.c`): `ux0:data/RenPy-Vita/playtime.txt`, one
  `seconds<TAB>folder` line per game, rewritten via `.tmp` (the Vita's rename
  does not replace). A thread adds elapsed time every 60 s while a game runs,
  so closing with the PS button loses at most a minute; clock jumps are capped.
- **Controls:** D-pad/left stick move (held = repeat), L/R page, ✕ play,
  △ Options (Rescan games, Run diagnostics, Close), ○ back. ✕ on an
  unplayable entry explains why instead of starting it.
- **Diagnostics moved behind Options.** A normal launch shows the picker;
  "Run diagnostics" runs the old self-test sequence (benchmark, phases 9-16)
  unchanged.
- Icons are decoded lazily (the selected one at once, at most one more per
  frame) and caches far from the view are released, so a large library does
  not hold every icon in memory.

## D-041 — Vita defaults for Ren'Py settings that are sized for desktops (2026-11-21)

**Status:** Accepted; host twin verified, device pending (TEST_REPORT §7ay).

- `config.image_cache_size_mb` defaults to **48** on the Vita (upstream 400).
  Textures live in VitaGL's 96 MiB CDRAM pool (D-027) together with the
  framebuffers, Ren'Py's FBO and mip chains (+34 %); 48 MB of cached images
  leaves room for those. Measure during real games and tune.
- Set by the launcher at the end of upstream `import_all()` (wrapping
  `renpy.backup.backup`), i.e. after Ren'Py's own defaults and before any game
  script runs: a game that sets `config.image_cache_size` or
  `config.image_cache_size_mb` itself still wins, and reloads keep the Vita
  value. `RENPY_VITA_IMAGE_CACHE_MB` overrides it for experiments.
- Mipmaps stay on (upstream `config.mipmap = True`): they render correctly on
  device; their memory cost is accepted for now.

## D-042 — newlib heap sized at start-up; extended memory budget (2026-11-21)

**Status:** Accepted; device pending (TEST_REPORT §7bc).

- VitaSDK's newlib reserves a fixed 128 MiB malloc heap; a 1920x1080 game ran
  out of it while ~80 MiB of user RAM stayed unused (§7bc).
- `platform/vita/heap.c` replaces `lib_a-sbrk.o`: the heap is all user RAM
  free when the CRT starts, minus **48 MiB** for what is not malloc'd (VitaGL
  ram/legacy/cdlg pools of D-027 ≈ 14 MiB, thread stacks, IME/common-dialog
  and shader-compiler modules), shrinking in 8 MiB steps if refused. Revisit
  the reserve with the new `mem:` log lines (user RAM free during games).
- `param.sfo` `ATTRIBUTE2=12` (`VITA_MKSFOEX_FLAGS`): the extended memory
  budget many Vita homebrew ports use. Its effect is read from the start-up
  log (user RAM free before the heap; ~225 MiB without it).
- Not done yet, and the real fix for 1080p games on a 544p screen: decode or
  cache images at reduced size (the texture-cache milestone, D-003/D-004).

## D-043 — Vita3K as a pre-device test bench (2026-11-22)

**Status:** Accepted (owner asked for fewer device round trips).

- The owner's Vita3K (Windows) runs our VPK with the owner's own decrypted
  `libshacccg.suprx` in its `ur0:data` (local only; never shipped). The agent
  installs builds by unpacking the VPK into Vita3K's `ux0:app/RPVT00001`,
  launches `Vita3K.exe --frontend sdl -r RPVT00001` from WSL, reads our
  `log.txt` from Vita3K's `ux0`, and screenshots the window.
- `ux0:data/RenPy-Vita/autostart.txt` (a game folder name) makes the picker
  start that game unattended. Absent on normal installs.
- Results are labelled emulator-only (CLAUDE.md). Known blind spots: memory
  budgets and VitaGL pool exhaustion, timing/performance, I/O latency,
  scheduler behaviour, and GPU-to-CPU readback (FBO copies show empty).
  Device runs remain the acceptance criterion.

Addendum to D-041 (2026-11-22, §7bd): `config.mipmap = False` on the Vita
(env `RENPY_VITA_MIPMAP=1` restores upstream). VitaGL sizes mip chains of NPOT
textures as powers of two, which with Ren'Py's ~1001x563 tiles costs ~2.5x the
texture memory and exhausted VitaGL's pools on device. Images drawn smaller
than their size (1080p games on 544p) alias more; revisit with the texture
cache (downscaled images need no mipmaps).

## D-044 — Memory and clocks for real games (2026-11-22)

**Status:** Accepted; device pending (TEST_REPORT §7bf). Supersedes D-027's
fixed pool sizes and MSAA 4X for the app.

- VitaGL pools sized at `renderer_init` from free memory: CDRAM = free - 16
  MiB (sceGxm's parameter buffer is taken from CDRAM before the pool, §7bi); RAM pool = free user RAM - 40 MiB (12..128 MiB); the newlib heap leaves
  a 112 MiB reserve for that (D-042). Measured need: heap peak 142 MiB in
  Methods; VitaGL pools exhausted at 96 + 12 MiB with 4x MSAA.
- **No MSAA** (`SCE_GXM_MULTISAMPLE_NONE`): Ren'Py draws textured 2D quads;
  MSAA only multiplied buffer memory.
- Ren'Py image cache 80 MB (D-041 value raised; env `RENPY_VITA_IMAGE_CACHE_MB`).
- **444 MHz CPU / 222 MHz GPU while a game runs** (`scePowerSet*Clock*`), the
  common homebrew-port setting; the picker and diagnostics keep stock clocks,
  so the renderer benchmark stays comparable. Costs battery.
- Bridge `glViewport` adds back the half pixel VitaGL's integer halving drops
  for odd sizes (VitaGL's global viewport floats, re-applied by VitaGL at
  scene start).

## D-045 — Texture cap 2048, no FBO depth, VitaGL shader cache (2026-11-22)

**Status:** Accepted; Vita3K-checked, device pending (TEST_REPORT §7bj).

- `RENPY_MAX_TEXTURE_SIZE` 2048 (D-038's 1024): 1080p backgrounds and sprites
  become one texture each (fewer draws, no tile seams) and the upstream
  tiled-cache bug (native patch 0002) is rarely reached. Ren'Py's FBO at 2048
  is 16 MiB of colour.
- The bridge does not allocate depth renderbuffers: Ren'Py attaches one to
  its FBO but only `gl_depth` (3D stage) uses it. 3D stage depth is therefore
  unsupported (was untested).
- VitaGL is built by `tests/device/renpy_native/build_vitagl.sh` at the pinned
  commit `e119b3ec` with the baseline flags plus `HAVE_SHADER_CACHE=1` and
  linked by path; the SDK copy is unchanged. Compiled shaders/programs are
  cached in `ux0:data/shader_cache/RPVT00001` (VitaGL default location), so a
  combination costs its 0.2-1 s compile once per console, not once per session.
  Deleting that folder is safe. Not a speedhack flag (CLAUDE.md rule 9).
- Native patch 0002: `GL2Draw.render_to_texture` renders a tiled
  `cached_texture` instead of returning it.

## D-046 — Patch VitaGL where the fix belongs; native freeze diagnostics (2026-11-22)

**Status:** Accepted; Vita3K-checked, device pending (TEST_REPORT §7bk).

- Since D-045 the app links its own VitaGL build of the pinned commit, so
  VitaGL bugs are fixed in VitaGL, as patches in
  `tests/device/renpy_native/vitagl_patches/` applied by `build_vitagl.sh`,
  rather than worked around in the bridge. Patch 0001: `glViewport` keeps the
  half pixel of odd sizes (replaces the 7bf bridge override, which VitaGL's
  internal re-applies undid). Output directory renamed
  `deps/vitagl-e119b3ec-renpyvita`.
- Freeze diagnostics stay in release builds for now: link-time wraps of
  `sceIo*`, `sceKernelDelayThread(CB)`, `sceClibPrintf`, `SDL_LockAudio`,
  `SDL_OpenAudio`, `SDL_CreateThread` (`platform/vita/stall_diag.c`), timed GL
  calls in the bridge, and a GIL-holder sample in the hang watchdog. They
  cost two clock reads per call and log only slow events. To be reviewed once
  the freezes are understood.

## D-047 — Large allocations in their own memory blocks (2026-11-22)

**Status:** Accepted; Vita3K-checked, device pending (TEST_REPORT §7bm).

- newlib's malloc has no mmap, so multi-megabyte image buffers fragmented
  the single heap arena until real games failed to decode images (7bl, 7bm).
- `malloc`/`calloc`/`realloc` of 2 MiB or more are served from a dedicated
  USER_RW memory block each (64 KiB granularity, 64-byte header), freed to
  the kernel on `free`; refusal falls back to the heap. `memalign` stays in
  the heap. Identification is by address (outside the heap) plus a magic
  header.
- The heap shrinks by 48 MiB (reserve 160 MiB) and VitaGL's RAM pool leaves
  88 MiB of free user RAM, which is the room for these blocks.
- VitaGL is built with `HAVE_WRAPPED_ALLOCATORS=1` (its documented mode for
  apps that wrap malloc): its GPU fallback memory must stay in the heap,
  which is the region it maps with `sceGxmMapMemory` and recognises by
  address.

## D-048 — Background decoders run below the main thread (2026-11-22)

**Status:** Accepted; device pending (TEST_REPORT §7bn).

- The Vita kernel schedules strictly by priority and does not time-slice.
  SDL starts a thread at its creator's priority, so Ren'Py's ffmpeg decoder
  threads, started from Python threads (0x9f), outranked the main thread
  (0xa0) and, when busy, kept it off all three cores for up to 22 s.
- `__wrap_SDL_CreateThread` lowers every `decode: ` thread to the main
  thread's priority + 1 right after creation. Audio output is SDL's mixer
  thread (0x40), unaffected; the decoders only fill its 2 s queues.
- Trade-off: if the main thread and Python threads keep all cores busy, a
  decoder can fall behind and the sound stutters, instead of the whole game
  stopping.

## D-049 — Fix SDK library bugs at link time when they are ours to hit (2026-11-22)

**Status:** Accepted; Vita3K-verified, device pending (TEST_REPORT §7bo).

- The SDK's FFmpeg (vdpm) is built with `-ffast-math`, which removes
  `isfinite` from `av_ts_make_time_string2`; a zero timestamp then asks
  `snprintf` for INT_MAX digits (25-42 s per sound opened).
- Rebuilding FFmpeg ourselves would fix the class of bug but adds a large
  pinned dependency; for one function, `--wrap` with a corrected copy in
  `platform/vita/ffmpeg_fixes.c` is smaller and reviewable. If more
  fast-math faults appear, build FFmpeg without `-ffast-math` instead
  (like VitaGL, D-045).

## D-050 — No Venezia (MeP coprocessor) offload for now (2026-11-22)

**Status:** Accepted (owner asked about GrapheneCt/VVNZRunner).

- Measured need: after D-049, Vorbis decoding plus resampling costs about
  150 ms of CPU for 109 packets (~2.5 s of audio), a few percent of one core;
  the freezes were a bug, not decoding load.
- VVNZRunner is a kernel plugin: every user would have to install it through
  taiHEN's config, a kernel fault takes the console down, its README states
  no licence (so it cannot be redistributed under rule 13), and MeP code needs
  a separate toolchain (mepsdk) and a hand-written decoder.
- If hardware decoding is needed later, it is for movies (Ren'Py's video
  playback) and should use Sony's userland decoders (SceAvPlayer /
  SceVideodec, H.264), which need no plugin; Ren'Py's own audio stays on
  FFmpeg.

## D-051 — RenPy-Vita overlay on Select; games return to the picker (2026-11-22)

**Status:** Accepted; Vita3K-checked, device pending (TEST_REPORT §7bq).

- Select opens a RenPy-Vita menu over any game: Continue Game, Restart
  Current Game (Ren'Py's full restart: the game's title screen, without
  reloading the engine), Exit to RenPy-Vita menu. Built from Ren'Py
  displayables in a new context, so the game is paused and the menu works
  with the d-pad, Cross, Circle and touch.
- Select loses Ren'Py's default "rollback" binding; L and the left trigger
  keep it. Disabled with `RENPY_VITA_OVERLAY=0`; a game that sets
  `config.map_pad_event` itself keeps its own mapping.
- When a game exits normally (its own Quit or the overlay), the app relaunches
  itself (`sceAppMgrLoadExec`) into the picker instead of closing: Python and
  Ren'Py cannot be restarted inside one process. An error exit still shows
  the error screen and closes.
- Touchscreen: SDL's touch-to-mouse synthesis, enabled on the Vita by setting
  `SDL_HINT_VITA_TOUCH_MOUSE_DEVICE` (SDL 2.32.8 does not apply its default).

## D-052 — Images premultiplied on the CPU (native patch 0003) (2026-11-22)

**Status:** Accepted; Vita3K-verified (images render), device timing pending
(TEST_REPORT §7br).

- Upstream premultiplies every image on the GPU (upload, FBO draw,
  `glCopyTexImage2D`). VitaGL has no framebuffer copy; the bridge's
  `glReadPixels` emulation waits for the GPU and copies the image back, about
  250 ms per 1080p image, on every image load.
- The launcher sets `RENPY_VITA_CPU_PREMULTIPLY=1`; the patched
  `load_gltexture` premultiplies into a scratch buffer and uploads once,
  through the same path Ren'Py uses for text. Same result to the rounding of
  the FBO pass; the source surface is not modified; upstream's path stays as
  the fallback and for render-to-texture.

## D-053 — Our own read-only file reader behind SDL_RWFromFile (2026-11-22)

**Status:** Accepted; host-fuzzed, Vita3K-checked, device pending (TEST_REPORT §7bs).

- Supersedes the 64 KB `setvbuf` of TEST_REPORT §7bl. newlib's stdio either
  reads 1 KB per system call (default) or, with a larger buffer, rereads the
  whole buffer after every seek (its seek optimisation is disabled when the
  buffer size differs from the block size). Ren'Py needs both large
  sequential reads (images, sound) and small scattered ones (FreeType).
- `rwops_file.c`: per file, four 16 KB blocks cached (LRU); reads of 16 KB or
  more bypass the cache with one `sceIoPread`. Writable modes still use SDL's
  stdio implementation. The core is portable and fuzz-tested on the host.

## D-054 — Text input through the Vita keyboard; Cross submits (2026-11-22)

**Status:** Accepted; host twin and Vita3K checked, device pending (TEST_REPORT §7bt).

- When an editable Ren'Py input is on screen the system keyboard
  (`sceImeDialog`) opens by itself, pre-filled with the input's text; OK
  replaces the text under the input's allow/exclude/length rules, Cancel
  keeps it; Triangle reopens it. Ren'Py's own on-screen keyboard
  (`config.touch_keyboard`) was the alternative: it is a Ren'Py screen sized
  for phones and would follow the game's styles; the system keyboard is the
  one Vita users know, supports every language the console does, and is
  driven by touch or buttons.
- Cross also produces `input_enter` (same as desktop Enter, which maps to
  dismiss/button_select and input_enter alike).
- SDL's own Vita keyboard is disabled: it appends its text and cannot be
  pre-filled.
- (7bw) VitaGL gets no common-dialog ("CDLG") pool: VitaGL turns it into
  texture memory and disables system dialogs; the keyboard needs it.
- (7bx, owner) It never opens by itself: a hint "Press (Triangle) to open
  the keyboard" shows top right while an input is on screen; Triangle or a
  tap on the hint opens it. Automatic opening hid the question and came
  back after every close.

## D-055 — Our own FFmpeg 9.0.2 build, with video decoders (2026-11-22)

**Status:** Accepted; Vita3K checked, device pending (TEST_REPORT §7bu).

- The app links FFmpeg 9.0.2 built by `tests/device/renpy_native/build_ffmpeg.sh`
  instead of vdpm's package: same release (byte-identical headers, so
  Ren'Py's ffmedia and our native modules need no rebuild), plus the vp8,
  vp9, theora and h264 decoders Ren'Py games ship movies in. Without
  `-ffast-math` (7bo) and `--enable-small`; decoding only (no encoders).
  Licence unchanged: LGPL-2.1+, no `--enable-gpl`.
- Decoding stays single-threaded for now (newlib has no CPU count, so
  `threads=auto` gives one). Enabling FFmpeg's frame threads needs the
  worker threads placed below the main thread's priority and on other
  cores; decide after device numbers.
- Native modules are compiled without `-fsingle-precision-constant`
  (TEST_REPORT §7bv): it changed upstream's arithmetic and froze the movie
  clock. Compiler flags that change C semantics are not used for upstream
  code.
- Expected follow-up, not done: 1080p VP9 is unlikely to decode in real time
  on one 444 MHz core. Options are an opt-in, non-destructive transcode cache
  (smaller size, kept beside the originals in the app's cache) or hardware
  H.264 decoding (SceAvcdec), which would itself need transcoding for
  WebM games.

## D-056 — Compatibility for games built with earlier Ren'Py 8.x and desktop assumptions (2026-11-22)

**Status:** Accepted; host twin and Vita3K checked (TEST_REPORT §7bu).

One engine (8.5.3) runs every game, and released games call into whatever
their own Ren'Py version had and assume a desktop. Rule: provide the missing
piece with the behaviour the game would see on a PC, smallest possible, and
log it; never replace something the engine has.

- Engine internals removed upstream: `vita_launcher.ENGINE_COMPAT` restores
  them with the earlier release's code (now: `renpy.loader.cleardirfiles`
  from 8.3.7).
- Desktop-only native modules: pure-Python stand-ins in
  `runtime/renpy/overlay/` (`renpy/tfd.py`: every dialog answers as closed).
- Python modules: `_socket` is built; own-host lookups answer offline.
- No console: stdio that does not exist discards writes, as upstream does.

## D-057 — Movies: hardware H.264 playback, conversion on the PC or on the Vita; GPL allowed (2026-11-22)

**Status:** Owner decisions recorded; implementation not started (TEST_REPORT §7bw).

- Device numbers (7bw): no codec decodes 960x540 at 30 fps in software on
  one core (Theora 27.5 ms + 10 ms RGBA conversion; H.264 46 ms; VP9 49 ms;
  VP9 1080p 191 ms). H.264 is the format the Vita decodes in hardware
  (SceAvcdec, in the SDK, with direct RGBA output), so it is the target.
- Order: (1) hardware H.264 decoding inside our FFmpeg build, measured with
  `tests/fixtures/video_game`; (2) conversion of other movies to H.264 at
  most 960x544, written to a cache outside the game folder and used in
  place of the originals (never modified).
- Owner: the app may be GPL, so x264 can be built in. Conversion is offered
  both ways: on the Vita (convenient for games with a few movies, slow:
  decoding a 1080p VP9 original alone runs at ~5 fps) with a launcher
  warning before the first launch that a PC is much faster, or on a PC.

## D-058 — Hardware H.264 as an FFmpeg decoder chosen by the app (2026-11-22)

**Status:** Implemented; Vita3K pass (YUV output), device pending (TEST_REPORT §7by).

- The hardware decoder is an FFmpeg decoder (`h264_vita`) inside our build,
  so Ren'Py's ffmedia uses it unchanged; it is listed after the software
  h264, and the app's `avcodec_open2` wrapper picks it for Ren'Py's H.264
  decoders, never for FFmpeg's probing, falling back to software when the
  hardware refuses a stream.
- Output RGBA (the hardware converts), into uncached physically contiguous
  memory, then copied: cached memory cannot be made coherent from user
  mode. Zero-copy is a later optimisation if the copy shows in the numbers.
- Movies the hardware takes need no conversion: H.264, 8-bit 4:2:0
  progressive, Baseline/Main/High, at most 1280x720 in area.

## D-059 — Movie conversion before the first start, on the Vita or on a PC (2026-11-22)

**Status:** Implemented; host tests and Vita3K pass, device pending (TEST_REPORT §7bz).

- Movies the hardware cannot play are converted to H.264 (x264 veryfast,
  CRF 21, High, 8-bit 4:2:0) at most 960x544, aspect kept, in Matroska with
  the audio copied, into `ux0:data/RenPy-Vita/cache/<game folder>/`; Ren'Py
  opens them through `config.file_open_callback`. Originals are never
  changed. Movies the hardware plays (H.264 up to 1280x720 in area) are left
  alone.
- The launcher asks before the first start (owner's choice, D-057): convert
  on the Vita (slow; progress, stop keeps finished movies), play without
  converting (remembered until the set changes), or back; the dialog says a
  PC is much faster and names the tool.
- `tools/convert_movies.py` produces the same cache on a PC; a shared
  fingerprint (size + first and last MiB) lets the Vita accept it although
  the copy's mtime differs. A full hash of every movie at each start would
  read hundreds of MB; the fingerprint is the documented compromise.
- Options > "Convert movies" (owner): the same conversion for the selected
  game at any time, e.g. after "play without converting".
- Only loose files under game/ for now; movies inside .rpa archives are
  not converted yet.

## D-060 — Games nested too deep are moved to ux0:; flat movie cache (2026-11-23)

**Status:** Implemented; Vita3K pass, device pending (TEST_REPORT §7cb).

- The Vita opens nothing more than 10 path components below a device root
  (measured: 0x80010016 at 11). Games keep their own folder layout, so the
  only lever is where the game folder sits: ux0:data/RenPy-Vita/games
  costs 4 components, ux0: 1. The picker detects games too deep for their
  place and offers to move the folder to ux0:<folder> (a rename, instant;
  reversible by moving it back), and lists games found there. Moving is
  asked, never automatic: it puts a folder in the card's root.
- The movie cache uses flat hashed file names for the same reason.
- Not chosen: reading deep files some other way (the limit is in the
  system's file layer; readdir lists them, nothing opens them), or a
  shorter games folder (ux0:<x>/<game> would still be one too deep for
  WaniGame).

## D-061 — Too-deep game files: probe, then a copy in the cache (2026-11-23)

**Status:** Implemented (TEST_REPORT §7cc); B confirmed on the device
(TEST_REPORT §7cd: WaniGame boots, 229 files copied in 23.5 s). A answered
no: on firmware 3.73 `sceIoGetstat`, the "ux0:/" spelling (0x80010016) and
`_sceIoGetstat` / `_sceIoOpen` (0x80022005) all fail beyond the limit, so B
stays. Replaces D-060's "move to ux0:" offer (the owner does not want game
folders in the card's root); the move dialog is removed.

- A (probe, next build): for one unreadable deep file, log what the
  SceIofilemgr syscalls `_sceIoGetstat` / `_sceIoOpen` / `_sceIoDopen`
  (exported by libSceIofilemgr_stub, not declared in the SDK headers) and
  path spellings ("ux0:/...") return. Their exact prototypes must be
  confirmed (vita-headers / psvitadevwiki) before calling them: a wrong
  signature can crash the console. If one works, deep files can be opened
  directly and B is not needed.
- B (fix): before a too-deep game's first start the launcher, inside the
  game's own folder, renames each non-empty directory that sits exactly
  GAME_PATH_DEPTH_MAX components below ux0: to `<base>/.rvlift-N`
  (shallow, so its files open), copies its files into
  `ux0:data/RenPy-Vita/cache/<folder>/deep/<FNV of logical path>` with an
  index `deep.txt` (logical path, size, name), and renames it back
  (recursively for subtrees still too deep). A journal
  (`cache/<folder>/deep-journal.txt`, written before each rename) lets the
  picker undo an interrupted lift at the next start. Rebuilt when the
  listing (names + sizes) of the deep region changes.
- Ren'Py side (vita_launcher, at the import_all hook, before index_files):
  compiled into renpy.loader's namespace, a `scandirfiles_callbacks` entry
  that adds `(None, logical)` for each stored file (as Android does for
  APK files; script.py then loads them through renpy.loader.load) and a
  `file_open_callbacks` entry in front that opens the stored copy.
- The algorithm decides by component counts, not by failures, so a host
  test can run it with a small limit; the "Move it and play" dialog is
  removed (games already in ux0: stay listed).

## D-062 — 1080p games on the Vita's memory: FontGroup ranges, measured image cache, movie size, decoder load (2026-11-23)

**Status:** Implemented (TEST_REPORT §7cd); host tests and Vita3K pass,
device pending.

Device run of I Wani Hug That Gator (1920x1080): out-of-memory, images
missing, 3-9 s freezes, converted movies in a small window, then a crash.
Causes found in the log, boot stacks and core dump, and the fixes:

- FontGroup: the game gives two FontGroups all of Unicode
  (0x0000-0x10ffff). Upstream's `FontGroup.add` stores one dict entry per
  code point: ~85 MiB of the 170 MiB heap on 32-bit Python (two 24 MiB dict
  tables plus int keys) and 6.4 s of init. `vita_launcher.FONTGROUP_RANGES`
  replaces `add`/`remap`/`segment` (compiled into renpy.text.font) to keep
  ranges of 4096+ code points without a target as ranges, consulted after
  the dict in the order added; upstream's "first add wins" holds (host
  test compares against upstream's class on random call sequences).
- GPU memory: VitaGL's pools filled up (2 MiB free) with the fixed 80 MB
  image cache plus text, screens, transitions and movie frames. The cache
  is now sized from the pools' free memory at game start, minus Ren'Py's
  16 MiB 2048x2048 render target and a 32 MiB reserve, within 32-80 MB
  (`app/memory_budget.c`; 62 MB for WaniGame's measured 79.2 + 31.5 MiB),
  as the project rules ask (budgets from measured memory). The reserve is
  an estimate to be checked against the next device log.
- Crash: data abort in VitaGL's `gpu_alloc_mipmaps`, which copies into the
  result of `gpu_alloc_mapped_for_gpu` without checking it (a 1024x1024
  texture's mip chain, 5,592,544 bytes, requested with the pools full).
  VitaGL patch 0002 returns, leaving the texture without mipmaps. Mipmaps
  were requested although config.mipmap is False: Ren'Py's "auto" mipmap
  setting is on when draw_per_virt < 0.75 (960/1920 = 0.5).
- Movies: a Movie displayable without size= is laid out at its frames'
  size, so a 960x540 copy of a 1920x1080 movie covered a quarter of the
  screen. `find_oversampled` (renpy.display.video) is wrapped to multiply
  `playing_oversample` by converted/original width (from movies.txt), the
  mechanism upstream uses for "@2" movies.
- Hardware H.264: `sceSysmoduleLoadModule(SCE_SYSMODULE_AVCDEC)` returns
  0x805a1000 (invalid value) on firmware 3.73, which turned the hardware
  decoder off. The decoder library (SceVideodecUser) is loaded in every
  process; FFmpeg-vita calls it without loading anything. The load is now
  only logged; h264_vita's setup calls must return exactly 0 (an
  unresolved weak import does not return a negative error), otherwise the
  software decoder takes the movie.
- Start-up: the presplash's loading bar redrew at 24 Hz, ~30 ms each,
  ~70% of a 158 s script load (boot stacks). `pump_window` is wrapped to
  redraw twice a second; the other calls still count progress.

Not changed: the 3-9 s freezes are mostly Ren'Py loading the images of the
current screen synchronously (`predict.reset` binds `image` to
`get_texture`), as upstream does; on the Vita one 1080p image takes
hundreds of milliseconds, and a full cache made it reload them. Loading
1080p games' images at half size (4x less memory and upload time) would
address both, but changes image quality under zoom and goes against the
"preserve resolution until usage is known" policy: an owner decision.

## D-063 — Half-size textures for games drawn at twice the screen's resolution (2026-11-23)

**Status:** Implemented (TEST_REPORT §7ce); host tests and Vita3K pass,
device pending. Owner's choice (after D-062): on-the-fly, on by default,
with a way to turn it off.

A 1920x1080 game on the 960x544 screen kept every image at full size in
GPU memory and uploaded it in full: four times what the screen shows
(device, §7cd). When the display has at most 0.51 screen pixels per game
pixel, Ren'Py's image cache asks for half-size textures:

- `Cache.get` (upstream's, copied into `vita_launcher.IMAGE_HALF` with
  marked changes; a host test pins upstream's source by hash) passes
  `renpyvita_half` to `load_texture`; native patch 0004 makes the texture
  half the surface's size in each direction in the CPU premultiply pass,
  averaging 2x2 blocks premultiplied (`runtime/renpy/native/
  renpyvita_texture_half.h`: no halos at transparent edges; for single
  pixels exactly patch 0003's rounding).
- `Cache._make_render` draws such a texture through a child render whose
  matrix scales it back to the image's size (upstream's oversample
  mechanism, per axis), so layout, positions and cropped transparent
  margins are unchanged; `CacheEntry.size` counts the smaller texture, so
  the same budget (D-062) holds four times as many images.
- Left at full size: surfaces (renpy.load_surface, im.* operations, image
  sizes), shader inputs (`UnoptimizedTexture`), text, movie frames, games
  below twice the screen's resolution, textures that would not fit once
  halved, and everything when the 0003 CPU path is off.
- Trade-off accepted by the owner: zoomed-in images lose detail beyond the
  screen's resolution. Decoding is unchanged (a PNG is decoded at full
  size); the log reports decode, premultiply and upload times separately
  (`images:` lines) to decide whether shrinking files ahead of time is
  worth it.
- Off: `ux0:data/RenPy-Vita/images-full-size.txt` (any content); per
  game from the launcher's Options since D-064.

## D-064 — Half-size images: a per-game choice in the launcher's Options (2026-11-23)

**Status:** Implemented (TEST_REPORT §7cf); host tests pass, device
pending. Owner's request after the first device run of D-063 (§7cf: no
out-of-memory failures or crash in WaniGame).

- Options (Triangle) gains "Images: half size" / "Images: full size" for
  the selected game. Choosing full size first shows a warning (four times
  the image memory, slower loading, possible stutter, missing images or a
  crash when memory runs out; only images the game zooms into gain
  detail; games made for smaller screens always load at full size) with
  "Load at full size" / "Keep half size" (Circle keeps half size).
  Switching back to half size needs no confirmation.
- The choice is a file, `ux0:data/RenPy-Vita/cache/<game folder>/
  images-full-size.txt`, next to the game's other per-game state
  (converted movies, deep-file copies, `movies-declined.txt`); the picker
  reads it at each scan, `vita_launcher.image_half_choice` at game start,
  and the log says which applied. The global
  `ux0:data/RenPy-Vita/images-full-size.txt` still turns half size off for
  every game (tests, diagnostics).
- Default unchanged: half size for games drawn at twice the screen's
  resolution or more.

LiveArea (same release): `template.xml` raises `content-rev` from 1 to 2.
The files were already valid and match VitaSDK's sample; the console
kept showing its default LiveArea (owner's photos, §7cb and §7cf), which
points at the LiveArea the system stored at the app's first install, when
the VPK had none. Whether a higher content-rev makes an update replace it
is not verified; deleting the app's bubble and installing again is the
known way (DEVICE_TEST_RUNBOOK).

## D-065 — Movies on the device: frames reach the screen; measured decode path (2026-11-23)

**Status:** Implemented (TEST_REPORT §7cg); host tests and Vita3K pass,
device pending. Owner's request after §7cf (video still dropped many frames).

Device run 26 (§7cf): the hardware decoder ran, ~17 frames a second were
decoded and converted, but only ~2 movie textures a second were uploaded
(both the upload counters of patch 0004 and the bridge's counted ~20 in
10 s). Ren'Py's ffmedia drops a converted frame unseen when a later one has
been read, and nothing counted that. Each displayed frame cost the main
thread ~56 ms of CPU premultiply (patch 0003's byte loop) plus ~14 ms of
upload, more than the 41.7 ms a 24 fps frame lasts.

- Native patch 0005: full-size textures are premultiplied by
  `renpyvita_premultiply` (C, `renpyvita_texture_half.h`): byte-identical to
  0003, opaque and transparent pixels four at a time as words. Movie frames
  (opaque, with ffmedia's transparent border cut off by Ren'Py) and opaque
  images become close to a copy. No change to what is drawn.
- `h264_vita`: the decoder library is set up for two streams
  (`numOfStreams = 2`), so a movie and its mask movie both decode in
  hardware (the mask got `SCE_AVCDEC_ERROR_ALREADY_USED`, 0x80620008).
- `h264_vita`: the hardware call and the copy out of uncached memory are
  timed separately. On its 2nd-10th pictures each decoder tries memcpy,
  `sceClibMemcpy` and a NEON loop of 64-byte loads (three pictures each),
  checks every non-memcpy copy byte for byte against the source (a method
  that differs is never used), keeps the fastest and logs the numbers; at
  the end of each movie it logs the averages. Cached output memory was
  not used: user mode has no data-cache invalidate for it.
- `vita_launcher.MOVIE_STATS` wraps `get_movie_texture` and logs, per 10 s
  of movie: frames decoded and converted (decoder counters), new frames
  Ren'Py took and the longest wait between two, frames dropped unseen
  (converted minus taken), and the texture uploads of the window with
  their premultiply and upload times.
- Not changed: Ren'Py's movie timing (frame-ready redraws, 0.1 s
  fallback) and the RGBA output; the next device log decides whether they
  need work.


## D-066 — Audio channels grow under the audio lock; movies: one hardware stream, YUV after a self-test (2026-11-25)

**Status:** Implemented (TEST_REPORT §7ch); host tests pass, device pending.
Owner's report on device run 28: H.264 playback still poor, and the game crashed (WaniGame).

**Crash.** The core dump has SDL's audio thread (`SDLAudioP1`) stopped by a
data abort in `media_read_audio`, called from the mixer callback with a
`MediaState *` of `0x3f21866c`: the float 0.631, a channel's volume. In the
captured heap page, the channels before and after that slot are intact
148-byte `struct Channel`s, and the bad slot's first word equals the
previous channel's `last_volume`. Upstream's `check_channel()`
(`renpysound_core.c`, unchanged in Ren'Py master on 2026-11-25) grows the
`channels` array with `realloc()` without `LOCK_AUDIO`, while the callback,
on the audio thread, walks the array and keeps a pointer into it during
`media_read_audio()` and the mixing that follows. Ren'Py creates channels
during play: `audio 0`, `audio 1`, ... whenever sounds overlap (the log
ends with the same three metro sounds opened again and again), and one per
movie. A moved array leaves the callback writing into freed memory, which
newlib can reuse at an offset (it may slide a block down into a free block
before it); 148 is 4 modulo 8, so a stale pointer can fall 4 bytes into a
slot, where `last_volume` lands on the next slot's `playing`.

- Native patch 0006: the growth runs under `LOCK_AUDIO`. The callback holds
  the same SDL mixer lock for its whole run, so it never sees the array
  move. `check_channel` runs from the `RPS_*` functions with the GIL held,
  as `RPS_play`, `RPS_stop` and the others already take `LOCK_AUDIO`, so
  the lock order (GIL, then audio lock) is the one upstream already has.
- `tests/host/test_renpysound_channels.py` builds the pinned upstream file
  and the patched one against ffmedia stand-ins, runs SDL's disk audio
  driver (a real mixer thread) and adds 1000 channels while they play.
  Under AddressSanitizer upstream reports heap-use-after-free in
  `callback()` on memory freed by `check_channel`'s realloc (5 of 5 runs);
  the patched build passes every run.

**Movies.** Run 28 decoded every movie in software: `numOfStreams = 2`
(D-065) made `sceVideodecInitLibrary` fail on the device with
`SCE_VIDEODEC_ERROR_INVALID_PARAM` (0x80620802). Vita3K had accepted it.
Software decoding gave 3-9 frames a second, and ffmedia keeps a frame only
when it is due after the last frame shown, so Ren'Py took 17 of 179 decoded
frames of the intro. Run 26 (hardware, RGBA) decoded ~17 frames a second
for 24 fps movies: the decode thread spent ~25 ms per picture in the
decoder call plus the 2 MB copy out of uncached memory, and ~11 ms in
ffmedia's RGBA-to-RGBA `sws_scale`.

- One stream again (`LIB_STREAMS 1`); a mask movie decodes in software, as
  in run 26.
- YUV 4:2:0 output when a self-test passes: before the first movie,
  `video_hw.c` encodes a 4-picture clip with libx264 (I then P; 312x180,
  coded 320x192, cropped right and bottom like the 604x544 and 960x540
  movies; every plane varies along both axes in its own way, differently
  per picture), puts SPS/PPS in front of the first packet as the
  `h264_mp4toannexb` filter does for a movie's key frames, and decodes it
  with the hardware (YUV) and FFmpeg's software decoder. H.264 decoding is
  exact, so YUV output is used only if the first picture each outputs
  matches in Y, U and V byte for byte; otherwise RGBA, the output run 26
  showed working. Two earlier forms of the test failed in Vita3K for
  reasons of the test, not of the output: one picture, and SPS/PPS only in
  the extradata (the filter passes Annex B packets through unchanged and
  the decoder reads only the bitstream), each gave an unwritten picture. YUV is 0.78 MB per 960x540
  picture to copy out instead of 2 MB, and ffmedia's YUV-to-RGBA
  conversion measured ~8-10 ms on the device (software-decoded frames,
  run 28). Switches: `video-hw-rgba.txt` / `video-hw-yuv.txt` skip the
  test. The decision is taken once, under a mutex (a movie and its mask
  open on two decode threads).
- Native patch 0007: run 28 logged ~51 ms "premultiply" per 960x540 movie
  frame although patch 0005's loop should be close to a copy. That figure
  includes the scratch `malloc` and getting the GIL back after the `nogil`
  loop. The loop's own time is now counted apart (`_vita_upload_stats[4]`,
  in the `images:` and `movies:` lines as "of which loop"), and the
  full-size loop keeps the GIL; the half-size loop still releases it.
- Not changed: ffmedia's late-frame policy. It suits a decoder faster than
  real time, which the hardware with YUV output should be; the next log's
  `movies:` lines show whether it is.

## D-067 — GPU memory waits, half-size canvases, faster half-size images, freeze stacks (2026-11-26)

**Status:** Implemented (TEST_REPORT §7ck); host tests, host twin and
Vita3K pass, device pending. Owner's report on device run 29 (§7cj): movies
much smoother and no crash, but several scenes with heavy slowdowns and hangs, and a drawing game slow to register touch input.

- **VitaGL patch 0003.** Out of GPU memory, VitaGL makes the GPU idle
  (`glFinish`/`sceGxmFinish`), asks its garbage collector for one purge
  cycle and then sleeps 1 s before retrying, up to four times. Run 29 slept
  38 s this way: 16 MB allocations in the metro scene (1975x2048 textures)
  and 8 MB ones in the drawing game (1920x1080), 1-4 s per frame. The
  collector already signals a semaphore when a cycle is done; the patch
  waits on it (all `FRAME_PURGE_FREQ` slots back, at most 1 s) instead of
  sleeping. The GPU is idle at that point, so nothing queued for deletion
  is still in use.
- **Native patch 0008, half-size canvases.** The drawing game is a
  creator-defined displayable that redraws every stroke on
  `Render.canvas()`, a 1920x1080 surface, on each finger movement; Ren'Py
  uploaded it as an 8 MB texture every time. With half-size images on (the
  launcher sets `render._renpyvita_canvas_half` with D-063/D-064's choice)
  and a screen at half the game's pixels per game pixel or less, the canvas
  is uploaded at half size by patch 0004's loader and drawn through a child
  render that scales it back to its layout size, as half-size images are.
  The game still draws on the full-size surface. Vita3K: the fixture's grid
  lands on the same screen pixels as with the full-size canvas.
- **Faster half-size premultiply.** `renpyvita_premultiply_half` took
  50-150 ms per 1920x1080 image on the main thread (run 29's "of which
  loop" figures). Full 2x2 blocks that are entirely opaque or entirely
  transparent now skip the multiplies; the result is byte for byte the
  general formula's (for an opaque block round(sum(c * 255) / 1020) equals
  (sum(c) + 2) / 4 exactly). Host tests compare every byte with the formula
  and fail when the shortcut is broken on purpose.
- **Freeze stacks in the log.** The two longest freezes of run 29 (17 s and
  21 s, main thread at full CPU) left no Python stack: boot_stacks.txt
  restarts after 1 MiB and had dropped them. `_renpyvita.frame_age()`
  (seconds since the last frame, from the GL bridge) and
  `vita_launcher.start_freeze_watch` now log the main thread's innermost
  frames once per distinct stack after 2 s without a frame (not while
  Ren'Py waits for input). Large images that stay full size as shader or
  mesh inputs (`UnoptimizedTexture`, excluded by D-063) are named in the
  log, once each: the metro scene's 16 MB uploads are of that size.
- **Not changed, and why.** Image loading on the main thread (a 1920x1080
  PNG costs ~400-500 ms to read and decode on the device) is upstream
  behaviour and probably most of the scene-change freezes; the next log's
  freeze stacks decide whether it is, before a disk cache of prepared
  images (the owner's original idea, D-003/D-004) is built for it. SDL's
  Vita touch driver reads the panel once per event pump, so during a
  multi-second frame a short tap is never seen; making frames short is the
  fix tried first, a sampling thread would change input for every game.

## D-068 — Ren'Py 7 games on the real Ren'Py 7.8.7 under Python 2.7.18, in a second executable (2026-11-27)

**Status:** Approved by the owner 2026-11-27 (go-ahead given); plan in `docs/RENPY7_PLAN.md`. R7-0 and R7-1 implemented (TEST_REPORT
§7cl); device run A (§7cm): the switch works both ways, the GIL starved
threads; fixed, and run A repeated with phase32 passed on the device
(15/15). R7-2 done on the host and in Vita3K (§7cn). R7-3 on the host
twin (§7co); device run B (§7cp): VitaGL and the hand-off work in
renpy7.bin, the launcher stopped on Python 2's missing sys.argv; fixed,
with a 4 MiB main stack; run B repeated with phase35 (§7cq): Echo's
first start compiles for about 5 minutes (out-of-date .rpyc, and 7.8.7
ignores older 7.x bytecode caches), now shown and logged; Summertime Saga
needs about 541 MB for its scripts on 32-bit Python and cannot fit: run
again with phase36 (§7cr): Echo plays smoothly on the device, R7-3 done.
R7-4 started: the Select menu and keyboard for Ren'Py 7. R7-5 (§7cs):
Ren'Py 7 games are playable from the list (R7-4's remaining hooks
follow); games whose scripts cannot fit are refused at start with the
reason.

- Ren'Py 7 games run on Ren'Py **7.8.7**, the last Ren'Py 7, which is tag
  `8.3.7.25031702` run under **CPython 2.7.18** (`renpy/versions.py`). Not on
  our Ren'Py 8.5.3 (their Python 2 code cannot run there), not on the game's
  own `renpy/` copy (native modules must match), not via SonicMastr's
  renpy-vita (other GPU path, no video). One pinned 7.x engine runs 7.0-7.8
  games through upstream's `script_version` compatibility, as one 8.5.3
  runs 8.x games.
- A second executable, **`renpy7.bin`**, in the same VPK. Python 2 and 3
  cannot be linked into one binary (both define the `Py*` API), and keeping
  both resident would cost RAM 1080p games need. The picker switches to it
  with `sceAppMgrLoadExec` and it switches back the same way
  (`platform/vita/handoff.c`). The request and result travel in files in
  `ux0:data/RenPy-Vita/` (`handoff-to-renpy7.txt`, `handoff-to-picker.txt`),
  not argv; a pending hand-off file makes `platform_init` append to
  `log.txt`, so a session stays one log across both executables.
- Vita3K's `sceAppMgrLoadExec` returns 0 and switches a moment later, so an
  accepted call keeps the request file and waits (up to 10 s) instead of
  carrying on; the device is expected not to return at all.
- Python 2.7.18 for the Vita: static `libpython2.7.a` with the modules the
  Vita can have built in (`Modules/Setup.local` in `build_cpython2.sh`),
  never the cross `setup.py`. Patches: 1 MiB thread stacks (as 3.12), and
  newlib gaps (sleep through `sceKernelDelayThread` instead of `select`,
  `_timezone`/`_daylight`, no `setgroups`, socket without `h_errno` /
  service / protocol databases, `subprocess.py` without `fcntl`). Functions
  Python 2 calls without a configure guard fail with `ENOSYS`/`ECHILD`
  (`platform/vita/posix2_stubs.c`); `waitpid` is enabled with a stub
  because `subprocess.py` binds `os.waitpid` at import. `_socket` is
  required: python-future's `builtins`, which Ren'Py 7 imports first, import
  `socket`.
- `python27.zip`: the patched stdlib and the Python 2 packages upstream
  ships (future, six, typing, ecdsa, rsa, pyasn1; requests and friends left
  out), **bytecode only**: Python 2's zipimport compares a `.pyc` with its
  `.py` entry's DOS time in the device's time zone and recompiles on any
  mismatch.
- The launcher's Options gain "Test the Ren'Py 7 engine" (R7-1's
  self-test) and "Images: half size (Recommended)" (owner's request).
- **GIL (device run A, 2026-11-28, TEST_REPORT §7cm):** Python 2.7's
  release-and-retake GIL starves other threads on the Vita, which does not
  preempt a running thread for one it wakes. `renpy7.bin`'s Python 2 gets
  Python 3's forced switching instead (5 ms,
  `cpython-2.7.18-vita-fairgil.patch`); the host Python 2 is built with it
  as well, so the host twin's threads behave like the device's.
- `renpy7.bin` runs at the game clocks (CPU 444 / GPU 222 MHz, D-044) and
  restores the picker's before handing back.
- **R7-2 (2026-11-28, TEST_REPORT §7cn): the native layer.** Built the way
  upstream's own static Python 2 builds are (renpy-build `tasks/librenpy.py`,
  `tasks/pygame_sdl2.py`): `setup.py generate` under Python 2 with
  `RENPY_STATIC` / `PYGAME_SDL2_STATIC` and Cython 0.29.32, the module and
  source lists from upstream's `Setup` files, one static library and a
  generated `init<package>_<name>` inittab (`tests/device/renpy7_native/`).
  63 modules: 44 Ren'Py (all but `live2dmodel`: proprietary Cubism SDK) and
  19 pygame_sdl2 (upstream's static list; `font`, `mixer`, `mixer_music`,
  `render` are left out upstream as well, Ren'Py has its own).
- Python 2 finds statically linked submodules only through a meta-path
  importer: `runtime/python2/site.py` is renpy-build's `site2.py` (what
  upstream ships as `site.py` in its static builds) cut to the Vita, with
  its importer, UTF-8 default encoding and `queue` alias unchanged. It
  replaces the stdlib `site.py` in `python27.zip` and `pyhost2.c` imports it
  once sys.path is set. The stdlib one must not run: Ren'Py 7 imports
  `site`, and its `abs__file__()` trips over pygame_sdl2's stand-ins for the
  modules a static build leaves out.
- The Ren'Py 7 host twin is static (`python2-renpy7`: every module linked
  into one host interpreter from the same generated C and inittab), so it
  takes the device's import path; a twin of `.so` files would not exercise
  the importer.
- `native_patches_7/`: the Ren'Py 8 series 0001-0008 re-based on the 7.x
  files (0002 re-done by hand: same bug, different context), plus 0101
  (ffmedia against FFmpeg 9.0.2: upstream's own version guards from 8.5.3)
  and 0102 (Python 2 has no `time.perf_counter`).
- **R7-3 (2026-11-28, TEST_REPORT §7co).** The engine's Python is
  `renpy7.zip` (bytecode); `renpy.py` and `renpy/common` of 7.8.7 live under
  `app0:/r7`. The shared `vita_launcher.py` runs on Python 2; its engine
  hooks and the Select menu stay Ren'Py 8 only until R7-4 checks each one
  against 7.8.7. Ren'Py 7 games are offered from the picker as a test
  ("Try it?") until R7-5. The Ren'Py 7 host twin uses the device's sys.path
  (only the compiled stdlib modules the Vita has). Test games: Echo (7.2.2)
  and Summertime Saga (7.3.5); Twofold turned out to be Ren'Py 8.0.3.
- Both executables share one platform layer and library list in CMake
  (`RENPYVITA_ENGINE_PLATFORM_SOURCES`, `RENPYVITA_ENGINE_LIBS`) and the
  same link wraps: `renpy7.bin` gets the VitaGL renderer, SDL GL bridge,
  freeze diagnostics, hardware video decoder and file wraps `eboot.bin` has.

## D-069 — Converted movies on Ren'Py 7 games (2026-12-06)

Ren'Py 7 games get the movie conversion of Ren'Py 8 games (D-059): the same
question before the first start, the same cache folder, the same converted
copies. Ren'Py 7.8.7 has no `find_oversampled`/`playing_oversample` (D-062),
so the copy's size is restored by wrapping `Movie.render` instead: a frame
from a converted copy is put in a Render enlarged by original/converted width,
with the forward/reverse matrices upstream's `resize_movie` uses. Movies with
`size=` are already fitted and are left alone. Hardware H.264 needed no
change: `renpy7.bin` has shared `eboot.bin`'s link wraps since D-068. Host and
twin results in TEST_REPORT §7dr; device pending.

## D-070 — MPEG-1/2 movies in the Vita's FFmpeg (2026-12-06)

Games can ship MPEG program-stream movies (`.mpg`, MPEG-2 video, MP2 audio):
South Scrimshaw does. Our FFmpeg allow-list did not have them, so such a
movie could not be opened, played or converted on the Vita. Added as upstream
renpy-build enables them: demuxers `mpegps`, `mpegts`, `mpegvideo`; decoders
`mpeg1video`, `mpeg2video`, `mp2`; parser `mpegvideo`. Software playback of
large MPEG-2 movies will likely be slow; the movie question converts them to
H.264 for the hardware decoder as other formats (D-059). TEST_REPORT §7ds.

## D-071 — Touch and d-pad focus where a game assumes a mouse (2026-12-06)

Two upstream behaviours only hurt without a mouse, and both stopped
Twofold's first-run setup menu (buttons that dissolve on hover and are
insensitive while another one is hovered) on the Vita:

- A tap is a mouse move then a press, so it hovers the button and starts
  the hover transition; a running transition passes no events on, so the
  release is dropped. Hover and unhover actions run for a touch event now
  start no transition (`Button.focus`/`unfocus` wrapped; the rest of the
  actions runs). Only the hover feedback loses its dissolve, and only for
  touch.
- `focus_nearest` only sees sensitive buttons. When a d-pad move finds
  nothing and the focused button has an `unhovered` action, the button is
  unfocused and the move is tried again from the same place on the next
  interaction's layout; with still nothing that way, the button nearest the
  old one is focused again. Buttons without `unhovered` behave as upstream.

Both engines, `RENPY_VITA_FOCUS_FIX=0` for upstream. TEST_REPORT §7du.

## D-072 — Image prediction while frames are late (2026-12-06)

Ren'Py looks ahead for the images of the next statements only in idle
frames, and stops whenever an event is waiting. In a scene that animates, a
REDRAW is queued for the next frame; on the Vita a frame takes longer than
that interval, so the REDRAW is always waiting and the look-ahead never ran.
Nothing was preloaded: every new image was decoded on the main thread when
shown (Twofold: about 1 s per 1600x3300 sprite layer or 2560x1440 picture,
freezes of 2-17 s, 1-8 fps when expressions changed often).

After upstream's `idle_frame`, the statement part of the look-ahead now gets
a slice (4 ms, at least one step; `RENPY_VITA_PREDICT_SLICE_MS`) even with an
event waiting. That part only queues images for Ren'Py's preload thread,
which decodes outside the GIL. Screen prediction still waits for a real idle
frame, as upstream. Both engines; `RENPY_VITA_PREDICT_SLICE=0` for upstream.

Not changed: decoding itself (full-size, then halved, D-063), and the image
cache's budget (D-062): Ren'Py's preloader still stops when the images of
the current scene fill the cache. TEST_REPORT §7dv.

## D-073 — Game preparation on a PC: one script for movies and Ren'Py 7 first starts (2026-12-06)

**Status:** Implemented. Checked end to end on Linux with the real downloads
(renpy.org's Ren'Py 7.8.7, FFmpeg), the output started on the Ren'Py 7 PC
twin; the `.bat` checked on Windows without downloads (TEST_REPORT §7dw). Not
yet run on macOS or on the Vita.

The owner asked for one plug-and-play script, at the top of the repository,
that converts movies and prepares big games so that their first start on the
Vita is short, downloading what is missing.

- **Entry points:** `prepare-games.bat` (Windows) and `prepare-games.sh`
  (Linux, macOS) find or download Python 3 and run `tools/prepare_games.py`.
  Games are given as arguments (drag and drop) or typed or dropped into the
  window. A folder that holds several games is accepted.
- **Output:** everything goes to `RenPy-Vita-cache/<game folder>/`, which is
  the layout `tools/convert_movies.py` already used (D-059). The owner copies
  its contents to `ux0:data/RenPy-Vita/cache/`.
- **Movies:** `convert_movies.convert_game`, the same rules as before.
  Movies converted by an earlier run, from the same file and with the same
  settings, are reused.
- **Ren'Py 7 first starts:** `tools/renpy7_prepare.py` runs under Ren'Py
  7.8.7's own Python 2.7, from renpy.org's SDK. That SDK's Python sources are
  identical to our pinned tree (`diff -r`: only `vc_version.py` and `angle/`
  differ), and the tool applies our engine patches
  (`runtime/renpy/python_patches_7`) to its copy, in Python, as
  `pack_renpy7_zip.sh` does for `renpy7.zip`: without patch 0001, Summertime
  Saga's init code stops on renpy.org's Ren'Py. Each patched file is rebuilt
  from the shipped one (kept as `<file>.renpyvita-orig`), so changed or new
  patches are picked up. The script uses RenPy-Vita's launcher (`boot_game`,
  the Vita's own hooks) with Ren'Py's `quit` command:
  - It loads the scripts and recompiles the `.rpyc` that don't match their
    source. It does not use `compile`, which recompiles every script, and
    7.8.7's parser rejects lines that older releases accepted (Echo's
    `extras.rpy`).
  - It runs the init code and prepares the screens (`RENPY_VITA_PREPARE`,
    `install_prepare_pass`).
  - It writes Ren'Py's caches and ours: the start index, the init cache and
    the screen expression cache.
- **The game folder is only read:**
  - Loose script files are copied to a scratch `game/`.
  - Ren'Py searches the scratch copy first and the real `game/` second
    (`RENPY_SEARCHPATH`), so every write lands in the scratch copy.
  - The real folder's sizes and times are compared before and after the run.
- **The Vita's side (`install_prepared_files`):** before Ren'Py starts, the
  launcher copies `prepared/files/<sha256>` into the game:
  - Files are stored flat, because the Vita opens nothing more than 10
    folders below `ux0:` (D-060).
  - Allowed: a known cache file under `game/cache/`, or a script's `.rpyc`
    whose source is present. A `.rpyc` replaces only the one the PC started
    from.
  - Each file's size and SHA-256 are checked first.
  - Each manifest is installed once (`game/cache/renpyvita-prepared.txt`).
- **Cache headers:**
  - The headers now name the Ren'Py release without the build tag
    (`engine_release`). The Vita's engine reports `+unofficial` and renpy.org's
    does not.
  - The screen cache's header names Python `2.7.18` rather than `sys.version`
    (format 4); format 3 files are still read.
  - Its digest is the Vita's 32-bit `hash`, which is the low 32 bits of a
    64-bit PC's value.
  - Start-index entries of loose script files are left out of the PC's
    index, because they are keyed by a PC path and file times.
- **Ren'Py 8 games:** only their movies are prepared. The Vita has no start
  caches for Ren'Py 8 (Summertime Saga 21.0's slow start is a Vita-side task
  first).
- **Downloads:** each is pinned to a fixed version and checked against its
  SHA-256 before use:
  - Python 3.12.10 embeddable for Windows, from python.org.
  - python-build-standalone CPython 3.12.16 for Linux and macOS, from release
    20261201.
  - FFmpeg 7.1.1 essentials for Windows (gyan.dev), and FFmpeg 6.0.1 static
    for Linux (John Van Sickle). macOS uses Homebrew.
  - The Ren'Py 7.8.7 SDK `.tar.bz2`, of which only `renpy.py`, `renpy/`,
    `lib/python2.7` and the platform's `lib/py2-*` are unpacked.
- **Known difference:** the SDK's standard library is `.pyo` only, so its
  Python runs with `-O`, as Ren'Py runs it on a PC. Python blocks compiled on
  the PC therefore have no `assert` statements, as on a PC, while the Vita's
  own compiles keep them.

## D-074 — The Options menu loses "Test the Ren'Py 7 engine" and "Run diagnostics" (2026-12-06)

**Status:** Implemented; host picker tests, and the owner's device run of
`RenPyVita-phase66-options.vpk` (TEST_REPORT 7dx).

Both were development tools, and the owner asked to remove them from the
Options menu before a release:

- **Run diagnostics** started the old renderer benchmark (about 22 s of test
  sprites), then the early Python and engine phases with nothing on screen,
  then closed the app; its results were only in `log.txt`. It had not been
  run since the game list became the start screen (Milestone 18).
- **Test the Ren'Py 7 engine** ran `renpy7.bin`'s Python 2 self-test and the
  bundled Ren'Py 7 test game (D-068, R7-1), then showed a dialog.

The menu is now Rescan games, Convert movies, Images, Close. The code behind
them stays: `PICKER_ACTION_RENPY7_TEST` is still reached by the unattended
`autostart.txt` = `renpy7-selftest` (Vita3K, D-068), and
`PICKER_ACTION_DIAGNOSTICS` is still the fallback when the game list cannot
start (out of memory, launcher fonts missing).

## D-075 — Licence texts ship in the VPK (2026-12-06)

**Status:** Implemented; VPK contents checked on the host, and the owner's
device install of `RenPyVita-phase67-licences.vpk` (TEST_REPORT 7dy).

Before a first public release, the VPK carried only the Montserrat and
`_theme_awt` OFL texts. Ren'Py (MIT-style), CPython (PSF), SDL, the BSD/zlib
libraries and the GPL/LGPL components all require their notice or licence
to go with every binary copy.

- `third_party/licenses/` holds 39 upstream licence texts plus `README.txt`,
  an index from component to file. Each text comes from the exact source we
  build (`build-cpython/`), from the VitaSDK install where vdpm provides one
  (SDL2, SDL2_image, libjpeg-turbo, zlib, xz), or, for vdpm packages that
  install none, from the upstream repository at the installed version's tag
  (FreeType 2.14.3, libpng 1.6.58, libogg 1.3.6, libvorbis 1.3.7, Opus
  1.6.1, FLAC 1.3.4, libzip 1.11.4, bzip2 1.0.8). libmathneon's MIT text is
  its installed header's. vitaShaRK's licence is the LGPL-3.0 text.
- `CMakeLists.txt` packs every `third_party/licenses/*.txt` into `licenses/`
  in the VPK, with `LICENSE` (as `licenses/LICENSE.txt`) and
  `THIRD_PARTY_NOTICES.md`.
- Since the app is GPL-3.0-or-later, the old "LGPL relinking" note is
  replaced by the GPL's Corresponding Source requirement for each binary
  release.
- **Owner decision (2026-12-06):** each release carries a source archive,
  attached next to the VPK, rather than relying on upstream download links
  staying online. `tools/make_source_bundle.py --tag vX.Y.Z --out DIR`
  makes it: this repository at the tag; the exact upstream tarballs and
  git trees (at their pinned commits) from `build-cpython/`; and for every
  linked vdpm package, the vitasdk/packages recipe at the commit matching
  the installed version and release, with the sources it names, checked
  against the recipe's sha256sums. Procedure: `docs/RELEASING.md`.
- The link list was checked against the index: `SceShaccCgExt` (GPL-3.0 at
  its v1.0.1 tag) was linked but missing, and is now listed. The `*_stub`
  libraries are import tables and carry no third-party code.

## D-076 — Game preparation kit as a release download (2026-12-06)

**Status:** Implemented (host tests; the kit run on Linux and its `.bat`
started through Windows `cmd.exe`; TEST_REPORT 7ea).

The owner asked for the PC preparation scripts to be downloadable without
the whole repository. `prepare-games.bat`/`.sh` cannot be single files: they
run `tools/prepare_games.py`, which imports `tools/convert_movies.py`,
patches its Ren'Py 7.8.7 copy with `runtime/renpy/python_patches_7`, and
runs `tools/renpy7_prepare.py` with `runtime/python/vita_launcher.py`.

- `tools/make_prepare_kit.py --tag vX.Y.Z --out DIR` writes
  `RenPy-Vita-<version>-prepare-games.zip` (about 110 KB): those files in
  the repository's layout, so the relative paths stay as they are and no
  code changes; plus `README.txt` (CRLF, for Notepad) and `LICENSE.txt`.
  Files come from git at the tag with checkout line endings
  (`git cat-file --filters`: the `.bat` keeps CRLF, which `cmd.exe` needs
  for `call :label`) and the executable bit of `prepare-games.sh` and
  `prepare_games.py` recorded in the zip.
- The kit is attached to each release next to the VPK; README's install
  and preparation steps link to the latest release. Its source is the kit
  itself (Python and scripts), and it is also in the source archive.
- `test_prepare_kit` (4 tests) checks the contents, line ends, modes, that
  every repository path the tools name resolves inside the kit, and that
  the tool runs from an extracted kit.

