# Ren'Py ↔ VitaGL / Vita SDL compatibility audit

**Date:** 2026-11-21. **Scope:** what the pinned Ren'Py 8.5.3 engine calls
in OpenGL (through `renpy.uguu`) and SDL2 (through `renpy.pygame`, `renpysound`,
SDL_image), checked against the code that actually runs on the Vita: VitaGL
`e119b3ec` (`source/`), the vdpm SDL2 2.32.8 Vita backend (`src/*/vita/`,
built without `SDL_VIDEO_VITA_PVR`), and the vdpm SDL2_image / FFmpeg builds.
Method: every call site in the engine source with its arguments, each one
read in the implementation. Static analysis, not device evidence; device
status per item is in the last column and in TEST_REPORT.

Owner's question that started it (2026-11-21): whether VitaGL was being modified as the work went on. No: VitaGL is used unmodified. Ren'Py expects desktop SDL + OpenGL ES
2; VitaGL implements a subset and the Vita SDL has no GL context. The gaps
are bridged in `renderer/vitagl/` (D-037). Of the device failures so far, two
were VitaGL gaps (colour renderbuffers 7ah, pixel-unpack buffers 7ap), one an
SDL-on-Vita gap (window surfaces 7av), the rest elsewhere (threads, timed
waits, HarfBuzz, FreeType I/O, a bridge mistake 7aw).

Legend: **FIXED** (bridged/worked around, with the section), **OK** (supported
as Ren'Py uses it), **HARMLESS** (unsupported, no visible effect), **LIMIT**
(unsupported, visible to some games; documented), **RISK** (unverified).

## 1. OpenGL calls made by Ren'Py's gl2 renderer

81 GL entry points are used (`renpy/gl2/*.pyx`); all required ones resolve
(phase 15, §7af). Behaviour with the arguments Ren'Py passes:

| Call / argument | VitaGL `e119b3ec` | Status |
|---|---|---|
| `glRenderbufferStorage(GL_RGBA8)` + colour `glFramebufferRenderbuffer` (`init_fbo`) | depth/stencil only | **FIXED** §7ah (texture-backed) |
| `glBindBuffer/BufferData(GL_PIXEL_UNPACK_BUFFER)`, `glUnmapBuffer` (every texture upload) | target not supported | **FIXED** §7ap (RAM emulation) |
| `glPixelStorei(GL_UNPACK_ROW_LENGTH)` + `glTexImage2D` | ignored by `glTexImage2D` | **FIXED** §7ap (row repack) |
| `glGetFloatv(GL_VIEWPORT)` (`u_viewport` uniform) | not answered; array left as is | **FIXED** §7ay (via `glGetIntegerv`) |
| `glDrawElements(GL_TRIANGLES, GL_UNSIGNED_INT, client pointer)` | 16/32-bit indices, client arrays | OK (device §7aq) |
| `glVertexAttribPointer(GL_FLOAT, client memory)` | supported | OK (device) |
| `glCopyTexImage2D(GL_RGBA)` / `glReadPixels` from the FBO | = `glReadPixels` + `glTexImage2D`; reads rows from the wrong end of a flipped FBO when y + h < FBO height | **FIXED** §7bd (bridge corrects y); my first audit marked it OK because text never takes this path |
| `glReadPixels(GL_RGBA, GL_UNSIGNED_BYTE)` (screenshots, 1-px tests) | supported | OK |
| `glTexImage2D(level > 0, NULL)` (`allocate_texture`), `glGenerateMipmap` | mip chain sized as the next power of two | **CHANGED** §7bd: `config.mipmap = False` on the Vita (NPOT tiles cost ~2.5x VRAM and exhausted the pools) |
| `glTexParameteri(GL_TEXTURE_MAX_LEVEL)` | `GL_INVALID_ENUM`, ignored | HARMLESS (mip count comes from `glGenerateMipmap`) |
| `glHint(GL_GENERATE_MIPMAP_HINT)` | not in the list, ignored | HARMLESS |
| `glGetFloatv(MAX_TEXTURE_MAX_ANISOTROPY_EXT)`, `glTexParameterf(..ANISOTROPY..)` | supported | OK |
| Texture wrap/filter values Ren'Py uses (`CLAMP_TO_EDGE`, `REPEAT`, `MIRRORED_REPEAT`, `NEAREST`, `LINEAR`, `LINEAR_MIPMAP_*`) | supported | OK |
| `glBlendEquation(Separate)`: ADD, SUBTRACT, REVERSE_SUBTRACT, MIN, MAX | supported | OK |
| `glBlendFunc(Separate)`, `glColorMask` | supported | OK |
| `glRenderbufferStorage(GL_DEPTH_COMPONENT24/16/…)` | supported | OK (FBO depth uses the global 4x MSAA, D-027) |
| `glEnable(GL_DEPTH_TEST)`, `glDepthFunc`, culling, `glFrontFace` (3D stage) | supported, but the FBO has no depth buffer (D-045) | LIMIT: 3D stage depth unsupported |
| `glGetIntegerv(FRAMEBUFFER_BINDING, RENDERBUFFER_BINDING, MAX_TEXTURE_SIZE, MAX_RENDERBUFFER_SIZE)` | supported | OK |
| Max texture size | 4096; launcher caps Ren'Py to 2048 (D-045, was 1024) | OK; larger images are tiled; tiled images as mesh children needed native patch 0002 |

### Shaders

Ren'Py composes GLSL from shader parts. The 11 built-in parts in
`renpy/common/_shaders.rpym` (solid, texture, dissolve, imagedissolve, mask,
alpha_mask, matrixcolor, alpha, blur, ftl, geometry) compiled and linked on
device in every combination phase 15 tried (12/12, §7af). **Not yet compiled
on device:** the 10 text shaders added in Ren'Py 8.2 (`typewriter`,
`dissolve`, `slowalpha`, `flip`, `zoom`, `jitter`, `offset`, `wave`,
`texture`, `linetexture`, `renpy/common/00textshader_ren.py`), used when a
game sets `config.default_textshader` or `{shader=...}`, and any custom
shader a game registers. VitaGL translates GLSL ES 1.00 to Cg at run time;
unsupported constructs fail at compile time and Ren'Py raises. **RISK** →
next diagnostics phase: compile every text shader on device.

