# Upstream Ren'Py audit (Phase 0)

Audited source: Ren'Py `8.5.3.26051504`, commit
`39895c1e017f0b36ffea2447d97eccd69d76ee1c` (2026-05-15).
All file references below are relative to that tree. This audit is a map of
what a Vita port must satisfy; it is **not** evidence that any of it has been
ported.

## 1. Version and runtime identity

- `renpy/versions.py` selects the `fix` branch version `8.5.3`, name
  "We Can Go to the Moon".
- `renpy/__init__.py` sets `script_version = 5003000`.
- `pyproject.toml` requires Python `>=3.12.8,<3.13`.
- The selected baseline is therefore a **Python 3.12 + Cython + C** runtime,
  not a pure-Python interpreter. This is the central portability risk.

## 2. Script compilation and `.rpyc` loading

Primary file: `renpy/script.py`.

- Compiled files begin with `RPYC2_HEADER = b"RENPY RPC2"`.
- After the header is a slot table. `read_rpyc_data` reads slot records
  (offset/length pairs) and decompresses the payload with zlib; the payload is
  a pickle. A trailing MD5 is used for validation.
- `Script.load_appropriate_file(".rpyc", ["_ren.py", ".rpy"], ...)` chooses the
  compiled file when appropriate, so released games that ship only `.rpyc` are
  a mandatory path.
- `load_appropriate_file` also handles `.rpymc`/`.rpym` module files.

Implication: a compatibility implementation must reproduce the exact upstream
slot/pickle/zlib format for the pinned release. Parsing `.rpy` text is not a
substitute. Because the pickle stream references engine classes, a real port
needs the upstream runtime or a validated object-graph loader.

## 2a. Windows binaries vs portable game data

Published Windows builds mix portable and non-portable files:

- `renpy.exe`, `*.dll` and `lib/**/*.pyd` are x86/x64 PE binaries for the
  Windows platform layer. They cannot be loaded or executed on an ARM Vita.
- `game/**/*.rpyc`, `game/**/*.rpa` and game assets are the portable payload.
  `.rpyc` is the RPYC2 zlib+pickle format, not a PE executable.
- A game-specific `.pyd`/`.dll` under `game/` or `lib/` is native code. It
  requires a Vita rebuild from source; otherwise the feature is unsupported.

The project therefore replaces the Windows engine rather than rewriting or
emulating its PE binaries. The host inventory tool reads PE/ELF headers only
to classify binaries and flag game-specific native code; it never loads them.
See `docs/DECISIONS.md` D-016 and `docs/EXECUTION_STRATEGY.md`.

## 3. Init, boot and label lifecycle

Primary files: `renpy/main.py`, `renpy/script.py`, `renpy/lifecycle.py`,
`renpy/config.py`.

- Boot parses `common/`, the game directory, `libs/` and `.mod` files, then
  executes `init` blocks in order, followed by `init python`, labels and the
  main interaction loop.
- `init` ordering, `config.start_callbacks`, early/late init and
  creator-defined statements all depend on the Python store and on Python
  execution order.
- Save/rollback state includes the current statement, return stack, shown
  displayables, screens, music and changed store variables.

Implication: a hand-written interpreter that only understands `label`,
`show`, `scene` and dialogue would break on real games even before custom
Python is considered.

## 4. Native modules and dependencies

`src/Setup` lists the compiled extensions. The significant groups are:

- core: `_renpy`, `renpy.cslots`, `renpy.pydict`, `renpy.lexersupport`,
  `renpy.astsupport`, `renpy.style`, `renpy.encryption`;
- display/GL: `renpy.display.matrix`, `renpy.display.render`,
  `renpy.display.accelerator`, `renpy.uguu.gl`, `renpy.gl2.gl2mesh*`,
  `renpy.gl2.gl2draw`, `renpy.gl2.gl2texture`, `renpy.gl2.gl2shader`,
  `renpy.gl2.gl2uniform`, `renpy.gl2.assimp`;
- SDL bindings: `renpy.pygame.surface`, `display`, `event`, `image`,
  `transform`, `draw`, `gfxdraw`, `key`, `mouse`, `joystick`, `controller`,
  `power`, `scrap`;
- text: `renpy.text.textsupport`, `renpy.text.texwrap`,
  `renpy.text.ftfont`, `ftsupport`, `ttgsubtable`;
- audio: `renpy.audio.renpysound`, `renpy.audio.filter`, plus `ffmedia.c`;
- optional/advanced: `renpy.gl2.live2dmodel` (`live2dcsm.c`), assimp.

External libraries referenced by the build include SDL2, SDL2_image, FFmpeg,
FreeType, HarfBuzz, FriBidi and assimp. Each is a separate Vita portability
question; none should be assumed available.

