# Third-party notices and provenance

This file records third-party components referenced or vendored by RenPy-Vita.
It is not legal advice. Preserve upstream licence files when redistributing.

RenPy-Vita itself is licensed under the GNU General Public License v3.0 or
later (`LICENSE`): the app links GPL x264/FFmpeg and LGPL-3.0 VitaGL.

## Vendored source

### stb headers

Location: `third_party/stb/`.

| File | Version | Upstream | Licence |
|---|---|---|---|
| `stb_image.h` | v2.30 | https://github.com/nothings/stb | Public domain / MIT-0 (dual option in header) |
| `stb_image_write.h` | v1.16 | https://github.com/nothings/stb | Public domain / MIT-0 |
| `stb_easy_font.h` | v1.1 | https://github.com/nothings/stb | Public domain |

Recorded upstream revision: `4e9b368bfc071e97206ea5c6adba68dd0cbf8897`.
Vendored file SHA-256:

```text
594c2fe35d49488b4382dbfaec8f98366defca819d916ac95becf3e75f4200b3  stb_image.h
cbd5f0ad7a9cf4468affb36354a1d2338034f2c12473cf1a8e32053cb6914a05  stb_image_write.h
7b48b52a316477766c0a7a096b33a29bcbd847b6fab4fabd32bb3fdb7cea1a60  stb_easy_font.h
```

`stb_image` is used by the renderer spike for PNG/JPEG decode only. It is not
used by the host asset-prep tool. Since D-040 it also decodes game icons in
the launcher (PNG images inside a game's .exe, loose window icons).

### Montserrat (launcher UI font)

Location: `assets/fonts/` (shipped in the VPK as `app0:fonts/`).

| File | Version | Upstream | Licence |
|---|---|---|---|
| `Montserrat-ExtraBold.ttf` | v7.222 | https://github.com/JulietaUla/Montserrat (tag `v7.222`, `fonts/ttf/`) | SIL Open Font License 1.1 |
| `Montserrat-Bold.ttf` | v7.222 | same | SIL Open Font License 1.1 |
| `Montserrat-OFL.txt` | v7.222 | `OFL.txt` at the same tag | the licence text, shipped alongside |

Fetched 2026-11-21 from `raw.githubusercontent.com/JulietaUla/Montserrat/v7.222/`.

```text
1b364c3400bf7b1cc2c47a25dd0d3edd8331da451412aa5539080f78f8f70b63  Montserrat-ExtraBold.ttf
4e6d93bc38122c371acb8dc0dbefbf2649c235191e1be136bb5720546d719808  Montserrat-Bold.ttf
41f82bb4d24b304f30f7136bc47abdd083782e4265c984160f5649d1e78ea49c  Montserrat-OFL.txt
```

Unmodified; the OFL permits bundling with software. The launcher falls back to
upstream Ren'Py's `renpy/common/DejaVuSans-Bold.ttf` (already shipped) for
characters Montserrat lacks.

## Linked dependencies (not vendored)

### VitaGL

- Source: https://github.com/Rinnegatamante/vitaGL
- Pinned commit: `e119b3ec158067725659a25b650ebb8f537d1e8f` (2026-11-02)
- Upstream repository includes `COPYING` (GPL-3.0) and `COPYING.LESSER`
  (LGPL-3.0). Review the obligations of the exact files you redistribute.
- Built and installed locally; not vendored in this repository.
- Runtime prerequisite: user-supplied `libshacccg.suprx`, extracted and
  decrypted on the user's console. **Do not redistribute this firmware
  component.**

### VitaSDK

- Source: https://github.com/vitasdk / https://vitasdk.org/
- Installed version: 2026.08.1-1, toolchain
  `sdk-snapshot-20260825.611.1`, packages
  `packages-2026.08-snapshot-20261024.61.1`.
- Used as a build toolchain; not vendored.
- Packages used: `vita/vitaShaRK` (LGPL-3.0), `vita/SceShaccCgExt` 1.0.1
  (GPL-3.0 at that tag), `vita/libmathneon`, `vita/libzip`, `vita/zlib`
  (plus toolchain stubs). Each release's source archive
  (`tools/make_source_bundle.py`, D-075) records every linked vdpm
  package's version, recipe commit and sources.

### Ren'Py

- Source: https://github.com/renpy/renpy
- Audited tag: `8.5.3.26051504`, commit
  `39895c1e017f0b36ffea2447d97eccd69d76ee1c`.
- Ren'Py source headers carry an MIT-style permission notice (see
  `renpy/versions.py` in the audited tree).
- No Ren'Py source is vendored in git. Compiled upstream modules are linked
  into the app since 2026-11-21 (see below).

### Upstream Ren'Py native layer and its libraries (linked since 2026-11-21)

The app now links compiled upstream Ren'Py code (D-034): the 60 Cython/C
modules of tag `8.5.3.26051504` (MIT-style notice, see `LICENSE.txt` in the
pinned tree), including bundled `src/libhydrogen` (ISC) and
`src/pygame` (pygame_sdl2 derivative; zlib/LGPL notices per file - review
before release). The pure-Python package ships in `renpy.zip`.

