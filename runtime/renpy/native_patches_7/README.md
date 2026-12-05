# Vita patches to the Ren'Py 7.8.7 native sources (D-068, R7-2)

Applied by `tests/device/renpy7_native/build_renpy7_native.sh` to the scratch
trees in `build-cpython/r7/native/` (`patch -p1 -d native`, in name order;
paths start with `renpy/` for the Ren'Py tree, `pygame_sdl2/` for
pygame_sdl2). The pinned trees `r7/renpy-src` (tag `8.3.7.25031702`, which
is 7.8.7 under Python 2) and `r7/pygame_sdl2-src` are never modified.
Policy: D-035, as for the Ren'Py 8 series in `../native_patches/`.

Numbers 0001-0099 are the Ren'Py 8 patches of the same number, re-based on
the 7.x files (same change, the 7.x line numbers and context); their reasons
are in `../native_patches/README.md`. Numbers from 0101 exist only here.

| Patch | Upstream file (7.x) | Port |
|---|---|---|
| `0001-libhydrogen-vita-rng.patch` | `module/libhydrogen/impl/random.h` (+ `random/vita.h`) | Same content: the file is identical in both trees. |
| `0002-gl2draw-tiled-cached-texture.patch` | `renpy/gl2/gl2draw.pyx` | Re-done by hand: 7.x's `render_to_texture` has the same bug (`im.py` stores a tiled `Render` as `cached_texture`) without 8.x's mipmap lines around it. |
| `0003`, `0004`, `0005`, `0007` | `renpy/gl2/gl2texture.pyx` | Applied in order to the 7.x file (offsets only); every helper they call (`allocate_texture`, `mipmap_texture`, `loader.allocated`, `pgrender.transform_scale`) exists in 7.x with the same signature. |
| `0006-renpysound-channel-growth-lock.patch` | `module/renpysound_core.c` | Offsets only; the same unlocked `realloc` of `channels` is in 7.x. |
| `0008-render-canvas-half-size.patch` | `renpy/display/render.pyx` | Offsets only. Its divisions are true divisions: the 7.x modules are compiled with `--3str`. |
| `0101-ffmedia-ffmpeg9-api.patch` | `module/ffmedia.c` | 7.x only. 7.8.7 targets FFmpeg before 7.0; the app links 9.0.2. Upstream's own version-guarded replacements, from the 8.5.3 `ffmedia.c`; not its colour-space change. |
| `0102-gl2texture-python2-clock.patch` | `renpy/gl2/gl2texture.pyx` | 7.x only. 0004 and 0007 time uploads with `time.perf_counter()`, which Python 2 lacks; `renpyvita_seconds()` instead. |
| `0103-render-rtt-drawable-size.patch` | `renpy/display/render.pyx` | 7.x only (TEST_REPORT 7ct). `Render.render_to_texture` is documented to return a texture at the drawable size, blitted with `reverse = draw_to_virt` (the legacy GL renderer did); gl2 returns one at the virtual size, so a game following the documentation is scaled twice when the screen has fewer pixels than the game. For games with `config.gl2` off (7.4.4 and older) the result is wrapped at the drawable size again. Lake of Voices' portraits were twice their size and shifted on the Vita. |
| `0104-gl2texture-rtt-direct.patch` | `renpy/gl2/gl2texture.pyx` | 7.x only for now (TEST_REPORT 7ct). With `RENPY_VITA_RTT_DIRECT=1` (the launcher sets it) `from_render` draws into the new texture, attached to a framebuffer of its own, instead of the shared renderbuffer plus `glCopyTexImage2D`, which VitaGL serves with a GPU wait and a readback (7br). No mipmaps on that path: VitaGL builds them ahead of the queued draws. One framebuffer per texture size (last four). Taken only with VitaGL memory to spare and when the texture really got memory (`../native/renpyvita_gl_storage.h`): VitaGL reports neither failure, and drawing into a texture without memory powered the Vita off (7cu). Lake of Voices redraws portraits every frame: 3 fps before. |

Not ported: nothing; every Ren'Py 8 native patch has a 7.x counterpart.

Every patch is a `diff -u` against the state the previous patches leave
(not hand-edited hunks) and must apply with `patch --dry-run`
(`tests/host/test_renpy7_native.py`).
