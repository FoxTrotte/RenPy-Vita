# Upstream baseline lock

Status: **pinned for the renderer/audit milestone (2026-11-07)**. Re-pin and
rerun tests whenever a dependency changes.

| Component | Exact baseline | Commit / package | Date | Notes |
|---|---|---|---|---|
| Ren'Py engine | `8.5.3.26051504` ("We Can Go to the Moon") | `39895c1e017f0b36ffea2447d97eccd69d76ee1c` | 2026-05-15 | `renpy/versions.py` selects `Version("fix", 3, "8.5.3", ...)`; `renpy/__init__.py` sets `script_version = 5003000`. |
| Ren'Py documentation | 8.5.3 stable docs | Same release family | 2026-05-15 | The live docs index advertised 8.5.4 during research. Use the 8.5.3 source as the authority and record any doc/source mismatch instead of mixing versions. |
| Python runtime | CPython `3.12.8` | Cross-built from the official `Python-3.12.8.tgz` (sha256 `5978435c479a376648cb02854df3b892ace9ed7d32b1fead652712bee9d03a45`) with the project patches in `third_party/patches/` (list in `tests/device/cpython_probe/build_cpython.sh`) | Pinned 2026-11-17 | Runs on the console inside the app (`docs/TEST_REPORT.md` §7l, §7z). Source at `$HOME/APP_DEV/Vita/build-cpython/Python-3.12.8`, cross-build in `cross/`, stdlib zip `python312.zip`. |
| Host CPython for bytecode | CPython `3.12.8` (same tarball, same patches, native build) | `$HOME/APP_DEV/Vita/build-cpython/host-python/bin/python3.12` | Built 2026-11-17 | Emits the `.pyc` entries in `renpy.zip` (`tools/emit_pyc312.py`). Bytecode is version-specific, so it must be this exact minor version; `tools/pack_renpy_zip.py` refuses any other. Built by `tests/device/cpython_probe/build_cpython.sh`, also used as `--with-build-python` for the cross-build. |
| Cython | `3.3.1` (host, in `$HOME/APP_DEV/Vita/build-cpython/cyvenv`) | `renpy/pydict.pyx`, `renpy/cslots.pyx`, `renpy/astsupport.pyx` at the pinned Ren'Py commit | 2026-11-17 | The three Cython modules the imported engine modules need are cross-compiled and linked into the app; the rest of the package ships as Python/bytecode in `renpy.zip`. |
| SDL | SDL2 (vendored `renpy.pygame` bindings) | Ren'Py 8.5.3 source | 2026-05-15 | This baseline uses SDL2, not SDL3. VitaSDK's SDL2 port still needs an API-level audit before use. |
| VitaSDK | `2026.08.1-1` | Toolchain `sdk-snapshot-20260825.611.1`; packages `packages-2026.08-snapshot-20261024.61.1` | Installed 2026-11-07 | `vdpm status`: Release 2026.08, Sequence 2026102473. |
| VitaSDK samples | `fe8fbef570f3280586c0c20157146e3faefb2181` | 2026-08-09 | Used only to confirm CMake/VPK conventions. |
| VitaGL | `e119b3ec158067725659a25b650ebb8f537d1e8f` | 2026-11-02 | Built with `LOG_ERRORS=1 HAVE_PROFILING=1`; installed to `/usr/local/vitasdk/arm-vita-eabi/lib/libvitaGL.a`. No speedhack flags. Since D-045 the app links its own build of the same commit with `HAVE_SHADER_CACHE=1` added and, since D-046, the patches in `tests/device/renpy_native/vitagl_patches/` (`tests/device/renpy_native/build_vitagl.sh`). |
| FFmpeg | `9.0.2` release tarball | sha256 `8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e` | Built 2026-11-22 | Same release as vdpm `ffmpeg 9.0.2-1` (its headers are byte-identical, so Ren'Py's ffmedia links unchanged); configure in `tests/device/renpy_native/build_ffmpeg.sh` adds the VP8/VP9/Theora/H.264 decoders (and MPEG-1/2 video, MP2 audio, MPEG-PS/TS demuxers since 2026-12-06, D-070) and drops `-ffast-math` and `--enable-small` (D-055). Output `build-cpython/deps/ffmpeg-9.0.2-renpyvita`, linked by path. |
| x264 | stable branch commit `b35605ace3ddf7c1a5d67a2eb553f034aef41d55` | GitLab archive sha256 `6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224` | 2025-06-08 (built 2026-11-22) | For converting movies on the Vita (D-059). `tests/device/renpy_native/build_x264.sh`: NEON, POSIX threads, 8-bit 4:2:0; patch `third_party/patches/x264-b35605ac-vita-cpu.patch`. FFmpeg is configured with `--enable-gpl --enable-libx264` and the Matroska muxer since then. |
| VitaGL shader compiler | User-supplied `libshacccg.suprx` | N/A | N/A | Never bundled or redistributed. The app checks `ur0:data/` and `ux0:data/` and shows a diagnostic if missing. |
| stb headers | `stb_image` v2.30, `stb_image_write` v1.16, `stb_easy_font` v1.1 | Upstream commit recorded as `4e9b368bfc071e97206ea5c6adba68dd0cbf8897` | Vendored | Public domain / MIT-0-style; see `third_party/THIRD_PARTY_NOTICES.md`. |

