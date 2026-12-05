# CLAUDE.md — VitaRen'Py (working title)

> This is the Claude Code copy of `AGENTS.md`; the two are kept identical apart
> from wording. It records the standing rules for the project.
>
> **Read `HANDOFF.md` first.** It carries the session history: what is proven
> on hardware, where the build artefacts live, the traps that have already
> cost days, and the next milestones. This file alone will not tell you where
> the project currently stands.

## Mission

Build a PlayStation Vita homebrew application/runtime intended to run **user-supplied Ren'Py visual novels**. The long-term objective is broad compatibility with real released Ren'Py games, not merely a new visual-novel player that accepts a small custom script language.

The first development objective is deliberately narrower: prove that a Vita application can initialise VitaGL, decode and display layered 2D assets, animate them, stream assets from storage, and report memory/performance. In parallel, audit the actual Ren'Py source tree to determine the minimum viable path for running released games (including compiled `.rpyc` scripts and `.rpa` archives).

Do not claim that a game is supported until it passes a reproducible test on a physical Vita. Vita3K is useful for early functional smoke tests, but it is not a substitute for hardware performance or compatibility testing.

## Product assumptions and initial scope

Unless the owner changes these decisions, use these defaults:

- Target platform: hacked/homebrew PlayStation Vita running VitaSDK applications.
- Development host: Windows with WSL2 Ubuntu; build the Vita target inside WSL2.
- Primary language for the Vita-side application and portability layer: C or C++ supported by the pinned VitaSDK toolchain. Prefer C-compatible interfaces at boundaries with upstream C/Cython code.
- Rendering: VitaGL is the first graphics backend. Keep the renderer behind an internal interface so a direct SceGxm backend can be evaluated later if needed.
- Target display mode: Vita native 960x544, but do not hard-code assumptions into asset metadata or the script/runtime layer.
- Initial game compatibility target: a pinned, stable Ren'Py 8.x baseline. Do not silently claim Ren'Py 7/Python 2 compatibility. Record the exact upstream version/tag/commit selected in `docs/UPSTREAM_BASELINE.md` before integrating engine code.
- Initial game feature scope: conventional 2D visual novels: compiled scripts, labels/jumps/calls, dialogue, menus, scene/show/hide, common transforms and ATL, basic transitions, images, music/sound, save/load, rollback, and common screen language. These are milestones, not a claim that they already work.
- Preserve original game files. All optimisation is non-destructive and cache-based.

## Critical engineering rules

