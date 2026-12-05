# Architecture proposal

## Current implementation status (2026-11-07)

This document describes the target architecture. Only the following parts
exist today:

- `app/` — Vita shell and test loop (`app/app.c`, `app/main.c`).
- `platform/vita/` — VitaSDK logging, input, monotonic time, memory queries,
  file I/O, shader-compiler detection and a software error screen.
- `renderer/renderer.h` — renderer-independent 2D interface.
- `renderer/vitagl/` — fixed-function VitaGL backend with CPU-side batching,
  texture upload, transform/opacity/rotation, UV crop and statistics.
- `assets/` — `stb_image` PNG/JPEG loading for the spike.
- `tools/asset_prep/` — host-only Python inventory/report CLI.
- `tests/host/` — Python unit tests and a CMake `host_tests` target.

Not implemented: Ren'Py runtime, Python/Cython, `.rpyc`, `.rpa`, audio,
save/load, rollback, screens, transitions, virtual filesystem and on-device
game selection. See `docs/UPSTREAM_AUDIT.md` for the gate before engine work.

## Core principle

The product is a **platform port of Ren'Py**, not a new mini-engine that happens to parse some Ren'Py-looking commands. Prefer upstream Ren'Py code and semantics wherever a Vita port is technically possible. Keep the Vita-specific parts behind platform/renderer/filesystem/audio/input interfaces.

## High-level data flow

```text
User selects a game folder
        |
        v
Game scanner / validation
        |
        +------> metadata + source-file index
        |
        v
Asset preparation (host tool or on-device worker)
        |
        +------> persistent optimized cache (separate from original game)
        |
        v
Virtual game filesystem (loose files + RPA + cache remapping)
        |
        v
Ren'Py boot / init / .rpyc script loader / Python runtime
        |
        v
Ren'Py displayables, transforms, screens, transitions and state
        |
        v
Renderer abstraction
        |
        v
VitaGL backend -> SceGxm -> Vita GPU
```

Audio and controller input are separate platform services consumed by the runtime. Save data is stored separately from the original game and the asset cache.

## Key subsystems

### 1. App shell

Responsibilities: Vita app lifecycle, game directory selection, per-game settings, cache status, compatibility warnings, memory warning UI, logs and graceful shutdown. The shell must not parse Ren'Py scripts.

### 2. Platform abstraction

Provide interfaces for monotonic time, file I/O, storage paths, controller state/events, audio output, threads/synchronisation, memory pool information, suspend/resume and diagnostics. Implement Vita versions using VitaSDK. Avoid leaking Sce* symbols into the Ren'Py-facing layer.

### 3. Virtual filesystem

Primary input target: an **extracted Windows Ren'Py build**, whose root contains
`game/`, `renpy/`, `lib/` and a launcher `.exe`. The `.exe`, DLLs and `.pyd`
files are never executed or loaded; they are layout markers only. The host tool
inventories them read-only and flags game-specific native code. Android
APK/ZIP input is deferred (see `docs/DECISIONS.md` D-015), but the provider
interface should allow it later.

Use canonical logical paths with `/` separators. Support loose files first and add RPA providers. A provider returns a read-only stream, size when known, and metadata. A cache overlay can resolve an optimized image for a logical asset without altering the original asset. Prevent `..`, absolute-path escapes, duplicate/conflicting archive entries and unbounded decompression.

The design should preserve the semantics represented by upstream `renpy.list_files`, `renpy.loadable` and `renpy.open_file`, including archived files.

### 4. Asset preparation tool

Host-side tool is preferred for CPU-heavy image inspection/conversion. It reads a game read-only, inventories assets, produces a manifest and writes outputs under the application's cache directory. It also classifies the Windows build layout (`game/`, `renpy/`, `lib/`, launcher `.exe`, `.rpa`/`.rpyc`/`.rpy` counts) so an incomplete or unexpected package is visible before runtime work. The manifest key must include source content hash, original path, dimensions/alpha/animation metadata, virtual screen size, usage classification, output settings, tool version and target profile.