## 2. SDL calls made by Ren'Py's pygame layer

| Area | Vita SDL 2.32.8 (no PVR) | Status |
|---|---|---|
| GL context (`SDL_GL_*`, 16 calls) | none in this build | **FIXED** D-037 (bridge onto VitaGL) |
| Window size (`SDL_CreateWindow`) | any size | **FIXED** D-037 (always the 960x544 screen) |
| `SDL_GetWindowSurface` / `UpdateWindowSurface(Rects)` (presplash) | NULL: VitaGL owns the display | **FIXED** §7av/§7aw (software surface shown through VitaGL); device pending |
| `SDL_CreateShapedWindow` / `SetWindowShape` (presplash with transparent corner) | no shaper: NULL | **FIXED** §7av (plain window) |
| `SDL_StartTextInput` → on-screen keyboard (`renpy.input`, name entry) | `sceImeDialog` common dialog | **FIXED** §7ay: swap now passes `has_commondialog` while the dialog runs; without it the keyboard is never drawn and the game waits forever. Device pending |
| Game controller (`SDL_GameController*`) | built-in mapping "PSVita Controller": ✕ = A, ○ = B, □ = X, △ = Y, L/R, sticks, Start/Select | OK (detected on device §7aq); input untested |
| Touch | front panel = direct touch → mouse events; rear = indirect, no mouse events | OK (untested) |
| Mouse cursor (`SDL_CreateColorCursor`, `SetCursor`, `ShowCursor`, `WarpMouse`) | no cursor drawing | HARMLESS (no pointer on the Vita) |
| Clipboard | none | HARMLESS (empty clipboard) |
| `SDL_SetWindowIcon/Title/Fullscreen/Position`, `Minimize/Maximize` | generic no-ops | HARMLESS |
| Display queries (`GetDisplayBounds`, modes) | one 960x544 mode | OK |
| `SDL_GetPowerInfo` | Vita backend | OK |
| Timers, threads, `SDL_Delay` | Vita backend | OK |
| `SDL_RWops` from Python files | generic | OK; per-read file I/O is slow on the Vita (see perf) |
| Audio: `SDL_OpenAudio(48000 Hz, AUDIO_F32, stereo)` with `obtained = NULL` | driver supports only S16; SDL converts; 48 kHz → main port | OK (opened on device; playback untested) |

