# Building the upstream engine's native layer for the Vita

This is the build for everything in Ren'Py that is not pure Python: 60
Cython/C modules (`renpy.display.render`, `renpy.gl2.*`, `renpy.text.*`,
`renpy.pygame.*`, `renpy.audio.renpysound`, ...) and the libraries they link.
Decisions: D-019 (static inittab), D-033 (display bridge), D-034 (module list
from upstream), D-035 (patches / overlays / stand-ins).

## One-time dependencies

```bash
export VITASDK=/usr/local/vitasdk PATH="$VITASDK/bin:$PATH"
B=$HOME/APP_DEV/Vita/build-cpython

# vdpm packages (2026-11-21 versions: ffmpeg 9.0.2-1, harfbuzz 14.5.0-1,
# sdl2_image 2.8.12-1, libwebp 1.6.0-1; pulls flac, lame, libogg, libvorbis,
# mpg123, opus). sdl2, freetype, libpng, libjpeg-turbo, zlib were present.
vdpm install ffmpeg harfbuzz sdl2_image libwebp

# fribidi is not packaged for the Vita: build 1.0.16 from the release tarball
# sha256 1b1cde5b235d40479e91be2f0e88a309e3214c8ab470ec8a2744d82a5a9ea05c
mkdir -p $B/deps && cd $B/deps
curl -LO https://github.com/fribidi/fribidi/releases/download/v1.0.16/fribidi-1.0.16.tar.xz
tar xf fribidi-1.0.16.tar.xz && cd fribidi-1.0.16
./configure --host=arm-vita-eabi --prefix=$VITASDK/arm-vita-eabi \
  --disable-shared --enable-static --disable-docs
make -C lib -j8 && make -C lib install

# HarfBuzz: vdpm's 14.5.0 self-deadlocks on Ren'Py's stream-backed fonts
# (TEST_REPORT 7an). Build 14.5.0 + the upstream fix into $B/deps (the SDK
# copy stays as it is; CMakeLists.txt links this archive by path):
tests/device/renpy_native/build_harfbuzz.sh
# VitaGL with the shader cache (D-045), pinned commit, into $B/deps:
tests/device/renpy_native/build_vitagl.sh
# Host check of the bug/fix: tests/device/renpy_native/hb_stream_deadlock_repro.c

# Cython pinned to upstream uv.lock (3.2.4); any host python3 works for
# *generating* C - the C is compiled against the Vita CPython 3.12 headers.
python3 -m venv $B/cyvenv-3.2.4
$B/cyvenv-3.2.4/bin/pip install cython==3.2.4 setuptools
```

## Every build

```bash
CPYTHON_BUILD=$B tests/device/renpy_native/build_renpy_native.sh
python3 tools/pack_renpy_zip.py
cmake --build build-vita --parallel
```

`build_renpy_native.sh` copies the pinned tree to `$B/renpy-native/src`,
applies `runtime/renpy/native_patches/*.patch`, runs upstream `setup.py
generate` with `RENPY_STATIC=1`, compiles each source once (shared helpers
such as `ftsupport.c` would otherwise collide), and writes
`librenpy_native.a` + `renpy_native_inittab.c`. A compile failure stops the
script and names the log.

`pack_renpy_zip.py` (CLI) ships: upstream `renpy/**/*.py`, the generated
`vc_version.py`, overlays from `runtime/renpy/overlay/`, `six` and `ecdsa`
from `uv.lock`-pinned wheels (cached in `$B/wheels`, sha256-checked), the
stand-ins from `runtime/python/vita_stdlib/`, and 3.12 bytecode for all of it.

## Host twin (fast iteration on the PC)

```bash
sudo apt install libsdl2-dev libsdl2-image-dev libavformat-dev libavcodec-dev \
  libswscale-dev libswresample-dev libharfbuzz-dev libfreetype-dev libfribidi-dev
CPYTHON_BUILD=$B tests/device/renpy_native/build_host_twin.sh
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy $B/host-python/bin/python3.12 -S \
  tests/device/renpy_native/run_host_twin.py $B/host-twin/site run_engine_import
```

Same generated C (the `*.c.dynamic` copies), same `renpy.zip`, pinned host
CPython 3.12.8, and `os` attributes the Vita lacks removed
(`VITA_MISSING_OS` in the runner; extend only from device evidence). Prints
the same `engine:` lines as the device. Not a device pass.

## Engine data (renpy.py, renpy/common, boot fixture)