Do not use a filename-only cache key. Do not convert all assets blindly. Unknown image usage defaults to keep-original. The runtime must be able to bypass the cache for debugging.

### 5. Image/texture cache

Separate decoded CPU surface cache from GPU texture cache. Track both independently. The currently displayed image set is pinned. Optional prediction may pre-load likely upcoming images, but prediction queue length must be bounded by measured memory. Use LRU or another measured policy for unpinned entries. Cache entries must support deterministic eviction and re-decode.

Transparent-bound cropping is a candidate optimization, but store the original logical canvas size and crop offset so placement and transforms remain correct. Do not crop images used as full-size shader inputs unless the semantics are preserved.

### 6. Renderer API

Suggested renderer interface operations:

- initialise/shutdown and query capabilities;
- create/destroy texture from decoded pixel data;
- create/destroy render target (optional capability);
- begin/end frame and clear;
- submit sprite/quad with texture, UV, transform, tint/opacity, blend mode, clipping and z/order;
- apply supported transition/effect;
- flush or batch in a deterministic order;
- expose counters and frame timings.

Use a simple 2D quad path first. Keep the API expressive enough for transform matrices, texture UV crops, alpha, mask inputs and render-to-texture, but feature-gate operations that VitaGL cannot support.

### 7. Ren'Py runtime integration

First inspect actual upstream architecture. Do not invent a VM before proving that upstream CPython and required native modules cannot be ported. The compatibility layer will need to cover compiled script loading, init ordering, the Python store, images/displayables, screens, interactions/events, saves and rollback.

Keep an upstream patch set small and maintainable. Record each upstream file modified and why. Prefer platform interface implementations over invasive changes to cross-platform core logic.

### 8. Audio and input

Initially support common music, sound and voice playback, plus controller-driven equivalent actions for advance, skip, menu selection, confirm, back, history, save/load and preferences. Map Vita buttons through a configurable key/action map. Audio decoding/streaming formats need a separate compatibility inventory; defer movies and uncommon codecs until the main visual-novel path works.

## Important memory model

A 960x544 RGBA8888 image is 960 * 544 * 4 bytes = 2,088,960 bytes (about 1.99 MiB) before allocator/alignment overhead. Multiple copies of the same image can exist as source decode buffers, CPU surfaces, GPU textures, transition targets and cache entries. Treat that calculation as a pixel-size estimate, not an exact Vita allocation measurement.

Memory telemetry must identify where bytes live. A smaller JPEG file saves storage and may reduce I/O, but once decoded into RGBA it does not automatically reduce texture memory compared with another image at the same dimensions. Resizing, cropping transparent bounds with offset preservation, eviction and texture format selection affect runtime allocations.

## Asset scaling profiles

- **Compatibility / lossless:** do not resize or lossy-recompress; preserve original alpha and dimensions.
- **Balanced:** conservative downscale of confirmed screen-bound opaque art; preserve alpha art; configurable JPEG quality for opaque photographic content.
- **Storage saver:** more aggressive downscale/quality reduction, but never silently downgrade unknown-usage images or alpha-bearing assets.

The first milestone should implement inventory/reporting and a no-op cache manifest before enabling lossy conversion.

## External dependencies and risk boundaries

- VitaSDK and VitaGL revisions must be pinned.
- VitaGL's README documents a `libshacccg.suprx` prerequisite on the console. It is a user-supplied console component and must not be shipped by the app.
- VitaGL supports only a subset of OpenGL. Build a capability matrix from tests, not assumptions.
- VitaGL's optional texture cache is experimental and must be evaluated independently from the app's own texture cache.
- Ren'Py upstream engine code includes C and Cython native modules. Ren'Py
  8.5.3 uses SDL2 (not SDL3) and requires Python 3.12; platform portability
  must be demonstrated before engine integration.
