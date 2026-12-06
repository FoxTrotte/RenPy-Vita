# Compatibility and feature matrix

Status values: `not investigated`, `investigating`, `prototype`,
`implemented`, `tested on Vita`, `known limitation`, `blocked`.

"Implemented" means the code exists and cross-builds. It does **not** mean it
has been validated on a physical Vita. No row may be marked `tested on Vita`
until a reproducible device run is recorded in `docs/TEST_REPORT.md`.

## Ren'Py compatibility (upstream engine boots a synthetic fixture on device, §7aq)

| Area | Feature | Priority | Status | Notes / acceptance test |
|---|---|---:|---|---|
| Game format | Windows build layout (`game/`, `renpy/`, `lib/`, launcher `.exe`) | P0 | prototype | Host CLI detects and reports the canonical layout; the Vita virtual filesystem is not implemented. Windows binaries are never executed. |
| Launcher | Game picker (scan, icons from .exe, Ren'Py version, status, time played) | P0 | prototype | D-039/D-040, owner's mockup. Host-tested incl. rendered preview (§7ar, §7as); device run pending. |
| Game format | Loose game directory | P0 | prototype | The host inventory CLI scans `game/`; the Vita binary has no virtual game filesystem yet. |
| Game format | Windows PE/ELF native inventory | P0 | prototype | Host CLI reads headers only, classifies launcher/engine/game-specific binaries and flags game-specific native code. Never loads or executes them. |
| Game format | Windows engine replacement | P0 | not implemented | The Vita runtime must replace `renpy.exe`/DLLs; the renderer spike covers only graphics. |
| Game format | Game-specific native extension | P0 | known limitation | Requires a Vita rebuild from source; without source the affected feature is unsupported. |
| Game format | `.rpa` archives | P0 | prototype | Host reader parses RPA-1/2/3 headers, the zlib+pickle index, XOR obfuscation, prefixes and multi-segment entries without unpickling. Synthetic fixtures only; no real archive inspected. See `docs/RPA_FORMAT.md`. |
| Game format | Virtual filesystem (loose + archive) | P0 | prototype | Host provider merges loose files and `.rpa` members with upstream lookup order, NFC case folding and `cache/`/`saves/` exclusion; the asset CLI can inventory archive members with `--scan-archives`. Host-only; no Vita-side provider. See `docs/VFS.md`. |
| Game format | Android APK/ZIP input | P2 | not investigated | Deferred by D-015; add later behind the same virtual filesystem. |
| Script | Compiled `.rpyc` | P0 | prototype | Host reader validates the RPYC2 container (header, slots, zlib, digest), safely extracts `version`/`key` and the referenced `renpy.ast.*` class surface, and rebuilds an inert object graph (`--tree`) without unpickling. 585/585 official SDK files parsed; runtime loading not implemented. See `docs/RPYC_VALIDATION.md`. **C port reads containers on device** (2026-11-18, commit 3f000a5, `runtime/renpy/rpyc/`): phase 10 parses + decompresses a synthetic fixture and must reject a corrupt one; host-cross-checked (`tests/host/test_rpyc_reader_c.py`); **PASS on device** (§7w). Phase 11 unpickles a synthetic payload into the real `renpy.ast.Say`/`Menu` classes through a `renpy.*`-only whitelist and refuses an `os.system` payload: **PASS on device** (§7z). Phase 12 hands the whole container to upstream `renpy.script.Script.read_rpyc_data` and unpickles the slot through a whitelisted subclass of `renpy.compat.pickle.Unpickler`: **PASS on device** (§7ab). Phase 13 (**PASS on device**, §7ac) loads a fixture compiled by the pinned upstream parser itself, checks both slots (`TranslateSay` in slot 2, `Say` in slot 1) and proves the C reader rejects a decompression bomb at a 1 MiB cap. No statement is executed. |
| Script | `.rpy` compilation | P0 | not investigated | Needs the upstream parser/compiler path; source-only games are not supported yet. |
| Script | Source `.rpy` parsing | P1 | not investigated | Useful for dev/test; must match pinned Ren'Py. |
| Runtime | Game start-up (upstream `renpy.py` → `bootstrap` → `main`) | P0 | tested on Vita | D-038. **Synthetic boot fixture runs to `renpy.quit()` on device, exit 0 (§7aq)**; ≈ 87 s launch-to-scene at stock clocks (script load 26 s). Real games untested. |
| Runtime | Init/early/init ordering | P0 | prototype | Upstream code path; exercised on device by the boot fixture (`renpy/common` + fixture init, §7aq). No dedicated ordering fixture. |
| Runtime | `label`, `jump`, `call`, `return` | P0 | not investigated | End-to-end branch/return fixture required. |
| Runtime | `if`, `menu`, `pause` | P0 | not investigated | Branching and interactive choice fixture required. |
| Dialogue | Narration, character names, interpolation | P0 | prototype | One narration line with `{w}`/`{nw}` drawn on device by the say fallback (§7aq). Character names, interpolation, Unicode and text tags still need fixtures. |
| Images | `scene`, `show`, `hide`, image names | P0 | prototype | `scene` + `show ... at truecenter` drawn on device (§7aq). `hide`, tags, z-order and file images untested. Games drawn at twice the screen's resolution or more get half-size textures (D-063); on the device no out-of-memory failures in WaniGame (§7cf); Options > Images switches a game to full size (D-064). |
| Displayables | `Image`, `Solid`, `Frame`, `Composite`, `Crop`, `Null` | P0/P1 | prototype | `Solid` drawn on device (§7aq); texture uploads work through the bridge's pixel-unpack emulation (§7ap). `Image` from files untested. |
| Displayables | `Fixed`, `HBox`, `VBox`, `Grid`, `Viewport` | P1 | prototype | `Fixed` with a centred `Text` drawn on device (§7aq); others untested. |
| Transforms | Built-in placement/position properties | P0 | not investigated | Renderer has primitives, but Ren'Py displayables are absent. |
| ATL | `linear`, `ease`, time, repeat, parallel | P0/P1 | not investigated | Deterministic time-based tests at multiple frame rates. |
| ATL | zoom/rotate/alpha/crop/matrixcolor | P1 | not investigated | Renderer primitives exist; Ren'Py semantics absent. |
| Transitions | `Dissolve`, `Fade`, `MoveTransition` | P0 | prototype | `with dissolve` runs on device without error (§7aq; render-to-texture through emulated FBO colour buffers, §7ah). Visual correctness of the fade not separately checked; `Fade`/`MoveTransition` untested. |
| Transitions | `ImageDissolve`, pixellate, custom | P2 | not investigated | Shader/FBO dependent. |
| Screen language | say screen, choice/menu screen | P0 | not investigated | Interaction lifecycle tests. |
| Screen language | common buttons/actions/preferences | P1 | not investigated | Controller focus/selected/insensitive state. |
| Screen language | arbitrary custom screens/Python | P2 | not investigated | Requires real Python/runtime semantics. |
| Audio | Music, sound, voice channels | P1 | prototype | Ren'Py's own mixer (`renpysound`, ffmedia) on the SDK's SDL2 audio; music and sounds play in real games on the device (WaniGame, JustKissHerAlready, §7cf). Upstream mixer crash when channels are added while sounds play (overlapping sounds, movies): native patch 0006, D-066 (host reproduction and fix; device pending, §7ch). No fixture test of channels, fades or voice yet. |
| State | Save/load | P1 | prototype | Upstream `renpy.loadsave` runs unchanged; save and load on the PC twins (Butterfly Soup §7cy, Summertime Saga 21.0 §7dm). On the device Summertime Saga 21.0's save ran the 170 MiB heap out (§7dm): a save that fails with MemoryError now retries once with the rollback log trimmed to 32 steps, else the game goes on unsaved with a note (device pending). No save/load fixture test yet. |
| State | Rollback | P2 | known limitation | Upstream rollback; on the Vita a game's `config.rollback_length` above Ren'Py's default 128 is capped to 128 (Summertime Saga 21.0 asks for 512; §7dm, `RENPY_VITA_ROLLBACK_LENGTH`). |
| Rendering | Basic shaders / blend modes | P1 | prototype | Upstream GL2 shaders compile and draw on device (§7af, §7aq): solid, texture, dissolve paths. Other shader parts untested. |
| Rendering | Ren'Py model-based rendering | P2 | not investigated | Meshes, shader parts, uniforms and render-to-texture absent. |
| Platform | Gamepad-to-action mapping | P0 | prototype | Ren'Py's own controller bindings via SDL's game controller (d-pad focus, Cross select, Circle game menu, L rollback; Methods played with it on device, §7bp). The d-pad reaches buttons a hovered one makes insensitive (D-071, §7du; twins). Select opens the RenPy-Vita overlay (D-051; device pending, §7bq). |
| Platform | Touchscreen as mouse (tap, hold-and-drag, drag & drop) | P1 | implemented | SDL touch-to-mouse enabled by setting SDL_HINT_VITA_TOUCH_MOUSE_DEVICE (SDL 2.32.8 default bug, §7bq). Vita3K: tap and drag & drop pass on `tests/fixtures/touch_game`; device pending. Hover transitions no longer swallow taps (D-071, §7du; twins). |
| Platform | RenPy-Vita overlay (Select): Continue / Restart / Exit to menu | P1 | implemented | Vita3K self-test passes for all three (§7bq); relaunch into the picker needs the device (Vita3K does not implement sceAppMgrLoadExec). |
| Platform | Keyboard/text input | P2 | implemented | Vita system keyboard (sceImeDialog), pre-filled, opened with Triangle or by tapping the hint shown while an input is on screen; Cross submits (D-054). Keyboard opens on device (§7bx); Triangle-only + hint: twin and Vita3K pass, device pending. |
| Engine | Ren'Py 7 games (Python 2) | P1 | prototype | D-068: Ren'Py 7.8.7 under CPython 2.7.18 in a second executable (`renpy7.bin`). R7-1 tested on Vita: the hand-off works both ways and the Python 2 runtime passes its 15-check self-test, after a GIL fix (§7cm); R7-2: all 63 native modules of 7.8.7 and pygame_sdl2 build for the Vita and link into renpy7.bin, and the whole engine imports on the static host twin (§7cn); R7-3: the boot fixture and Echo (7.2.2) run on the twin through the device's entry points, offered on the Vita as a test (§7co); on the device Echo (7.2.2) plays from the picker, smoothly (§7cr: R7-3 exit met); Summertime Saga is too large for the Vita's memory (§7cq); the Select menu and keyboard work on Ren'Py 7 on the twin (§7cr); the engine itself follows (docs/RENPY7_PLAN.md). Ren'Py 7 games are still listed as unsupported. |
| Advanced | Movie/FFmpeg | P3 | prototype | VP8/VP9/Theora/H.264 decoders built in (D-055); hardware H.264 (D-058); other movies converted to H.264 on the Vita or a PC before the first start (D-059; device: conversion works, §7ca). Converted copies are drawn at their original's size (D-062, Vita3K pass; on the device they showed in a small window, §7cd). Movies inside .rpa archives, or among files nested too deep (D-061), are not converted yet. Ren'Py 7 games too since §7dr (host twin; device pending). MPEG-1/2 `.mpg` movies (South Scrimshaw) could not be opened at all until D-070: now decoded and convertible (host check with the Vita's codec list, §7ds; device pending). |
| Advanced | Live2D Cubism | P3 | not investigated | Deferred. |
| Advanced | 3D stage | P3 | prototype | `camera` with `perspective`, `zpos`, `zzoom` drawn on the twins (Twofold's intro, `perspective_check`, §7dt; the 7dh screen clip had cropped such layers away). `gl_depth` unsupported (no depth buffer, D-045). Device pending. |
| Advanced | Creator-defined statements/displayables | P3 | prototype | Run through upstream Ren'Py unchanged; WaniGame's drawing game (a `renpy.Displayable` drawing on `Render.canvas()`) ran on the device but uploaded an 8 MB canvas texture per stroke (1-4 s per frame, §7cj). D-067: canvases uploaded at half size in half-size games (patch 0008; host twin and Vita3K pass, device pending). No systematic coverage. |
| Advanced | Achievements, network, store integrations | P3 | not investigated | Likely unsupported initially. Python's `socket` module exists (CPython `_socket` over SceNet; offline answers for gethostname/gethostbyname of the own host, §7bu); desktop file dialogs (`_renpytfd`) answer as closed. |

## Ren'Py 7 games (renpy7.bin: Ren'Py 7.8.7 on Python 2.7.18, D-068)

Status for games made with Ren'Py 7.x (Python 2). Device evidence: Echo
1.01 (7.2.2), TEST_REPORT §7cr; Summertime Saga 0.20.16 (7.3.5) does not
fit in memory (§7cq). Ren'Py 6 games: not supported.

| Feature | Status | Notes |
|---|---|---|
| Listed as playable, started from the picker, back to the picker | implemented | R7-5 (§7cs); device: Echo via the test entry (§7cr) |
| Boot, `.rpyc` from 7.0-7.8 compilers, `.rpy` recompiled when out of date | tested on Vita | Echo; first start compiles once (minutes), later starts quick |
| First start prepared on a PC (`prepare-games.bat` / `.sh`: recompiled `.rpyc`, start caches) | prototype | D-073, §7dw: Echo and Summertime Saga 0.20 prepared and started on the Ren'Py 7 PC twin; renpy.org SDK run, Windows and device pending |
| Loose files and `.rpa` archives | tested on Vita | Echo (loose); RPA read by Summertime Saga before it ran out of memory |
| Images, text, say screen, transitions | tested on Vita | Echo |
| Music, sound | tested on Vita | Echo |
| Movies (VP8/VP9 software, Echo's intro) | tested on Vita | Echo |
| Converted movies, hardware H.264 | prototype | §7dr: the picker's movie question and the converted copies, drawn at their original's size; host twin pass. renpy7.bin has had eboot.bin's hardware decoder wrap since D-068. Device pending |
| Save, load | tested on Vita | Echo |
| Rollback, long sessions | not investigated | R7-6; Echo's heap reached 159 of 173 MiB |
| Select menu, system keyboard | prototype | twin (§7cr); device pending |
| Half-size images and canvases, deep files, presplash throttle, FontGroup ranges | not investigated | R7-4 |
| Games whose scripts cannot fit in memory | implemented | refused at start with the reason (§7cs) |
| Per-game Options (images, movies) | known limitation | Convert movies applies to Ren'Py 7 games since §7dr; Images has no effect on them until R7-4 |

## Phase 2 renderer spike

| Capability | Status | Evidence / limitation |
|---|---|---|
| VitaGL init/shutdown | implemented | Cross-build links; **runs on Vita** (2026-11-18, §7p): init, capabilities, proof frame. |
| Full-screen textured background | implemented | 960x544 target; **verified on Vita** (2026-11-18, §7p). |
| RGBA sprite with transparency | implemented | `stb_image` decode + straight-alpha blend; **verified on Vita** (2026-11-18, §7p), incl. 512x512 and 960x544 uploads. |
| PNG/JPEG decode | implemented | Spike formats only. No WebP/AVIF/GIF runtime decode. |
| Ordered layers | implemented | Painter's order; no explicit z buffer or depth test. |
| CPU-side quad batching | implemented | Batches by texture/blend; **measured on Vita** (2026-11-18): 100 layers + bg + overlay = 15 draws/frame at vsync. |
| Overlay text (stb_easy_font) | implemented | **Verified on Vita** (2026-11-18, §7p): ~11 text quads/frame drew within the 15-draw total; no font assets needed. |
| Position, anchor, scale, rotation | implemented | Rotation on CPU-generated quad vertices; **verified on Vita** (2026-11-18). |
| Opacity | implemented | Per-quad alpha; **verified on Vita** (2026-11-18). |
| UV crop | implemented | `u0/v0/u1/v1` in `RendererSprite`. |
| Time-based animation | implemented | Driven by monotonic clock; **verified on Vita** at 1-100 animated layers (2026-11-18). Automated frame-rate independence test still pending. |
| Frame timing + resource counters | implemented | Median/p95, draw calls, binds, texture bytes, GL pool counters; **verified on Vita** (2026-11-18); numbers in docs/benchmarks/renderer-baseline.md. |
| Multiple texture units | not investigated | Fixed-function single texture path. |
| Scissor/clip | not implemented | No clip rectangle in the renderer interface yet. |
| Framebuffer / render-to-texture | not implemented | Required before dissolve/fade transitions. |
| Shader compilation / GLSL subset | not investigated | VitaGL shader compiler not exercised by this app yet. |
| Premultiplied alpha | not implemented | Ren'Py uses `GL_ONE, GL_ONE_MINUS_SRC_ALPHA`; spike uses straight alpha. |
| Separate blend functions | not implemented | Only none/straight/premultiplied enum reserved. |
| Mipmaps / sampler states | not implemented | Linear filtering only. |
| Readback | not implemented | Not needed for the spike. |

## Execution model

| Path | Status | Notes |
|---|---|---|
| CPython 3.12 static port | prototype | 3.12.8 cross-builds and links (6.5 MiB static image). **Vita3K 0.2.1 PASS** (2026-11-09) and **physical Vita PASS** (2026-11-18, §7l). **Full pass inside the main application on hardware** (§7r/§7t): init 0.69 s in-process alongside VitaGL, correct Python compute, Cython store-delta check, 8 MiB allocator verify, no leak between phase start/end. |
| Reduced CPython build | not attempted | Frozen stdlib / stripped modules, still CPython semantics. |
| CPython + host precompilation | not attempted | Performance/size optimisation, not an interpreter replacement. |
| Ren'Py Cython extensions | prototype | **All 60 of 62 upstream native modules** (list from upstream `setup.py`, `RENPY_STATIC=1`, Cython 3.2.4 per `uv.lock`) cross-compile and link into the app together with SDL2, SDL2_image, FFmpeg, harfbuzz, freetype and fribidi (D-034, `docs/NATIVE_BUILD.md`). Not built: `renpy.tfd` (optional upstream) and `renpy.gl2.assimp` (Python stub, 3D models unsupported). Earlier: `pydict` PASS on device (§7l/§7t), `cslots`/`astsupport` via phases 11–13. First device run (§7ad): all 60 initialise on hardware; `import_all()` stopped on a missing `os.waitpid` (fixed by a CPython patch). Host twin: `import_all()` PASS. **Re-run PASS on device (§7ae): 60/60 modules, `import_all()` 10.84 s, 12.3 MiB heap.** |
| Display bridge (SDL2 GL context → VitaGL) | prototype | D-037: `renderer/vitagl/sdl_gl_bridge.c` wraps `SDL_CreateWindow` + 16 `SDL_GL_*` onto VitaGL under the stock SDL2. **PASS on device (§7af):** window, 58/58 required GL functions, visible frames at 60 Hz, 12/12 upstream shaders compile (~0.5 s each). Emulates FBO colour renderbuffers (§7ah) and pixel-unpack buffers / `UNPACK_ROW_LENGTH` (§7ap); **first textured Ren'Py scene on device (§7aq)**. |
| Movies (FFmpeg video) | prototype | Our FFmpeg 9.0.2 build adds VP8/VP9/Theora/H.264 decoders (D-055). Movies stopped at their first frame until `-fsingle-precision-constant` was removed from the native build (§7bv). Vita3K: `tests/fixtures/video_game` plays VP9/VP8/Theora/H.264 at 960x540 and VP9 at 720p with few drops; VP9 1080p drops most frames. Device (§7bw): no codec reaches 30 fps in software. H.264 up to 1280x720 in area decodes in hardware (SceAvcdec, `h264_vita`, D-058; Vita3K pass). Device §7cd: the decoder was never tried because loading SCE_SYSMODULE_AVCDEC fails (0x805a1000) on firmware 3.73; since D-062 the shared library is called directly: device §7cf, movies run on the hardware decoder, but only ~2 frames a second reached the screen (each cost the main thread ~70 ms). D-065: movie frames premultiplied as words (patch 0005), fastest copy out measured per decoder, a `movies:` line per 10 s. Device §7ch: two decoder streams are refused (0x80620802), so every movie fell back to software (3-9 fps). D-066: one stream again; YUV output when a self-test shows the hardware's YUV equal to the software decoder's. Device §7cj: the self-test passed on the hardware; a 960x540 24 fps intro decoded at 14.2 ms per frame (2.3 ms decoder, 9.1 ms copy out), all 200 frames shown, none dropped; the owner: much smoother. No AV1. |
| Alternative Python interpreter | not evaluated | C-extension ABI and exact semantics are major risks. |
| Upstream `renpy` package on Vita | prototype | `tools/pack_renpy_zip.py` packs the pinned pure-Python tree into a deterministic `renpy.zip`: 165 `.py` files plus 165 unchecked hash-based `.pyc` entries compiled by the pinned host CPython 3.12.8 (`tools/emit_pyc312.py`), so the console no longer recompiles the package on every launch. **PASS on device** (§7z): `renpy/__init__.py` executes on the Vita and reports `8.5.3.26051504+unofficial` / `script_version=5003000`; `renpy.object` and `renpy.ast` import; a payload unpickles into real `Say`/`Menu` through `runtime/python/renpy_check.py`, which refuses an `os.system` payload. Bytecode use is verified on device by `renpy.__file__` ending in `.pyc` (§7aa). No statement is executed. |
| Hybrid AOT + interpreter | not evaluated | Dynamic Ren'Py features limit whole-program AOT. |
| Custom Ren'Py-compatible VM | not started | Last resort; must be labelled reduced compatibility. |

## Compatibility reporting

For each test game, store a report containing the game-provided Ren'Py version
(if reliably detectable), selected runtime baseline, tested features,
unsupported operations, crashes, performance observations and whether the
result was tested on Vita or only in Vita3K. Do not infer compatibility from
the game title or file extension alone.