```bash
# Host-twin runs of the pinned engine produce every compiled script:
SDL_AUDIODRIVER=dummy $B/host-python/bin/python3.12 -S \
  tests/device/renpy_native/run_host_twin.py $B/host-twin/site boot_game
SDL_AUDIODRIVER=dummy $B/host-python/bin/python3.12 -S \
  tests/device/renpy_native/run_host_twin.py $B/host-twin/site compile_modules
python3 tools/stage_engine_data.py      # -> $B/engine-data + vpk_files.cmake
# Optional: the exact device entry point under emulated device paths
SDL_AUDIODRIVER=dummy $B/host-python/bin/python3.12 -S \
  tests/device/renpy_native/run_host_twin.py $B/host-twin/site run_boot_fixture
# The picker's launch path (renpy_check.run_game) on a "user" game folder
SDL_AUDIODRIVER=dummy $B/host-python/bin/python3.12 -S \
  tests/device/renpy_native/run_host_twin.py $B/host-twin/site run_game
# Not SDL_VIDEODRIVER=dummy for these: no GL there, Ren'Py falls back to its
# software renderer and the run crawls.
```

## Stdlib bytecode

```bash
python3 tests/device/make_stdlib_zip.py --bytecode-python \
  $B/host-python/bin/python3.12 $B/host-python/lib/python3.12 $B/python312.zip
```

## Ren'Py 7 runtime (renpy7.bin, D-068)

Ren'Py 7.8.7 under CPython 2.7.18, in the second executable. Everything is
built under `build-cpython/r7/`; the pins are in `UPSTREAM_BASELINE.md`
("Ren'Py 7 runtime"). In order:

```bash
B=$HOME/APP_DEV/Vita/build-cpython
BASE=$B tests/device/cpython2/build_cpython2.sh       # host + Vita Python 2.7.18 (+ setuptools 41.2.0)
tests/device/cpython2/build_python27_zip.sh           # python27.zip: stdlib, Py2 packages, our site.py
VITASDK=/usr/local/vitasdk tests/device/renpy7_native/build_renpy7_native.sh   # librenpy7_native.a + inittab
tests/device/renpy7_native/build_host_twin7.sh        # python2-renpy7, the static host twin
tests/device/renpy7_native/pack_renpy7_zip.sh         # renpy7.zip: the engine's Python (R7-3)
# renpy/common compiled by 7.8.7 on the twin (needs WSLg for GL), then staged under r7/:
T="PYTHONHOME=$B/r7/host-python2 SDL_AUDIODRIVER=dummy $B/r7/host-twin/python2-renpy7 -S -B tests/device/renpy7_native/run_host_twin7.py $B/r7"
eval $T boot_game; eval $T compile_modules
python3 tools/stage_engine_data.py --twin $B/r7/host-twin --output $B/r7/engine-data \
    --fixture boot_game7 --prefix r7/ --variable RENPYVITA_R7_ENGINE_VPK_FILES
```

Other twin entry points: `run_boot_fixture` and `run_game` (renpy7.bin's own
entry points under the device's path model), and `play` with
`TWIN_GAME=<game folder>` (add `TWIN_AUTOPLAY=<steps>` to play it
unattended: the main menu's start button, then dismisses, with screenshots
in `r7/host-twin/shots`).

Then the usual CMake build links `renpy7.bin` and puts it in the VPK. Check
the engine on the twin:

```bash
PYTHONHOME=$B/r7/host-python2 SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  $B/r7/host-twin/python2-renpy7 -S -B tests/device/renpy7_native/run_host_twin7.py $B/r7 run_engine_import
```

The host needs the same dev packages as the Ren'Py 8 twin, plus nothing
else: Cython runs from its sdist under the host Python 2.

## Known limitations of this layer (2026-11-21)

- **SDL2 has no GL context.** The vdpm SDL2 is built without
  `SDL_VIDEO_VITA_PVR*`; Ren'Py's display cannot start until a GL path exists
  (next milestone).
- **Movies.** The vdpm FFmpeg is an LGPL `--disable-everything` build: audio
  decoders vorbis/opus/mp3/flac/aac/alac/ac3 are present; video decoders are
  only mpeg4/cinepak/svq1. Ren'Py movies are normally WebM (VP8/VP9/AV1):
  not decodable yet. Needs our own FFmpeg build later.
- `renpy.tfd` (file dialogs) and `renpy.gl2.assimp` (3D models) are not
  built; see D-034.
- `renpy/common/` (`.rpy`, fonts, images the engine loads as game data) is
  not shipped yet; it is needed before a game can boot.
- No `os.waitpid` (fixed via the subprocess patch), `_socket`, `_ssl`,
  `_ctypes`, `mmap`, `fcntl`, `_multiprocessing` in the Vita CPython. None is imported unconditionally by `renpy.import_all()`
  according to a static import-closure analysis; phase 14 checks that on
  hardware.
