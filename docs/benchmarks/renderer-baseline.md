# Renderer baseline benchmark

Status: **first hardware results recorded, 2026-11-18** (owner-run, physical
Vita). Measured by the automatic self-test sequence in
`RenPyVita-diagnostics.vpk`; see `docs/TEST_REPORT.md` §7p and
`docs/logs/2026-11-18/diagnostics-log.txt`. The plan below is retained for
later, longer, more controllable runs.

## Hardware results (2026-11-18)

| Field | Value |
|---|---|
| Vita model | not recorded (owner model unknown) |
| Firmware | 3.73 (`code=0x03730000`) |
| Overclock / plugins | none reported; stock clocks assumed, unverified |
| SDK / toolchain | VitaSDK 2026.08.1-1, `arm-vita-eabi-gcc` 15.2.0 |
| VitaGL commit | `e119b3ec158067725659a25b650ebb8f537d1e8f`, `LOG_ERRORS=1 HAVE_PROFILING=1`, no speedhacks |
| App commit | `a17e64a` ("Fix the queued-error misattribution that failed every texture upload") |
| Display mode | 960x544, `vglInit` returned 0 (no resolution clamp) |
| Test asset commit | built-in test assets (background 960x544 JPEG, 256x256 RGBA sprite, 256x256 opaque sprite, 512x512 JPEG photo) |
| Log source | `docs/logs/2026-11-18/diagnostics-log.txt` (owner-supplied, unmodified) |

Per-scene results (3 s per phase, stages 1–5 RGBA sprite, one in five layers
animated unless noted):

| Scene | Median ms | p95 ms | FPS | Draws | Sprites |
|---|---:|---:|---:|---:|---:|
| 1 layer | 16.66 | 16.70 | 59.9 | 15 | 3 |
| 10 layers | 16.66 | 16.70 | 59.9 | 15 | 12 |
| 30 layers | 16.66 | 16.70 | 59.9 | 15 | 32 |
| 60 layers | 16.66 | 16.70 | 59.9 | 15 | 62 |
| 100 layers | 16.66 | 16.71 | 59.9 | 15 | 102 |
| 100 layers, opaque | 16.66 | 16.71 | 59.9 | 15 | 102 |
| 100 layers, large tex (512²) | 33.35 | 50.03 | 27.1 | 15 | 102 |
| 100 layers, all animated | 16.66 | 16.71 | 59.9 | 15 | 102 |

Observations:

- **Vsync-limited, not renderer-limited.** The 16.66 ms median is exactly one
  60 Hz frame. Every scene through 100 layers — animated or not, RGBA or
  opaque — waits for the display rather than the GPU. Draw calls held at
  15/frame (background + ~100 batched sprites + overlay text) and CPU submit
  time at 2.4–3.1 ms throughout.
- **The 512x512 large-texture scene is a real cost:** exactly 2 vsync frames
  median with 3-frame (50 ms) spikes, ~27 FPS, while CPU submit stays the
  same — so the cost is fill rate/texture switching, not CPU.
- **Warm-up spikes are cold-start, not steady-state:** the first stats window
  of a fresh phase occasionally shows 27–11 FPS (shader-patcher/texture
  upload in flight); every subsequent window is steady. p95 within a 3 s
  phase is therefore dominated by the first seconds; longer windows needed
  for trustworthy p95.
- **Overlay text confirmed working on hardware:** draws=15 includes ~11
  `renderer_draw_text` quads/frame; the earlier suspicion that the overlay
  silently failed is resolved — it draws.