### Images and media (SDL2_image, FFmpeg as built by vdpm)

| Format | Status |
|---|---|
| PNG, JPEG, BMP, GIF, QOI, SVG (nanosvg) | OK (decoders present; PNG/JPEG decoded on device) |
| WebP | OK: decodes exactly on device (launch self-check §7bc, lossy / alpha / lossless). My first audit said OK from the decoder merely being present; Methods then failed every WebP, which turned out to be the **heap running out** (§7bc, D-042), not the decoder |
| AVIF, JPEG XL, TIFF | **LIMIT**: stubs (`IMG_isAVIF` returns 0); a game shipping AVIF images fails to load them |
| Audio: Ogg Vorbis, Opus, MP3, FLAC, WAV, AAC | OK (FFmpeg decoders present) |
| Movies (WebM VP8/VP9/AV1, Theora, H.264) | **LIMIT**: no video decoders in the vdpm FFmpeg (NATIVE_BUILD) |

## 3. Platform behaviour outside GL/SDL that games hit

| Item | Status |
|---|---|
| Saves / persistent: `os.rename` onto an existing file fails on the Vita | OK: Ren'Py's `safe_rename` and persistent save already unlink and retry (Windows has the same rule) |
| newlib heap: VitaSDK default 128 MiB fixed while ~80 MiB user RAM stayed unused | **FIXED** §7bc / D-042: heap sized at start-up from free RAM, extended memory budget (`ATTRIBUTE2=12`), memory logged every 15 s in games |
| Image cache: `config.image_cache_size_mb = 400` (desktop) vs 96 MiB VitaGL CDRAM | **FIXED** §7ay / D-041: launcher default 48 MB (game's own setting still wins); effective value logged |
| Threads (audio, preloader, save scan) | OK after the CPython stack/condvar patches (§7ag, §7am) |
| `_ctypes`, `_ssl`, `_socket` absent | LIMIT: Steam API (logged, harmless), `renpy.fetch` / network features fail |
| Live2D (`dlopen` of Cubism), 3D models (`renpy.gl2.assimp`) | LIMIT: not built (D-034) |
| `OpenURL` / `webbrowser` | HARMLESS: nothing opens |

## 4. Performance findings (not failures)

- Font files: Ren'Py's FreeType streams read glyph data through Python file
  objects; on the Vita each read is a memory-card access (the launcher hit the
  same cost, §7at). Candidate fix: hand FreeType an in-memory copy of each font.
- `glCopyTexImage2D` in VitaGL is a full `glReadPixels` (GPU sync) per texture
  load (every image and text block passes through the FBO).
- Mipmaps cost +34 % texture memory and a downscale chain per texture.

## 5. Follow-ups, by expected impact

1. Device: Methods with the presplash fix (§7ax), then the next failure.
2. Diagnostics phase: compile all 10 text shaders (and the built-ins with each
   other) on device; record any GLSL the VitaGL translator rejects.
3. A second fixture: file images (PNG + JPEG + WebP), `menu` with the pad,
   `renpy.input` (on-screen keyboard), music + sound, save/load.
4. Measure memory during a real game (texture bytes vs the 48 MB cache).
5. Fonts in memory for Ren'Py (start-up and text speed).
