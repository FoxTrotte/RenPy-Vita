# VitaGL capability matrix

Pinned VitaGL: `e119b3ec158067725659a25b650ebb8f537d1e8f` (2026-11-02).
Built with `LOG_ERRORS=1 HAVE_PROFILING=1`; no speedhack flags.

Status values: `used by spike`, `not exercised`, `planned`, `unsupported until
tested`. Every row marked "used by spike" is still **unverified on physical
hardware**.

## Why this file exists

VitaGL is an OpenGL-subset wrapper over SceGxm, not a complete desktop OpenGL
or GLES implementation. Ren'Py's model renderer composes shaders, uses FBOs,
multiple textures and specific blend equations. Each feature must be tested on
the console before the runtime depends on it.

## Current spike usage

| Feature | Status | Notes |
|---|---|---|
| Context/window creation via `vitaGL` | used by spike | `renderer_init` calls `vglInit`; device run not performed. |
| `glClear` / colour clear | used by spike | Per-frame background clear. |
| `glViewport` | used by spike | Native 960x544. |
| Orthographic projection | used by spike | Fixed-function matrix. |
| `glGenTextures` / `glBindTexture` / `glTexImage2D` | used by spike | RGBA8888 upload from decoded CPU pixels. |
| `GL_LINEAR` filtering | used by spike | No mipmaps. |
| `glTexParameteri` clamp/wrap | used by spike | Default wrap behaviour must be checked per texture. |
| `glEnable(GL_BLEND)` + `glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)` | used by spike | Straight alpha. |
| `glDrawArrays(GL_TRIANGLES)` | used by spike | CPU-generated quad vertices, no index buffer. |
| `glGetIntegerv(GL_MAX_TEXTURE_SIZE)` | used by spike | Logged at init and checked on upload. |
| `glGetIntegerv(GL_MAX_RENDERBUFFER_SIZE)` | queried | Logged only; no renderbuffer created. |
| `glGetIntegerv(GL_MAX_VIEWPORT_DIMS)` | queried | Logged only. |
| `glGetString` vendor/renderer/version/extensions | queried | Logged for the device report. |
| Texture destroy (`glDeleteTextures`) | used by spike | Shutdown path. |

## Features required by Ren'Py but not yet exercised

| Feature | Status | Risk / next test |
|---|---|---|
| Premultiplied alpha (`GL_ONE, GL_ONE_MINUS_SRC_ALPHA`) | planned | Required for Ren'Py parity. Add blend mode and edge-pixel test. |
| Separate alpha blend (`glBlendFuncSeparate`) | unsupported until tested | Needed by some effects. |
| Multiple texture units | not exercised | Required by model shaders and masks. |
| Scissor / clip rectangle | planned | Needed for viewports and screen clipping. |
| Framebuffer objects / render-to-texture | planned | Needed for dissolve/fade and transitions. Measure memory cost. |
| `glGenFramebuffers` / `glBindFramebuffer` | unsupported until tested | Verify VitaGL surface/FBO path first. |
| Shader compile/link | used by Ren'Py games on device | GLSL is compiled inside `glLinkProgram` (`VGL_MODE_POSTPONED`); a failed compile crashed there until patch 0004, now `GL_LINK_STATUS` is GL_FALSE and the compiler's errors are logged (TEST_REPORT 7di). |
| GLSL language subset | partly known | Translated to Cg by macros: `.p`/`.q` swizzles have no mapping, so the SDL GL bridge rewrites .stpq as .xyzw (`renderer/vitagl/glsl_fixup.c`, TEST_REPORT 7di). Other gaps are found per game from the logged compiler errors. |
| Uniform uploads / UBOs | unsupported until tested | Model renderer depends on uniforms. |
| Mipmaps / `glGenerateMipmap` | planned | Needed for zoomed/oversampled art quality. |
| Maximum texture dimensions | queried | Actual limit must be recorded from device log. |
| Non-power-of-two textures | used by spike implicitly | Verify on device; Ren'Py uses arbitrary dimensions. |
| Texture formats beyond RGBA8888 | not exercised | Compressed/565 formats are a possible memory optimisation. |
| Readback (`glReadPixels`) | unsupported until tested | Only if a feature requires it. |
| Depth/stencil | not exercised | Not needed for the 2D spike. |
| MSAA / multi-sample FBO | not exercised | Upstream has MSAA-related options; evaluate later. |
| `HAVE_TEXTURE_CACHE` | not enabled | Experimental upstream file-cache behaviour; must not be the primary memory strategy. |

## Speedhack policy

The following upstream flags are **not** enabled and must not be enabled to
make a benchmark pass:

`DRAW_SPEEDHACK`, `BUFFERS_SPEEDHACK`, `INDICES_SPEEDHACK`,
`TEXTURE_UPLOADS_SPEEDHACK`, `MATH_SPEEDHACK`.

Each may be evaluated only after correctness tests pass, one at a time, with a
recorded before/after comparison and a documented failure mode.

## Recording results

Add a row result only after a physical-device run. Include the app commit,
VitaGL commit, build flags, Vita model/firmware and the exact scene. Vita3K
results must be labelled as emulator-only and cannot satisfy a hardware gate.
