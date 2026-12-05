# Research notes and source map

Research snapshot date: 2026-11-07.

This document records the important points found in the official Ren'Py documentation, upstream Ren'Py repository, VitaSDK documentation and VitaGL README. The exact source tag/commit used by the project is pinned in `UPSTREAM_BASELINE.md`; the source-level findings are in `UPSTREAM_AUDIT.md`.

## Ren'Py documentation

The documentation index currently identifies itself as Ren'Py 8.5.4 documentation. The official Ren'Py home page observed during research describes 8.5.3 as the latest stable Ren'Py 8 release and 8.6.0 as a prerelease updated 2026-11-01. Treat this as a documentation/release mismatch: choose a concrete upstream tag/commit and its matching docs before integrating anything. Do not build against `master` merely because it is newest.

### Language and runtime

- `language_basics.html` describes the game directory as `game/`, scans `.rpy` and `.rpyc`, and says `.rpyc` is used when present without the matching `.rpy`. Release game compatibility must therefore include compiled script loading.
- `lifecycle.html` documents a boot parsing phase and ordering for common/game/libs/mod files, including early Python execution. Startup order matters for creator-defined statements, screens and warpers.
- `file_python.html` documents `renpy.list_files`, `renpy.loadable` and `renpy.open_file`; assets can reside in the game directory or RPA archive. These are the semantics a port's virtual filesystem should preserve.
- `save_load_rollback.html` describes saves as covering current statement, returnable statements, shown images/displayables, screens and their values, music, NVL text and changed Python store state. Rollback is not just restoring a dialogue index.

### Images and memory

- `displayables.html` says `Image(..., optimize_bounds=True)` can load only the non-transparent bounding box into GPU memory. It also documents `oversample` and mipmap behaviour.
- It notes image decode can take long enough to interrupt frame rate and explains Ren'Py's predictive image cache and eviction.
- The docs' rule of thumb is approximately 4 bytes per pixel in main memory and 4 bytes per pixel in video memory for cached image data, with overhead/implementation dependence. This is a useful conservative planning signal, not an exact Vita measurement.
- Supported image formats listed include AVIF, WebP, PNG and JPG (plus SVG vector images); the Vita port must implement only formats it can actually decode and must preserve alpha when required.

### Rendering

- `model.html` explains that Ren'Py's model renderer uses meshes, textures and named shader parts, and composes shader programs from those parts. It is significantly more than simple blitting.
- The docs expose shader variables, blend modes and GL properties. The Vita renderer must be validated against the exact functions and shader language required by real games.
- `transforms.html` documents built-in transforms and ATL for positioning, movement, zoom, rotation and timed animation.
- `transitions.html` documents scene transitions including dissolve, fade, pixellate, move and image-dissolve families.
- `layeredimage.html` describes assembling a displayable from component layers and attributes.
- `screens.html` and `screen_optimization.html` show that screens are interactive UI trees, may be evaluated multiple times/predicted, and rely on displayable reuse and prediction. A screen evaluation must not be treated as a one-off imperative event.

### Upstream engine and build system

- The official `renpy/renpy` repository says the engine uses Python modules written in Cython and C, and documents compiling native modules. The current moving `master` branch `pyproject.toml` observed during research specifies Python `>=3.12.8,<3.13`; this must not be assumed to describe the selected stable tag until checked.
- Current main-branch dependency instructions list SDL3 development packages. This does not prove Vita SDL3 compatibility. Do not simply assume the SDK's SDL2 port satisfies Ren'Py's current platform API.
- The official `renpy-build` project builds the official platform set it lists (Linux, Windows, macOS, Android, iOS and web); Vita is not listed. Its README documents Ubuntu 24.04 and a build setup with system/root changes and security implications. Use in an isolated environment only after reviewing it; it is not a ready-made Vita cross-build.

## VitaGL README

The VitaGL README identifies it as an open-source OpenGL driver/wrapper for Vita that translates a subset of OpenGL operations to SceGxm with hardware acceleration.

Important constraints and useful options from its README:

- A VitaGL homebrew requires `libshacccg.suprx` extracted and decrypted on the console. This is a user-provided system component, not something to bundle.
- Upstream build instruction: `make install`.
- Debug options include runtime error logging, CPU draw-call profiling, on-screen debugger, GLSL translator logging and custom heap diagnostics.
- Compatibility options include experimental features such as texture-size handling and uniform buffer object support. Verify their current status in the pinned version.
- Several speedhack flags are explicitly described as potentially causing crashes, glitches or disabled features. Do not use them in the initial benchmark baseline.
- `HAVE_TEXTURE_CACHE=1` is described as experimental file caching for textures unused for a long time, acting somewhat like swap to increase effective available memory. This should be an optional benchmark configuration, not an architectural dependency.
- VitaGL's repository contains samples; use them as API examples and pin the revision used. GitHub currently reports LGPL-3.0 and GPL-3.0 license files in the repository; inspect the license headers/notices of the exact source files used and review the distribution obligations before release.

## VitaSDK

The official VitaSDK website recommends WSL2 for Windows, describes `/usr/local/vitasdk` as the recommended install prefix, and documents the `vdpm` bootstrap flow. The site currently identifies the 2026.08 toolchain series. It documents a CMake toolchain file at `$VITASDK/share/vita.toolchain.cmake` and a Docker build example. Pin a dated toolchain/Docker tag for reproducible CI.

## Research URLs

- https://www.renpy.org/doc/html/
- https://www.renpy.org/doc/html/displayables.html
- https://www.renpy.org/doc/html/transforms.html
- https://www.renpy.org/doc/html/transitions.html
- https://www.renpy.org/doc/html/layeredimage.html
- https://www.renpy.org/doc/html/screens.html
- https://www.renpy.org/doc/html/screen_optimization.html
- https://www.renpy.org/doc/html/model.html
- https://www.renpy.org/doc/html/language_basics.html
- https://www.renpy.org/doc/html/lifecycle.html
- https://www.renpy.org/doc/html/file_python.html
- https://www.renpy.org/doc/html/save_load_rollback.html
- https://www.renpy.org/doc/html/config.html
- https://github.com/renpy/renpy
- https://github.com/renpy/renpy/blob/master/pyproject.toml
- https://github.com/renpy/renpy-build
- https://github.com/Rinnegatamante/vitaGL
- https://vitasdk.org/
- https://docs.vitasdk.org/
- https://github.com/vitasdk/samples
- https://github.com/vitasdk/vdpm