1. **Audit and reuse upstream Ren'Py; do not casually reimplement it.** Ren'Py includes Python, Cython and C components, script compilation/loading, image/displayable systems, screens, saves and platform integration. A parser for a handful of `.rpy` statements is not a Ren'Py port.
2. **Treat `.rpyc` as mandatory for real-game compatibility.** Released games frequently ship compiled `.rpyc` without source `.rpy`. The runtime must use the exact selected upstream format/loader or a validated compatibility implementation. Never infer the `.rpyc` binary format from guesses.
3. **Treat `.rpa` as a first-class input.** Ren'Py's file system can resolve files from loose files and RPA archives. Start with a clean read-only asset-provider abstraction. Reuse upstream archive code where feasible and license-compatible. Support multiple actual RPA versions only after adding test fixtures. Never modify an archive in place.
4. **Do not blanket-convert all images to JPEG.** JPEG has no alpha channel. Preserve transparency and quality-sensitive assets. Use asset analysis and conservative defaults; unknown usage should preserve the source.
5. **Disk compression is not the same as RAM/VRAM reduction.** The important memory reduction comes from reducing decoded pixel dimensions, bounding transparent regions, limiting decoded image cache residency, and avoiding unnecessary render targets. An RGB/JPEG file normally becomes a decoded texture/surface at runtime.
6. **Measure actual available memory on the Vita.** Do not assume all advertised RAM or graphics memory is available to the application. Query runtime memory pools and track allocations. Do not hard-code an unverified global budget.
7. **VitaGL is a subset wrapper, not desktop OpenGL or a complete OpenGL ES 3 implementation.** Inspect the exact pinned VitaGL headers, source and samples before using any GL API, extension, framebuffer mode, shader feature or texture format. Test each shader on a physical Vita.
8. **Respect VitaGL's shader compiler prerequisite.** VitaGL's upstream README says a homebrew using it needs `libshacccg.suprx` extracted and decrypted on the user's console. Do not redistribute this firmware component. Show a clear diagnostic/help screen if it is unavailable.
9. **Do not enable VitaGL speedhack flags by default.** Its README explicitly warns several may cause crashes or glitches. Begin with correctness/debug/profiling builds; test each optimization separately and retain a known-good configuration.
10. **Do not implement the whole engine in one pass.** Work in small vertical slices with buildable commits, automated host tests, device tests, benchmark logs and an updated feature matrix.
11. **No fake success.** If the Vita toolchain, VitaGL link, `.vpk` packaging, shader compilation, Python/Cython cross-build or device launch cannot be verified, state exactly what failed and provide the captured log. Never say “tested on Vita” when only a host build or Vita3K test ran.
12. **Do not automatically fetch/execute arbitrary scripts from game packages.** Treat game files as untrusted input. Add path traversal checks, archive bounds checks, decompression limits, image dimension limits, and robust error handling.
13. **Keep third-party provenance clear.** Pin commits/tags, record source URL and license in `third_party/THIRD_PARTY_NOTICES.md`, and do not copy code without preserving its license/notice requirements.
14. **Avoid making the owner repeat decisions already recorded here.** Ask a question only when a technical decision genuinely blocks progress; otherwise choose a reversible, documented default.

## Required first action in every session

1. Read this `AGENTS.md`, `README.md` if present, and all relevant files under `docs/`.
2. Run `git status --short --branch` and inspect the existing tree before editing. Never overwrite existing user work.
3. Check the actual environment (`uname -a`, `cmake --version`, `git --version`, `echo "$VITASDK"`, `command -v arm-vita-eabi-gcc`, `vdpm status` when available). Do not reinstall a working SDK.
4. Check the pinned source versions and update `docs/UPSTREAM_BASELINE.md` with exact tags/commits and dates.
5. State the current milestone and its acceptance criteria in the response before doing substantial work.
6. Implement only the next incomplete milestone. Keep changes small and buildable.

## Source-of-truth documentation

Use the official documentation and code, not memory or third-party snippets, for API decisions:

### Ren'Py

- Documentation index: https://www.renpy.org/doc/html/
- Displayables and image cache: https://www.renpy.org/doc/html/displayables.html
- Transforms and ATL: https://www.renpy.org/doc/html/transforms.html
- Transitions: https://www.renpy.org/doc/html/transitions.html
- Layered images: https://www.renpy.org/doc/html/layeredimage.html
- Screens and screen language: https://www.renpy.org/doc/html/screens.html
- Screen optimisation/prediction: https://www.renpy.org/doc/html/screen_optimization.html
- Model-based rendering and shaders: https://www.renpy.org/doc/html/model.html
- Script language basics and `.rpy`/`.rpyc`: https://www.renpy.org/doc/html/language_basics.html
- Runtime lifecycle: https://www.renpy.org/doc/html/lifecycle.html
- File access (`renpy.list_files`, `renpy.open_file`): https://www.renpy.org/doc/html/file_python.html
- Save/load/rollback: https://www.renpy.org/doc/html/save_load_rollback.html
- Audio: https://www.renpy.org/doc/html/audio.html
- Configuration variables: https://www.renpy.org/doc/html/config.html
- Official engine source: https://github.com/renpy/renpy
- Official engine build system: https://github.com/renpy/renpy-build

### Vita / VitaGL