## Ren'Py 7 runtime (D-068, docs/RENPY7_PLAN.md; pinned 2026-11-27)

Ren'Py 7's last release, 7.8.7, is the same source tree as 8.3.7 run under
Python 2 (`renpy/versions.py`: `Version("fix", 2, "7.8.7", "Straight on Till
Morning")`). It runs in the second executable, `renpy7.bin`. Sources live in
`build-cpython/r7/`, never in this repository.

| Component | Exact baseline | Commit / checksum | Notes |
|---|---|---|---|
| Ren'Py engine (7.8.7) | tag `8.3.7.25031702` of renpy/renpy | commit `b38cc6a5018edc7da3f201c33f46de666a64f3cd` (tag object `982f4ea9`) | Native sources in `module/` (8.5.3: `src/`); `RENPY_STATIC` supported. |
| pygame_sdl2 | tag `renpy-8.3.7.25031702` | commit `7e61ebdbf1fbc2cbff4994dd5c9bdd23411d8d37` | Separate package for this tree (8.5.3 has it inside as `renpy.pygame`). |
| renpy-build (reference only, never run) | tag `renpy-8.3.7.25031702` | commit `7cca685a19d18d8d2c330616fdb160618b5a9669` | Source of the pins below (`tasks/python2.py`, `requirements.txt`). |
| CPython | `2.7.18` | `Python-2.7.18.tgz` sha256 `da3080e3b488f648a3d7a4560ddee895284c3380b11d6de75edb986526b9a814` | Patches `third_party/patches/cpython-2.7.18-vita-*.patch`; built by `tests/device/cpython2/build_cpython2.sh` (host `r7/host-python2`, Vita `r7/cross2/libpython2.7.a`). |
| Cython for the 7.x modules | `0.29.32` | `Cython-0.29.32.tar.gz` sha256 `8733cf4758b79304f2a4e39ebfac5e92341bce47bcceb26c1254398b2f8c1af7` (PyPI) | renpy-build `requirements.txt`. Run from the sdist under the host Python 2 (`cython.py`; it fails silently under the host's Python 3.14); upstream runs it under Python 3, and its output does not depend on the interpreter. `tests/device/renpy7_native/build_renpy7_native.sh` (R7-2). |
| setuptools (build only) | `41.2.0` | the wheel bundled in `Python-2.7.18.tgz` (`ensurepip`) | pygame_sdl2's `setup.py generate` imports it; installed into `r7/host-python2` by `build_cpython2.sh`. Not shipped. |
| Python 2 packages in `python27.zip` | future 0.18.3, six 1.12.0, typing 3.10.0.0, ecdsa 0.18.0, rsa 3.4.2, pyasn1 0.4.2 | sdist sha256 pinned in `tests/device/cpython2/build_python27_zip.sh` | renpy-build `tasks/python2.py` pins; requests/urllib3/idna/certifi/pysocks/pefile/win_inet_pton left out (network or Windows only). |

## Build environment actually used

- Host: WSL2 Ubuntu, Linux `6.18.33.2-microsoft-standard-WSL2`, x86_64.
- CMake: `4.2.3`.
- Vita compiler: `arm-vita-eabi-gcc` (GNU Tools for ARM Embedded Processors) `15.2.0`.
- Python used for host tools/tests: `3.14.4` (host only; unrelated to the Ren'Py Python 3.12 runtime).
- Pinned host CPython 3.12.8 for bytecode: `$HOME/APP_DEV/Vita/build-cpython/host-python/bin/python3.12` (same source and patches as the Vita build; see the table above).
- `VITASDK=/usr/local/vitasdk`.

## Locking procedure

1. Inspect Ren'Py's official release tags and the `fix`/`master` branch policy.
2. Select a stable release with a source tag that is realistic for the first
   compatibility goal.
3. Check its `pyproject.toml`, setup/build scripts, Cython requirements, native
   modules, and Python version.
4. Select a dated VitaSDK release and an immutable VitaGL commit. Record
   package versions and checksums.
5. Create a dependency manifest and preserve upstream notices.
6. Update this file whenever a dependency changes; rerun host, cross-build,
   emulator and physical-device tests.

## Deliberate non-claims

- Ren'Py engine code is **audited and partially integrated**: the upstream
  package imports on the console and `.rpyc` containers are read
  (`docs/TEST_REPORT.md` §7w, §7z), but no script statement executes and the
  engine's own loader (`renpy/script.py`) is not yet involved.
- Python and the three required Cython modules **are** cross-compiled for
  Vita and run on the console (§7l, §7z).
- `.rpa` archive support is **not implemented** in the Vita binary.
- No result in this repository has been produced on a physical Vita or Vita3K
  unless a report explicitly says so.