| Library | Version / source | Licence | Notes |
|---|---|---|---|
| SDL2 | vdpm `sdl2` | zlib | |
| SDL2_image | vdpm 2.8.12-1 | zlib | |
| FFmpeg (avformat, avcodec, avutil, swscale, swresample) | 9.0.2 release tarball (https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz, sha256 `8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e`), built by us (`tests/device/renpy_native/build_ffmpeg.sh`, D-055): the vdpm configure base plus the VP8/VP9/Theora/H.264 decoders, MPEG-1/2 video, MP2 audio and the MPEG-PS/TS demuxers (D-070), and our hardware decoder `h264_vita` (`platform/vita/ffmpeg/vitaavcdec.c`, LGPL-2.1+ like FFmpeg; registration patch `third_party/patches/ffmpeg-9.0.2-vita-avcdec.patch`), without `-ffast-math`, `--enable-small`, encoders or LAME; headers identical to vdpm 9.0.2-1 | **GPL-2.0+** since D-059 (`--enable-gpl --enable-libx264` for converting movies; owner's decision D-057); LGPL-2.1+ before | static link: LGPL relinking obligations apply to a distributed VPK |
| harfbuzz | 14.5.0 release tarball + upstream fix `cb995b5754` (`third_party/patches/harfbuzz-14.5.0-ft-stream-deadlock.patch`), built by us (`tests/device/renpy_native/build_harfbuzz.sh`); headers from vdpm 14.5.0-1 | MIT ("Old MIT") | the vdpm archive deadlocks on Ren'Py's stream fonts (TEST_REPORT 7an) |
| freetype | vdpm | FTL or GPL-2 (choose FTL) | FTL requires a credit in the documentation |
| fribidi | 1.0.16 release tarball, built by us | **LGPL-2.1+** | static link: same obligation as FFmpeg |
| libwebp, libpng, libjpeg-turbo, zlib | vdpm | BSD / libpng / IJG+BSD / zlib | |
| libvorbis, libogg, opus, FLAC | vdpm | BSD | |
| x264 | commit b35605ac (stable branch, 2025-06-08), GitLab archive sha256 `6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224`, built by us (`tests/device/renpy_native/build_x264.sh`, patch `third_party/patches/x264-b35605ac-vita-cpu.patch`) | **GPL-2.0+** | converting movies on the Vita (D-059); makes the app GPL (owner's decision, D-057) |
| six | 1.17.0 wheel, sha256 from upstream `uv.lock` | MIT | shipped in `renpy.zip` |
| ecdsa | 0.19.1 wheel, sha256 from upstream `uv.lock` | MIT | shipped in `renpy.zip` |

### Ren'Py 7 runtime (renpy7.bin, since 2026-11-27, D-068)

| Component | Version / source | Licence | Notes |
|---|---|---|---|
| CPython | 2.7.18 (`Python-2.7.18.tgz`, sha256 `da3080e3...a9814`), built by us with `third_party/patches/cpython-2.7.18-vita-*.patch` | PSF License 2 | statically linked; stdlib shipped as bytecode in `python27.zip` |
| python-future | 0.18.3 sdist | MIT | in `python27.zip` (`future`, `past`, `builtins`, ...) |
| six | 1.12.0 sdist | MIT | in `python27.zip` |
| typing (Python 2 backport) | 3.10.0.0 sdist | PSF | in `python27.zip` |
| ecdsa | 0.18.0 sdist | MIT | in `python27.zip` |
| rsa | 3.4.2 sdist | Apache-2.0 | in `python27.zip` |
| pyasn1 | 0.4.2 sdist | BSD-2-Clause | in `python27.zip` |
| Ren'Py 7.8.7 native modules (tag `8.3.7.25031702`, commit b38cc6a5) | 44 Cython/C modules from `module/Setup` (not `live2dmodel`), with `runtime/renpy/native_patches_7`, linked into `renpy7.bin` since 2026-11-28 (R7-2); bundled `module/libhydrogen` | MIT-style (`LICENSE.txt` of the tree); libhydrogen ISC | pure-Python package to ship in R7-3 |
| Ren'Py 7.8.7 Python package and `renpy.py`/`renpy/common` | `renpy7.zip` (bytecode) and `r7/` in the VPK since R7-3 | MIT-style; `renpy/common` carries its own notices (fonts: see the Ren'Py 8 rows, same files) | |
| pygame_sdl2 (tag `renpy-8.3.7.25031702`, commit 7e61ebdb) | 19 modules from its `Setup`, linked into `renpy7.bin`; its Python in `renpy7.zip` | zlib (most files), LGPL-2.1 (files that say so; `COPYING.LGPL21`) - review before release, as for 8.5.3's `src/pygame` | |
| renpy-build `runtime/site2.py` (tag `renpy-8.3.7.25031702`) | adapted as `runtime/python2/site.py`, shipped as `site.pyc` in `python27.zip` | MIT-style (notice kept in the file) | |
| Cython 0.29.32 | build tool only (generated C is linked) | Apache-2.0 | Cython's generated code carries no licence restriction |

**Licences in the VPK (D-075):** the licence text of every component above
is in `third_party/licenses/` (index: `README.txt`) and ships in the VPK
under `licenses/`, with the app's `LICENSE` and this file. Because the whole
app is GPL-3.0-or-later, the LGPL libraries' relinking requirement is met by
the GPL's own requirement: each binary release must come with the
Corresponding Source (this repository, the upstream sources at the pinned
versions above, and `third_party/patches/`). How that source is offered for
a release is recorded in D-075.

**Owner decision (2026-11-22, D-057):** the app may be distributed under the
GPL ("an open source standard"). This allows GPL components such as x264
(for converting movies on the Vita); the exact GPL version is chosen when
the app's own licence is set, and the source must then ship with the VPK.

## Generated test assets

`assets/generated/*` and `assets/vita/sce_sys/icon0.png` are synthetic assets
generated for this project. They contain no commercial game content. They are
not derived from any Ren'Py game.

## Future integration rule

Before vendoring or linking any new upstream component:

1. pin an immutable commit/tag;
2. record the source URL and licence;
3. preserve required notices and licence files;
4. update this file and `docs/UPSTREAM_BASELINE.md`;
5. note any distribution obligations in the release notes.