**Import-chain finding (2026-11-18, host probe).** `import renpy.ast` needs,
on top of the pure-Python tree, only `renpy.cslots` and `renpy.astsupport`
(both cpython-level Cython) plus a generated `renpy/vc_version.py`. The
order matters: `renpy.object` must be imported before `renpy.ast`, because
`renpy/parameter.py` subclasses `renpy.object.Object` while its module body
executes; importing `renpy.ast` first fails with
`module 'renpy' has no attribute 'object'`. `renpy/__init__.py` imports
`renpy.compat.pickle`, `site` and `platform` but no other native module, so
the real upstream package can run on the device long before the display,
audio and text extensions are ported. The device phase 11 follows exactly
this order (`runtime/python/pyhost.c`).

## 5. SDL usage and platform boundary

- Ren'Py 8.5.3 uses **SDL2**, through its vendored `renpy.pygame` Cython
  bindings. This is not the SDL3 setup used by later mainline development.
- Required surfaces include display/window creation, event pumping, joystick
  and controller handling, image loading, timing, threads and audio.
- VitaSDK provides an SDL2 port, but its available API surface and behaviour
  must be compared against the exact calls Ren'Py makes. Do not equate the
  package's presence with compatibility.

## 6. Filesystem and `.rpa` archives

Primary file: `renpy/loader.py`.

- `index_archives()` builds the logical file index from loose files and RPA
  archives.
- Recognised archive magics:
  - RPA v1: `b"\x78\x9c"` (zlib-compressed index);
  - RPA v2: `b"RPA-2.0 "`;
  - RPA v3: `b"RPA-3.0 "` with an XOR-obfuscated index.
- `load_from_archive(name)` serves archive members; it is registered in
  `file_open_callbacks`.
- The public semantics to preserve are `renpy.list_files`,
  `renpy.loadable` and `renpy.open_file`.

Implication: the Vita asset provider must resolve loose files and archives in
the same order and with the same path normalisation as upstream. It must be
read-only and must reject traversal, duplicate/conflicting entries and
unbounded decompression.

Status: a host-side reader exists in `tools/rpa/` (`docs/RPA_FORMAT.md`) and a
merged namespace in `tools/vfs/` (`docs/VFS.md`). The provider reproduces
loose-before-archive ordering, NFC case folding for loose files, descending
archive search order and `cache/`/`saves/` exclusion. It is host-only: there is
no Vita-side provider, no translation-prefix search and no streaming file
object. No real game archive has been inspected.

## 7. Image decode and cache

- `renpy/display/pgrender.py` defines `safe_formats = {"png", "jpg", "jpeg",
  "webp"}` and uses SDL2_image (`IMG_Load_RW`) for decoding.
- `renpy/display/im.py` implements displayables, prediction and the image
  cache; `Image(..., optimize_bounds=True)` can upload only the non-transparent
  bounding box.
- Ren'Py uses premultiplied alpha internally; blend setup in
  `renpy/gl2/gl2draw.pyx` includes
  `glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)`.
- The image cache separates decoded surfaces from GPU textures and performs
  predictive preloading and eviction.

Implication: the renderer spike uses straight-alpha blending
(`GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA`) as a first correctness baseline. A
future Ren'Py-compatible path must support premultiplied alpha and validate
edge pixels on hardware. `stb_image` PNG/JPEG decoding is a spike choice, not a
claim of WebP/AVIF support.

## 8. Renderer

Primary files: `renpy/gl2/gl2draw.pyx`, `renpy/gl2/gl2shader.pyx`,
`renpy/gl2/gl2texture.pyx`, `renpy/display/render.pyx`.

- The model renderer draws meshes with textures and composed shader parts.
- It queries `GL_MAX_TEXTURE_SIZE`, creates framebuffers/renderbuffers, and
  uses FBO render-to-texture for transitions and effects.
- Shader source is composed from named vertex/fragment parts and compiled at
  runtime; uniforms, GL properties and blend functions are part of the model.
- This is far beyond fixed-function textured quads.

Implication: VitaGL's fixed-function path can prove basic 2D composition, but
Ren'Py model-based effects, custom shaders and some transitions remain
unproven until a capability matrix is measured on hardware.

## 9. Save/load

Primary file: `renpy/loadsave.py`.

- Saves are ZIP files written with `zipfile.ZipFile(..., ZIP_DEFLATED)`.
- Entries include `screenshot.png`, `extra_info`, `json`, `renpy_version`,
  `log` and `signatures`.
- The `log` entry contains the pickled rollback/log state; signatures are
  generated through `renpy.savetoken`.
- Metadata access (`renpy.slot_json`, `FileJson`) relies on the `json` entry.

Implication: save compatibility depends on the Python object model and on the
same pickle classes. A C-only reimplementation cannot honestly claim save
compatibility.

## 10. Audio

Primary files: `renpy/audio/renpysound.pyx`, `renpysound_core.c`,
`ffmedia.c`.

- Music, sound and voice channels are mixed by a native audio backend.
- FFmpeg is used for compressed media decoding.
- Vita audio output, streaming, looping, fade and suspend/resume behaviour must
  be implemented deliberately; this is not covered by the renderer spike.

## 11. Platform calls requiring shims