- **Memory state after init** (`ram_free` from the kernel; GL pools from
  `vglMemFree`). Two configurations measured on the same hardware:

  | | §7p: default `vglInit` | §7r: explicit pools (D-027) |
  |---|---|---|
  | user RAM free after init | 15.0 MiB (from 122.7 MB) | **93.0 MiB** (from 116.4 MB) |
  | CDRAM | 0 B reported free (117.4 MB pool) | 40.9 MiB free inside the 96 MiB pool |
  | PHYCONT | 0 B reported free | 24.0 MiB free (2 MiB pool taken) |

  The default configuration gives VitaGL nearly every free byte: its pool
  sizing is "all free memory minus threshold" (D-027). The explicit split
  (ram 12 / CDRAM 96 / phycont 2 / cdlg 1 MiB) keeps 93 MiB for the
  application - the requirement that let CPython run in-process in the same
  build - and reproduced the phase 1-8 benchmark numbers exactly, so the
  GL-pool shrink cost nothing measurable. The §7p numbers below are retained
  as the original measurement:
  - user RAM: 122.7 MB at launch → **15.0 MiB after VitaGL init**. The
    default `vglInit` threshold (0x1000000) makes VitaGL consume essentially
    all free user RAM for its pool. This is a *planning-critical* number:
    CPython needs several MiB of that same pool. A later build must switch to
    `vglInitWithCustomSizes`/thresholds and re-measure.
  - CDRAM: 117.4 MB at launch → **0 B reported free** (`gl_vram_free`
    72.9 MiB inside VitaGL's pool). Same conclusion: VitaGL dominates the
    allocation by default.
  - PHYCONT: 27.3 MB at launch → 0 B reported free (pool consumed).
  - Texture residency measured by the app: 4 textures, 3.5 MiB decoded
    (matches 2,088,960 + 262,144 + 262,144 + 1,048,576 bytes).

Risks to re-measure with the memory-tuned init: 100 large-textured layers,
transitions needing two full-screen buffers, and any scene where CPython and
the renderer compete for the same user pool.


## Purpose

Establish a reproducible baseline for the fixed-function VitaGL renderer spike
at native 960x544, and later compare it with a Ren'Py-compatible path. The
benchmark measures whether the Vita can sustain layered 2D composition before
any engine port is attempted.

## Scene definitions

The app runs these automatically in its self-test sequence, and also exposes
them through `Select` / `L3` for manual exploration:

| Scene | Visible layers |
|---|---:|
| 1 | 1 |
| 2 | 10 |
| 3 | 30 |
| 4 | 60 |
| 5 | 100 |

Each layer is a textured quad drawn over a full-screen background. By default
one in five layers animates; `R3` animates all layers. `R1` switches between
an RGBA sprite and an opaque sprite. `L1` switches to the 512x512 large
texture. `L/R` scales, `Square/Circle` changes opacity, `Cross` resets the
transform, `Triangle` toggles the overlay, and `Start` exits.

The automatic sequence additionally covers 100 layers with an opaque sprite,
100 layers with the large texture, and 100 layers with every layer animated.

## Metrics to capture per scene

- FPS over a stable window.
- Median and p95 frame time in milliseconds.
- Draw calls and texture binds per frame.
- CPU submit time (`submit_ms`).
- Texture count and texture bytes.
- `user_free`, `cdram_free`, `phycont_free`, `gl_vram_free`.
- Peak values over the run, not only the final sample.

The debug overlay shows most of these live. The app also writes a `stats:` and
`memory:` line to `ux0:data/RenPy-Vita/log.txt` every two seconds.

## Procedure

1. Install `RenPyVita-diagnostics.vpk` on a physical Vita with
   `libshacccg.suprx` already present in `ur0:data/` or `ux0:data/`.
2. Record Vita model, firmware, overclock state, VitaSDK version, VitaGL
   commit and build flags.
3. Delete `ux0:data/RenPy-Vita/log.txt` and `startup.log`, then launch the app.
4. The app now runs the whole sequence by itself — 3 s at each of 1, 10, 30, 60
   and 100 layers, then 2 s each with an opaque sprite, a large texture and all
   layers animated — and writes a `selftest: ---- summary ----` table before
   exiting. That table is the baseline; copy `log.txt` back and transcribe it.
5. `Select` aborts into manual control if you want to explore a scene by hand;
   `Start` exits early. Neither is needed for the baseline.
6. For a repeatable cold-boot number, run the whole thing again after a reboot.
7. A 30-minute session still needs the manual mode: abort with `Select` and
   leave it running on the 100-layer scene, recording the memory high-water
   mark and any eviction/upload failures.

Note: the phase timing is short (2–3 s each) because the goal is a quick
one-launch health check. If a number looks suspicious, re-run in manual mode and
capture 30 s at that scene, which is the longer measurement the older procedure
called for.

Each phase resets the frame-time window, so its median/p95 describe that phase
alone rather than the whole run.

## Required record

Every future result must include:

| Field | Value |
|---|---|
| Vita model / firmware | |
| Overclock / plugin state | |
| SDK / toolchain | |
| VitaGL commit | |
| VitaGL build flags | |
| App commit | |
| Scene / texture / animation | |
| FPS | |
| Median frame ms | |
| p95 frame ms | |
| Draw calls | |
| Texture binds | |
| Submit ms | |
| Texture bytes | |
| RAM free (min) | |
| CDRAM free (min) | |
| PHYCONT free (min) | |
| GL VRAM free (min) | |
| Notes / anomalies | |

## Interpretation rules

- Emulator results must be labelled `Vita3K only` and must not be presented as
  hardware performance.
- A single scene passing does not imply that 60/100-layer scenes are stable.
- Do not enable VitaGL speedhack flags to make a scene pass. Test each
  optimisation separately after correctness is established.
- If a scene exhausts memory, record the failure and the scene state; do not
  silently reduce layer count and report success.