- VitaSDK setup: https://vitasdk.org/
- VitaSDK API documentation: https://docs.vitasdk.org/
- VitaSDK sample projects: https://github.com/vitasdk/samples
- VitaSDK package manager: https://github.com/vitasdk/vdpm
- VitaGL repository and README: https://github.com/Rinnegatamante/vitaGL
- VitaGL samples: https://github.com/Rinnegatamante/vitaGL/tree/master/samples

If documentation and code disagree, inspect the exact source tag/commit that is being built. Record the discrepancy rather than guessing.

## Architecture target

Keep these modules logically separate. The precise folder layout may evolve, but preserve these boundaries:

- `app/`: Vita application entry point, lifecycle, menus, game selection, error presentation.
- `platform/vita/`: VitaSDK filesystem, controller, audio, timers, threading, memory queries, suspend/resume and device services.
- `renderer/`: renderer-independent scene graph and drawing interface.
- `renderer/vitagl/`: VitaGL backend only; do not leak VitaGL calls into the game/runtime layer.
- `assets/`: virtual game filesystem, directory/RPA provider, image metadata, decoders, preprocessing manifest, persistent cache and runtime texture cache.
- `runtime/renpy/`: adapter/port of selected upstream Ren'Py functionality; keep changes isolated and documented.
- `runtime/python/`: Python runtime and Cython/C extension integration investigation and eventual port.
- `audio/`: audio abstraction, streaming, mixer and channel mapping.
- `input/`: Vita controls mapped to Ren'Py key/action semantics.
- `tools/asset_prep/`: host-side asset inspection/preprocessing tool, runnable on Windows/WSL independently of the Vita binary.
- `tests/host/`: unit tests for metadata, archives, image classification, cache keys and parsers.
- `tests/fixtures/`: small synthetic game fixtures with known expected output; never commit commercial game assets.
- `tests/device/`: reproducible Vita benchmark and test scenes.
- `docs/`: architecture decisions, upstream baseline, compatibility matrix, benchmark results and known limitations.
- `third_party/`: manifests or submodules with pinned revisions; do not vendor large upstream trees without a reason.

## Build environment and commands

Official VitaSDK guidance recommends WSL2 for Windows. The official setup currently documents a 2026.08 toolchain series; pin the version in CI and record the date. Do not blindly install `latest` in reproducible builds.

For a fresh Ubuntu/WSL2 environment, the basic host prerequisites are:

```bash
sudo apt update
sudo apt install -y git make cmake python3 python3-venv pkg-config build-essential
```

If VitaSDK is not already installed, follow the current official instructions. The documented Linux bootstrap flow is:

```bash
git clone https://github.com/vitasdk/vdpm
cd vdpm
./bootstrap-vitasdk.sh
```

Then configure the shell (recommended install prefix shown by VitaSDK):

```bash
export VITASDK=/usr/local/vitasdk
export PATH="$VITASDK/bin:$PATH"
```

Persist those exports in `~/.bashrc` only after confirming the actual installation path. Check:

```bash
vdpm status
arm-vita-eabi-gcc --version
cmake --version
```

Use VitaSDK's documented CMake toolchain file for the Vita build:

```bash
cmake -S . -B build-vita \
  -DCMAKE_TOOLCHAIN_FILE="$VITASDK/share/vita.toolchain.cmake"
cmake --build build-vita --parallel
```

The project must confirm the correct VitaSDK/VitaGL packaging and VPK commands from the current SDK samples/template rather than inventing them. Keep host tools and Vita cross-compilation in separate build directories. Do not run Ren'Py's official build bootstrap in the user's primary environment without reviewing it: its current build repository documents Ubuntu 24.04, significant system changes, root operations and security implications. Treat it as an upstream reference until a disposable VM/container is available.

VitaSDK packages such as `zlib`, `sdl2` and `libvita2d` are available through `vdpm`, but do not assume SDL2 is interchangeable with Ren'Py's current desktop SDL3 setup. Inspect which APIs the selected Ren'Py revision actually uses and choose/port the Vita platform backend deliberately. Do not add `libvita2d` to the main renderer if VitaGL is the chosen backend unless a separately justified use (for example, a simple bootstrap UI) is demonstrated.