- Window/display creation and swap.
- Event loop, controller/joystick mapping and text input.
- Monotonic timing and frame pacing.
- Threads, locks and condition variables.
- Filesystem paths and case behaviour.
- Audio device and decoder integration.
- Power/suspend/resume notifications.
- Native module loading (`.so`/`.pyd` equivalent) and Cython ABI.

## 12. Go / no-go recommendation

**Conditional go for a Python/Cython feasibility spike; no-go for writing a
custom Ren'Py-like VM as the first choice.**

Reasoning:

1. The engine's semantics are inseparable from CPython, the pickled `.rpyc`
   object graph, the Python store, screens and rollback. A small parser would
   not run released games.
2. Ren'Py 8.5.3 requires Python 3.12 and a substantial set of Cython/C
   extensions plus SDL2, FFmpeg, FreeType, HarfBuzz and FriBidi. Porting all of
   that is a large, uncertain effort.
3. Therefore the next gate is a minimal Vita experiment that embeds CPython
   3.12, imports one native extension, allocates/frees memory, calls a Vita
   function and reports size/startup/memory. Only if that succeeds should
   Ren'Py subsystem integration begin.

   *Status 2026-11-09:* CPython 3.12.8 cross-builds and links; `renpy.pydict`
   cross-compiles and links and passes a host import test. The gate is not
   passed until the probe runs on a Vita or Vita3K and reports startup,
   memory and a successful `import renpy.pydict`. The pinned tree has 55
   `.pyx` files, so module-by-module cross-build coverage is also open.
4. If CPython is blocked, the owner directive is to keep pursuing game
   execution through the ordered fallback ladder in
   `docs/EXECUTION_STRATEGY.md`, not to abandon the runtime goal. A custom VM
   remains the last resort and must be labelled reduced compatibility.
5. Until then, the renderer spike and asset inventory tool are useful,
   independently testable deliverables, not evidence of game compatibility.

## 13. Open questions for the owner (only if the spike blocks)

- If CPython 3.12 cannot be built for the Vita toolchain within acceptable
  size/memory, choose between: (a) a reduced Ren'Py subset with an explicitly
  reduced compatibility claim, or (b) stopping the runtime port and keeping
  the project as an asset/renderer toolkit.
- If SDL2 on Vita is insufficient, decide whether to implement a custom
  platform backend against Ren'Py's `renpy.pygame` interface or to target a
  different upstream baseline.

## 14. Ren'Py 7.8.7 (R7-0, 2026-11-27; D-068)

Tree: tag `8.3.7.25031702` (see UPSTREAM_BASELINE) under CPython 2.7.18.

- **Native modules.** `module/setup.py` declares the same core set as 8.5.3
  plus what 8.5.3 later dropped or moved: the legacy renderer `renpy.gl.*`
  (5 modules: `gldraw`, `gltexture`, `glenviron_shader`, `glrtt_copy`,
  `glrtt_fbo`), `renpy.compat.dictviews` (Python 2 only), `_renpybidi` and
  `_renpytfd` (8.5.3: `renpy.text.bidi`, `renpy.tfd`), and
  `renpy.gl2.live2dmodel` (optional). It lacks 8.5.3's `renpy.cslots`,
  `renpy.astsupport` and `renpy.gl2.gl2uniform`. `renpy.pygame.*` (21
  modules in 8.5.3) is the separate pygame_sdl2 here: 23 modules including
  `font`, `mixer`, `mixer_music` and `render`. The exact list comes from
  running `setup.py` under host Python 2 with `RENPY_STATIC` in R7-2 (several
  `cython(` calls span lines).
- **Renderer.** Games older than 7.4.5 get `config.gl2 = False`
  (`renpy/common/00compat.rpy`), which only stops gl2 being *required*:
  `renpy/display/core.py` still tries `gl2`, `angle2`, `gles2` before `gl`,
  `angle`, `gles`. The legacy modules are built but our GL work targets gl2.
- **Files our native patches and launcher hooks touch**, against 8.5.3:
  `libhydrogen/impl/random.h` identical (patch 0001 applies as is);
  `gl2draw.pyx` (0002), `gl2texture.pyx` (0003-0005, 0007),
  `renpysound_core.c` (0006, mixer race present here too), `render.pyx`
  (0008), `ffmedia.c`, and the hooked `im.py` (IMAGE_HALF), `video.py`
  (MOVIE_SCALE, MOVIE_STATS), `presplash.py`, `text/font.py`
  (FONTGROUP_RANGES) and `loader.py` (TOLERANT_WALKDIR, DEEP_LOADER) all
  differ and are ported one by one (R7-2, R7-4). Paths: `src/` -> `module/`.
- **Python 2 packages imported at start-up.** `renpy/compat/__init__.py`
  imports python-future (`future.standard_library`, `future.utils`,
  `builtins`); `builtins` imports `future.backports.misc`, which imports
  `socket`, so the Vita's Python 2 needs `_socket`. Module-level `import
  subprocess` in `bootstrap.py`, `editor.py`, `display/tts.py`; no other
  socket/fcntl/select users at module level.