## Rendering requirements

### First renderer proof of concept

Before attempting Ren'Py integration, implement a VitaGL scene renderer that can:

- Initialise and shut down VitaGL cleanly.
- Render a full-screen background and textured quads.
- Load PNG/JPEG test textures using a verified decoder path.
- Blend RGBA sprites correctly (including edge pixels and premultiplied/straight-alpha correctness tests).
- Draw ordered layers with an explicit z/order value.
- Batch compatible quads where possible; do not assume batching is automatically optimal—profile it.
- Apply position, anchor, scale, rotation, opacity and crop/UV rectangle transformations.
- Animate transforms using a monotonic clock, with deterministic tests independent of frame rate.
- Capture frame timing and resource statistics.
- Test screen-sized dissolve/fade through an offscreen target only after checking VitaGL framebuffer support and memory cost.

Benchmark at least 1, 10, 30, 60 and 100 visible layers; vary transparent pixel coverage, texture sizes and animated-layer count. Record FPS, median/p95 frame time, draw calls, texture switches, CPU time, texture uploads, main RAM and GPU/contiguous allocation estimates. Run on physical hardware; record Vita model/firmware and clock profile. Vita3K results must be labelled as emulator-only.

### VitaGL constraints

- VitaGL describes itself as an OpenGL subset wrapper translating calls to SceGxm with hardware acceleration. Never state that it is a complete desktop OpenGL or GLES 3.0 driver.
- Its README lists `libshacccg.suprx` (extracted/decrypted on the console) as a runtime prerequisite. Do not package or redistribute it.
- Build VitaGL using its documented `make install` process after confirming the repository revision and Makefile variables.
- During development, inspect available debug flags. Useful candidates include `LOG_ERRORS=1`, `HAVE_PROFILING=1`, `HAVE_DEBUGGER=1`, `DEBUG_GLSL_TRANSLATOR=1` and `HAVE_CUSTOM_HEAP=1`; verify the exact effect in the pinned source before using them.
- `HAVE_TEXTURE_CACHE=1` is described upstream as experimental texture file caching / swap-like behaviour. Evaluate separately and compare with our own cache; never rely on it for correctness or memory safety.
- Do not enable hack/speed flags (for example `DRAW_SPEEDHACK`, `BUFFERS_SPEEDHACK`, `INDICES_SPEEDHACK`, `TEXTURE_UPLOADS_SPEEDHACK`, `MATH_SPEEDHACK`) until correctness tests pass, because upstream warns they may cause crashes/glitches or disable features.
- Test all shaders on the actual console. The GLSL translator and runtime shader compiler are part of the platform risk, not a detail to defer to release.

### Ren'Py renderer compatibility

Ren'Py's model renderer represents drawing as models/meshes/textures/shader parts and composes shader source from named parts. Recent Ren'Py docs describe shader components such as `vertex_300` / `fragment_300`, GL properties, blend functions, framebuffers/render-to-texture and matrix properties. Do not assume VitaGL supports every such call or GLSL dialect.

Implement a capability table based on actual VitaGL runtime tests:

- basic textured quad and alpha blend;
- geometry transforms;
- multiple texture units;
- scissor/clip;
- framebuffer objects and render-to-texture;
- shader compilation and shader language subset;
- blend equations / separate blend functions;
- texture formats and maximum texture dimensions;
- readback (only if required);
- mipmaps and sampler states.

When a Ren'Py effect cannot be implemented faithfully, report it as unsupported or offer a documented fallback. Do not silently substitute a visually different effect while claiming compatibility.

## Asset ingestion, preprocessing and memory strategy

### Virtual game filesystem

Expose a read-only logical filesystem with operations equivalent to:

- enumerate files in the game directory and archives;
- check whether a logical path is loadable;
- open a logical path as a read-only stream;
- resolve loose files before/after archives according to upstream Ren'Py search semantics;
- keep logical game paths separate from physical Vita paths.

Ren'Py documents `renpy.list_files()`, `renpy.loadable()` and `renpy.open_file()` as the file-access surface for assets, including RPA archives. The port should preserve these semantics as much as practical. Start with loose directory files, then RPA archives. Build synthetic archives for tests and verify real archive versions from legally obtained sample games.

### Host-side preprocessing

The initial version of the preprocessing tool must be independent of Ren'Py execution. It should:

1. Scan loose files and, when implemented, files enumerated from RPA archives.
2. Identify image formats, dimensions, bit depth, animation, alpha presence and decoded-memory estimate.
3. Produce a report first; do not convert anything by default until the user chooses a profile.
4. Generate a per-game optimization manifest in the app cache, never inside the original game folder/archive.
5. Process one asset at a time with bounded memory; reject or safely handle huge/decompression-bomb images.
6. Hash original bytes and include all conversion settings, converter version and target profile in the cache key.
7. Reuse valid cached output; regenerate only assets whose source hash, relevant metadata or settings changed.
8. Keep a mapping from logical Ren'Py asset path to the optimized cached file.
9. Preserve original files and provide cache deletion/rebuild controls.
10. Log every conversion, skip, warning and failure with input/output dimensions, formats and byte sizes.

### Safe initial image policy

Do not implement “convert every image to JPEG quality 50 and resize by height” as the default. That damages some games and does not solve runtime texture residency by itself.

Use these initial rules, configurable per game/profile:

- Determine the game's virtual resolution and inspect Ren'Py `Image` properties such as `oversample`, `mipmap`, and image usage where available.
- For opaque photographic images with no alpha and no known zoom/pan/shader use, JPEG is an acceptable cache output. Start near quality 75 as an experimental default, not an invariant; compare visual quality and file size.
- For any alpha-bearing asset (character sprites, UI, particles, overlays), preserve alpha. Use PNG initially unless a tested alpha-capable alternative is demonstrably supported by the Vita decoder/renderer.
- Preserve images with unknown usage. Do not discard high-resolution details merely because vertical resolution exceeds 544 pixels.
- Images used with large zoom, pan, crop, oversampling, 3D/model meshes, shader sampling or map/panorama behaviour need extra source resolution or tiled/mipmapped treatment. Until the usage analysis is reliable, preserve them.
- Do not upscale small images.
- Preserve aspect ratio. A normal full-screen 16:9 image may be reduced to a 960x544-class output, but the policy must use both dimensions and the game's actual virtual canvas—not only vertical pixels.
- For sprites, investigate transparent-bound cropping (Ren'Py `Image(optimize_bounds=True)` behaviour) so transparent margins don't consume texture memory. Preserve the logical original canvas/offset so character placement does not change. Disable this optimization for shader inputs or other assets where the full rectangle is semantically significant.
- Do not introduce texture tiling in the first pass. Design metadata so large maps/panoramas can later be split into tiles with correct UVs, edge gutters and filtering.
- Preserve animated source assets or decode them explicitly with tested timing semantics; never flatten animation into one JPEG frame.
- Validate output with perceptual/image-diff tests and visual sample sheets. Keep a lossless/no-resize profile for compatibility diagnostics.

### Runtime memory policy

Maintain separate accounting for:

- file/cache bytes on storage;
- compressed source bytes in temporary buffers;
- decoded CPU surfaces;
- GPU textures/VRAM/physically contiguous allocations;
- framebuffer and offscreen render targets;
- audio buffers;
- Python/runtime/native heaps.

At runtime:

- Query actual free/total memory pools at launch and periodically in debug builds.
- Derive budgets from measured free memory with a safety reserve, not a fixed global constant.
- Pin currently visible textures; prioritise imminent next-scene/prediction assets; evict least-recently-used unpinned textures first.
- Avoid holding both full-size source decode and optimized decode simultaneously longer than necessary.
- Use streaming/worker decoding only after confirming Vita thread-safety and VitaGL upload-thread requirements.
- Keep CPU decode, GPU upload and rendering synchronization explicit.
- Add a debug overlay with current/peak RAM, texture bytes/count, cache hit/miss, decode/upload durations, evictions, draw calls and frame time.
- Treat transitions that need old and new scene buffers as an explicit memory cost and fall back safely when memory is insufficient.

## Ren'Py integration requirements

### Upstream source audit (mandatory before engine port)

Create `docs/UPSTREAM_AUDIT.md` and record:

- selected Ren'Py tag/commit and matching documentation version;
- `.rpy` parsing and `.rpyc` compiled script load path;
- init/early/init/label execution lifecycle;
- Python interpreter version and platform assumptions;
- every C/Cython extension required by the selected baseline;
- SDL version/use sites and the calls needed for display, events, audio, timers and threading;
- image decoder dependencies and image cache implementation;
- renderer abstraction and exact call sites to replace/adapt;
- filesystem and RPA archive interfaces;
- save/load/rollback serialization path;
- unsupported APIs or platform calls that require shims.

The official Ren'Py GitHub README states that the engine includes Cython and C modules. Its current master dependency list uses SDL3 development packages. The official `renpy-build` repository builds the listed official platforms and does not list Vita; it documents Ubuntu 24.04 and significant system/root setup. Use this as a build-system reference, not as proof a Vita target exists. Do not run privileged upstream setup scripts without a reviewed disposable build environment.

### Do not replace the language runtime prematurely

A real compatibility target needs more than tokenising `label`, `show` and dialogue lines. Released `.rpyc` scripts, Python statements, init ordering, screen language, dynamic image names, store variables, rollback and save serialisation all matter.

Before writing a custom interpreter, prove whether the upstream Python runtime and required Ren'Py Cython/native modules can be built and linked for Vita. Create the smallest possible Vita experiment that embeds Python, executes a script, imports a native extension, allocates/frees memory and calls a Vita function. Record binary size, startup time, memory and failures. If this is blocked, document options and ask for an explicit architecture decision rather than quietly building an incompatible toy VM.

### Initial supported-feature matrix

Track each feature as `not investigated`, `investigating`, `prototype`, `implemented`, `tested on Vita`, `known limitation` or `blocked`:

- compiled `.rpyc` script loading;
- loose files and `.rpa` archive access;
- labels, `jump`, `call`, `return`, `if`, `menu`, `pause`;
- dialogue, narration, character names, text interpolation and common text tags;
- `scene`, `show`, `hide`, image names and dynamic image substitution;
- displayables: `Image`, `Solid`, `Frame`, `Composite`, `Crop`, `Null`, `Fixed`, `HBox`, `VBox`, `Grid`, `Viewport` as scoped;
- common transforms and a useful subset of ATL (time, linear/ease, repeat, parallel, warpers and positional/alpha/scale/rotate properties as required by sample games);
- transitions: `Dissolve`, `Fade`, `MoveTransition`, `ImageDissolve` and common built-ins;
- screen language and actions, starting with say/menu/choice screens and common preferences;
- music, sound and voice channels;
- save/load and rollback;
- translation/language changes;
- custom Python code, creator-defined displayables/statements and third-party extensions;
- movie/FFmpeg, Live2D, 3D stage, model-based effects, custom GLSL, achievements, networking and platform-specific integrations.

Do not claim a full feature merely because a demo command looks similar. Add a fixture, expected behaviour and test result for each implemented feature.

## Phased implementation plan

### Phase 0 — Repository and feasibility audit

Deliverables:

- `README.md` explaining scope and setup.
- `docs/UPSTREAM_BASELINE.md` with exact versions/tags/commits.
- `docs/UPSTREAM_AUDIT.md` with the findings above.
- `docs/architecture.md` and `docs/feature_matrix.md`.
- A decision log for VitaGL/API, Python version, RPA/RPYC strategy and host tools.

Do not start broad engine porting in this phase. The audit should end with a go/no-go recommendation for embedding the selected Python and Cython runtime on Vita.

### Phase 1 — Minimal Vita application shell

Build an installable application using the current VitaSDK template/sample conventions. It must:

- start and shut down cleanly;
- initialise controller input and a monotonic timer;
- show a basic UI with a diagnostic/error screen;
- create a log file on the Vita storage;
- display VitaSDK/toolchain build metadata;
- package as a VPK using commands copied from a current official sample/template and verified by a device install.

### Phase 2 — VitaGL renderer spike

Implement the renderer proof of concept described above. Keep the test scene and diagnostic overlay. Benchmark and write `docs/benchmarks/renderer-baseline.md`.

### Phase 3 — Game scanner and asset preparation prototype

On the host, build a CLI that scans one user-selected Ren'Py game directory, reports images and likely memory footprint, and creates a deterministic cache for the safe image policy above. Initially support loose files; add RPA support after an upstream parser is selected and tested. The Vita app then reads the manifest and can display a cached test scene.

### Phase 4 — Python/Cython feasibility spike

Use upstream sources and pinned versions. Demonstrate embedded Python and at least one C/Cython extension on Vita. Do not proceed into Ren'Py subsystem integration until this milestone has a documented result.

### Phase 5 — Real Ren'Py runtime integration

Integrate upstream modules in dependency order, with a minimal real game fixture. Implement actual `.rpyc` load path and the filesystem abstraction. Preserve the upstream script/runtime semantics wherever possible.

### Phase 6 — Visual novel feature slices

Add one end-to-end feature at a time: dialogue/menu → image scene operations → transforms/ATL → transitions → music/sound → screens → save/load/rollback. Every slice must have host tests and a Vita test result.

### Phase 7 — Compatibility and performance hardening

Run a legally obtained, owner-supplied test corpus. Measure cold/warm load, first scene, image cache hit rate, memory high-water mark, frame pacing, long-session stability, suspend/resume and save/load. Use scalable profiles rather than promising every desktop game will fit.

## Testing and quality gates

- Host unit tests must run without VitaSDK when they concern pure metadata, image classification, hashing, cache manifests and synthetic archive parsing.
- Vita cross-build must be reproducible from a clean build directory.
- Keep compiler warnings enabled; treat new warnings as issues.
- Include tests for alpha-edge halos, rotated/cropped sprites, image bounds/offset correctness, repeated cache invalidation, corrupt files, corrupt archives, duplicate paths and path traversal.
- Test 16:9, 4:3 and portrait assets; test high-resolution images, transparent images, small images, unusual dimensions and animated formats.
- Device stress tests must include hundreds of asset load/evict cycles and at least a 30-minute session before calling memory handling stable.
- Record Vita model, firmware, overclock state, SDK and VitaGL commit, compiler flags, test game fixture commit and logs with every benchmark.

## First deliverable requested from the assistant

When the owner first starts the project, the first coding task is **Phase 0 plus the beginning of Phase 1/2**:

1. Inspect the repository and development environment.
2. Create or update the documentation deliverables in Phase 0.
3. Create a minimal VitaSDK/CMake project using official sample conventions.
4. Integrate VitaGL without speedhack flags.
5. Draw a background plus one RGBA sprite and support controller input to move/scale/fade it.
6. Add a simple benchmark mode that can draw a configurable number of layers and print timing/resource counters.
7. Build and package only if the SDK is configured. Report separately: host tests, Vita cross-build, VPK packaging, Vita3K run, and physical-device run.
8. Do not begin Python interpreter or Ren'Py engine integration until the renderer spike and upstream audit are committed and documented.

At the end of each task, report: files changed, exact commands run, pass/fail results, unverified items, next smallest task, and any decision needed from the owner.
