cmake_minimum_required(VERSION 3.16)

# RenPy-Vita — a PlayStation Vita runtime for user-supplied Ren'Py games.
#
# The Vita build is cross-compiled with the VitaSDK toolchain file, passed
# explicitly on the command line (see docs). Host builds deliberately do not
# try to link VitaGL or VitaSDK; host-only checks live in tests/host and
# tools/asset_prep. Do not auto-select the toolchain from $VITASDK here, or a
# plain host configure would silently become a cross-build.

project(RenPyVita C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)

set(RENPYVITA_VERSION "0.1.0")
set(RENPYVITA_TITLEID "RPVT00001")
set(RENPYVITA_APP_NAME "RenPy-Vita")

if(NOT VITA)
  message(STATUS "RenPy-Vita: host configuration. Only host-side checks are available.")
  add_subdirectory(tests/host)
  return()
endif()

include("${VITASDK}/share/vita.cmake" REQUIRED)

# CPython cross-build (Phase 4) feeding the in-app Python runtime (runtime/
# python). Persistent location outside tmpfs; see docs/CPYTHON_VITA_PROBE.md.
# Override on the cmake command line if the build moves.
get_filename_component(_renpyvita_parent "${CMAKE_SOURCE_DIR}" DIRECTORY)
set(RENPYVITA_CPYTHON_DIR "${_renpyvita_parent}/build-cpython" CACHE PATH
  "Persistent CPython 3.12.8 cross-build directory")
set(RENPYVITA_PYTHON_LIB "${RENPYVITA_CPYTHON_DIR}/cross/libpython3.12.a")
set(RENPYVITA_PY_HELPERS
  "${RENPYVITA_CPYTHON_DIR}/cross/Modules/_decimal/libmpdec/libmpdec.a"
  "${RENPYVITA_CPYTHON_DIR}/cross/Modules/_hacl/libHacl_Hash_SHA2.a"
  "${RENPYVITA_CPYTHON_DIR}/cross/Modules/expat/libexpat.a"
)
set(RENPYVITA_PYTHON_ZIP "${RENPYVITA_CPYTHON_DIR}/python312.zip")

# Upstream Ren'Py: the COMPLETE native module set (60 modules, list taken
# from upstream setup.py) as one static library plus its generated inittab,
# and the pure-Python package in renpy.zip. Build them with:
#   tests/device/renpy_native/build_renpy_native.sh
#   python3 tools/pack_renpy_zip.py
set(RENPYVITA_RENPY_NATIVE_DIR "${RENPYVITA_CPYTHON_DIR}/renpy-native")
set(RENPYVITA_RENPY_NATIVE_LIB "${RENPYVITA_RENPY_NATIVE_DIR}/librenpy_native.a")
set(RENPYVITA_RENPY_NATIVE_INITTAB "${RENPYVITA_RENPY_NATIVE_DIR}/renpy_native_inittab.c")
set(RENPYVITA_ENGINE_DATA "${RENPYVITA_CPYTHON_DIR}/engine-data")
if(NOT EXISTS "${RENPYVITA_ENGINE_DATA}/vpk_files.cmake")
  message(FATAL_ERROR "RenPy-Vita: ${RENPYVITA_ENGINE_DATA}/vpk_files.cmake missing; run tools/stage_engine_data.py (docs/NATIVE_BUILD.md)")
endif()
include("${RENPYVITA_ENGINE_DATA}/vpk_files.cmake")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${RENPYVITA_ENGINE_DATA}/vpk_files.cmake")

# HarfBuzz 14.5.0 with the upstream stream-face deadlock fix, built outside
# the SDK by tests/device/renpy_native/build_harfbuzz.sh (TEST_REPORT 7an).
# The vdpm libharfbuzz.a self-deadlocks the first time Ren'Py frees a font.
set(RENPYVITA_HARFBUZZ_LIB "${RENPYVITA_CPYTHON_DIR}/deps/harfbuzz-14.5.0-vita/lib/libharfbuzz.a")
# VitaGL at the pinned commit with HAVE_SHADER_CACHE (D-045) and the patches
# in tests/device/renpy_native/vitagl_patches (D-046), built by
# tests/device/renpy_native/build_vitagl.sh; the SDK copy stays untouched.
set(RENPYVITA_VITAGL_LIB "${RENPYVITA_CPYTHON_DIR}/deps/vitagl-e119b3ec-renpyvita/lib/libvitaGL.a")
set(RENPYVITA_FFMPEG_DIR "${RENPYVITA_CPYTHON_DIR}/deps/ffmpeg-9.0.2-renpyvita")
if(NOT EXISTS "${RENPYVITA_FFMPEG_DIR}/lib/libavcodec.a")
  message(FATAL_ERROR "RenPy-Vita: ${RENPYVITA_FFMPEG_DIR} missing; run tests/device/renpy_native/build_ffmpeg.sh")
endif()
if(NOT EXISTS "${RENPYVITA_VITAGL_LIB}")
  message(FATAL_ERROR "RenPy-Vita: ${RENPYVITA_VITAGL_LIB} missing; run tests/device/renpy_native/build_vitagl.sh")
endif()
if(NOT EXISTS "${RENPYVITA_HARFBUZZ_LIB}")
  message(FATAL_ERROR "RenPy-Vita: ${RENPYVITA_HARFBUZZ_LIB} missing; run tests/device/renpy_native/build_harfbuzz.sh")
endif()

set(RENPYVITA_RENPY_ZIP "${RENPYVITA_CPYTHON_DIR}/renpy.zip" CACHE PATH
  "Deterministic zip of the pinned upstream Ren'Py pure-Python tree")

foreach(_pydep
    "${RENPYVITA_PYTHON_LIB}"
    ${RENPYVITA_PY_HELPERS}
    "${RENPYVITA_PYTHON_ZIP}"
    "${RENPYVITA_RENPY_NATIVE_LIB}"
    "${RENPYVITA_RENPY_NATIVE_INITTAB}"
    "${RENPYVITA_RENPY_ZIP}")
  if(NOT EXISTS "${_pydep}")
    message(FATAL_ERROR "RenPy-Vita: missing Python dep ${_pydep} (build it via tests/device/cpython_probe/build_cpython.sh, tests/device/renpy_native/build_renpy_native.sh or tools/pack_renpy_zip.py)")
  endif()
endforeach()

# The platform layer both executables run games on (eboot.bin with Ren'Py 8,
# renpy7.bin with Ren'Py 7, D-068): log, heap, hand-off, error screen, the
# VitaGL renderer and SDL GL bridge, freeze diagnostics, FFmpeg fixes and the
# hardware video decoder, block-cached files, WebP failure logging. None of it
# uses Python's API
# (stall_diag.c wraps PyGILState_* by name; Python 2 and 3 share them).
set(RENPYVITA_ENGINE_PLATFORM_SOURCES
  platform/vita/platform_vita.c
  platform/vita/handoff.c
  platform/vita/posix_compat.c
  platform/vita/heap.c
  platform/vita/error_screen.c
  renderer/vitagl/renderer_vitagl.c
  renderer/vitagl/sdl_gl_bridge.c
  renderer/vitagl/gl_unpack_emul.c
  renderer/vitagl/glsl_fixup.c
  platform/vita/stall_diag.c
  platform/vita/ffmpeg_fixes.c
  platform/vita/video_stats.c
  platform/vita/video_hw.c
  platform/vita/rwops_file.c
  # libwebp failure logging for SDL_image's WebP loader (its wraps) and the
  # launch self-check (TEST_REPORT 7ba)
  app/webp_check.c
  # Ren'Py's image cache size from VitaGL's free memory (D-062)
  app/memory_budget.c
)

set(RENPYVITA_SOURCES
  app/main.c
  app/app.c
  app/diagnostics.c
  app/game_library.c
  app/picker.c
  app/picker_backend.c
  app/picker_view.c
  app/ui_canvas.c
  app/ui_font.c
  app/exe_icon.c
  app/playtime.c
  ${RENPYVITA_ENGINE_PLATFORM_SOURCES}
  ${RENPYVITA_RENPY_NATIVE_INITTAB}
  runtime/python/pyhost.c
  runtime/python/gilwatch.c
  assets/movie_convert.c
  app/movie_prep.c
  app/deep_prep.c
  runtime/renpy/rpyc/rpyc_reader.c
  assets/asset_loader.c
  assets/stb_image_impl.c
)

add_executable(RenPyVita ${RENPYVITA_SOURCES})

# Statically built CPython needs its own headers layered on the app's.
target_include_directories(RenPyVita PRIVATE
  ${CMAKE_CURRENT_SOURCE_DIR}
  ${CMAKE_CURRENT_SOURCE_DIR}/third_party/stb
  # FreeType for the launcher UI text (app/ui_font.c); the same library
  # Ren'Py's renpy.text.ftfont links.
  "$ENV{VITASDK}/arm-vita-eabi/include/freetype2"
  "${RENPYVITA_CPYTHON_DIR}/Python-3.12.8/Include"
  "${RENPYVITA_CPYTHON_DIR}/cross"
)

target_compile_definitions(RenPyVita PRIVATE
  RENPYVITA_VERSION="${RENPYVITA_VERSION}"
  RENPYVITA_TITLEID="${RENPYVITA_TITLEID}"
  RENPYVITA_APP_NAME="${RENPYVITA_APP_NAME}"
)

target_compile_options(RenPyVita PRIVATE
  -O2
  -g
  -Wall
  -Wextra
  -Wno-unused-parameter
  -ffunction-sections
  -fdata-sections
)

# Libraries the engine's native modules and the platform layer need, shared by
# eboot.bin and renpy7.bin (D-068).
set(RENPYVITA_ENGINE_LIBS
  # Upstream engine native dependencies (vdpm packages + fribidi 1.0.16 +
  # patched HarfBuzz 14.5.0,
  # docs/NATIVE_BUILD.md). Order: dependants before dependencies.
  SDL2_image
  SDL2
  # FFmpeg 9.0.2 built by tests/device/renpy_native/build_ffmpeg.sh (D-055):
  # the SDK's release plus VP8/VP9/Theora/H.264, without -ffast-math.
  "${RENPYVITA_FFMPEG_DIR}/lib/libavformat.a"
  "${RENPYVITA_FFMPEG_DIR}/lib/libavcodec.a"
  "${RENPYVITA_FFMPEG_DIR}/lib/libswscale.a"
  "${RENPYVITA_FFMPEG_DIR}/lib/libswresample.a"
  "${RENPYVITA_FFMPEG_DIR}/lib/libavutil.a"
  # x264 for converting movies on the Vita (build_x264.sh, D-059; GPL, D-057)
  "${RENPYVITA_CPYTHON_DIR}/deps/x264-b35605ac-renpyvita/lib/libx264.a"
  # The hardware H.264 decoder (h264_vita, D-058): weak, so the app starts
  # without it; video_hw.c loads SCE_SYSMODULE_AVCDEC before first use.
  SceVideodec_stub_weak
  webpdemux
  webp
  sharpyuv
  "${RENPYVITA_HARFBUZZ_LIB}"
  freetype
  fribidi
  png
  jpeg
  vorbisfile
  vorbis
  ogg
  opus
  FLAC
  pthread
  bz2
  lzma
  "${RENPYVITA_VITAGL_LIB}"
  vitashark
  SceShaccCgExt
  SceShaccCg_stub
  taihen_stub
  stdc++
  c
  SceCommonDialog_stub
  SceAppMgr_stub
  SceAppUtil_stub
  SceCtrl_stub
  SceDisplay_stub
  SceGxm_stub
  SceIofilemgr_stub
  SceKernelDmacMgr_stub
  SceKernelThreadMgr_stub
  SceLibKernel_stub
  SceProcessmgr_stub
  SceSysmodule_stub
  SceAudio_stub
  SceAudioIn_stub
  SceHid_stub
  SceTouch_stub
  SceMotion_stub
  ScePower_stub
  SceIme_stub
  SceRtc_stub
  SceNet_stub
  SceNetCtl_stub
  mathneon
  zip
  z
  m
)

# VitaGL and its documented runtime dependencies. No speedhack flags are used
# here; the library itself was built with LOG_ERRORS=1 HAVE_PROFILING=1.
#
# Link order matters: the Python side (pydict object -> libpython and helper
# archives, as one rescannable group) comes before the system libraries,
# matching the probe link order that passed on hardware (7l).
target_link_libraries(RenPyVita PRIVATE
  "-Wl,--start-group"
  "${RENPYVITA_RENPY_NATIVE_LIB}"
  "${RENPYVITA_PYTHON_LIB}"
  ${RENPYVITA_PY_HELPERS}
  "-Wl,--end-group"
  ${RENPYVITA_ENGINE_LIBS}
)

# Keep the final executable small enough for comfortable Vita loading while
# preserving the symbols needed to interpret crash addresses. nocopyreloc
# matches the device probes (D-024 context; the toolchain file already adds
# -Wl,-q, which is what keeps the relocation table alive, see 7c).
# SDL GL bridge (D-037, renderer/vitagl/sdl_gl_bridge.c): every caller
# outside libSDL2 reaches the VitaGL-backed versions of these entry points.
set(RENPYVITA_SDL_GL_WRAPS
  SDL_CreateWindow
  SDL_GL_LoadLibrary SDL_GL_UnloadLibrary SDL_GL_GetProcAddress
  SDL_GL_ExtensionSupported
  SDL_GL_SetAttribute SDL_GL_GetAttribute SDL_GL_ResetAttributes
  SDL_GL_CreateContext SDL_GL_MakeCurrent SDL_GL_DeleteContext
  SDL_GL_GetCurrentWindow SDL_GL_GetCurrentContext SDL_GL_GetDrawableSize
  SDL_GL_SetSwapInterval SDL_GL_GetSwapInterval SDL_GL_SwapWindow
  # Window surfaces for non-GL windows (Ren'Py's presplash, TEST_REPORT 7av)
  SDL_GetWindowSurface SDL_UpdateWindowSurface SDL_UpdateWindowSurfaceRects
  SDL_DestroyWindow SDL_CreateShapedWindow SDL_SetWindowShape
  # libwebp failure status for SDL_image's WebP loader (TEST_REPORT 7ba)
  WebPDecodeRGBAInto WebPDecodeRGBInto
  # Freeze diagnostics (platform/vita/stall_diag.c, TEST_REPORT 7bk)
  sceIoOpen sceIoClose sceIoRead sceIoWrite sceIoLseek sceIoLseek32 sceIoPread
  sceIoDopen sceIoDread sceIoDclose sceIoGetstat sceIoGetstatByFd
  sceIoRemove sceIoRename sceIoMkdir
  sceKernelDelayThread sceKernelDelayThreadCB sceClibPrintf
  SDL_LockAudio SDL_OpenAudio SDL_CreateThread
  # Block-cached read-only files for SDL_RWFromFile (rwops_file.c, D-053)
  SDL_RWFromFile
  # Large allocations outside the heap (platform/vita/heap.c, D-047)
  malloc free calloc realloc memalign
  # Thread registry for the freeze dump (stall_diag.c, TEST_REPORT 7bm)
  sceKernelCreateThread
  # Per-thread call accounting for decoders and the GIL (TEST_REPORT 7bn)
  avformat_open_input avformat_find_stream_info av_read_frame
  avcodec_send_packet avcodec_receive_frame swr_convert_frame av_seek_frame
  SDL_CondWait PyGILState_Ensure PyGILState_Release
  avcodec_open2 av_parser_parse2 av_probe_input_buffer2 avio_seek avio_size
  avio_skip avio_read SDL_RWread SDL_RWseek av_vorbis_parse_frame_flags av_gettime
  # Movie frame conversion time (video_stats.c, TEST_REPORT 7bu)
  sws_scale
  # 1 MiB stacks for attribute-less pthreads: FFmpeg, x264 (posix_compat.c, 7bz)
  pthread_create
  # -ffast-math timestamp formatting bug in the SDK's FFmpeg (ffmpeg_fixes.c, 7bo)
  av_ts_make_time_string2
  # First touch/mouse events reaching Ren'Py (stall_diag.c, 7bq)
  SDL_PollEvent SDL_WaitEvent)
set(RENPYVITA_WRAP_FLAGS "")
foreach(_sym ${RENPYVITA_SDL_GL_WRAPS})
  string(APPEND RENPYVITA_WRAP_FLAGS " -Wl,--wrap=${_sym}")
endforeach()

set_target_properties(RenPyVita PROPERTIES LINK_FLAGS "-Wl,--gc-sections -Wl,-z,nocopyreloc${RENPYVITA_WRAP_FLAGS}")

# D-024 guard: the CPython helper archives must contain no GOT-based
# relocations, or vita-elf-create fails on the final link. Checked at
# configure time where the archives are already final.
find_program(RenPyVita_RELOC_GUARD check_no_got_relocs.sh
  PATHS "${CMAKE_CURRENT_SOURCE_DIR}/tests/device/cpython_probe" NO_DEFAULT_PATH)
if(NOT RenPyVita_RELOC_GUARD)
  message(FATAL_ERROR "RenPy-Vita: check_no_got_relocs.sh not found")
endif()
execute_process(
  COMMAND "${RenPyVita_RELOC_GUARD}" ${RENPYVITA_PY_HELPERS}
  RESULT_VARIABLE _reloc_guard_result
  OUTPUT_VARIABLE _reloc_guard_out
  ERROR_VARIABLE _reloc_guard_err)
if(NOT _reloc_guard_result EQUAL 0)
  message(FATAL_ERROR "RenPy-Vita: GOT-relocation guard failed:\n${_reloc_guard_err}")
endif()
message(STATUS "RenPy-Vita: GOT-relocation guard passed for CPython helper archives")

vita_create_self(RenPyVita.self RenPyVita)

# renpy7.bin: the Ren'Py 7 runtime (D-068, docs/RENPY7_PLAN.md), a second
# SELF in the same VPK with CPython 2.7.18 (tests/device/cpython2/). The
# picker switches to it with sceAppMgrLoadExec (platform/vita/handoff.c).
# R7-1: Python 2 and its self-test; R7-2: the Ren'Py 7 native layer linked;
# R7-3: the engine (renpy7.zip, app0:/r7) boots games.
set(RENPYVITA_R7_DIR "${RENPYVITA_CPYTHON_DIR}/r7" CACHE PATH
  "Ren'Py 7 build tree (tests/device/cpython2/build_cpython2.sh)")
foreach(_r7dep "${RENPYVITA_R7_DIR}/cross2/libpython2.7.a" "${RENPYVITA_R7_DIR}/python27.zip"
    "${RENPYVITA_R7_DIR}/renpy7.zip" "${RENPYVITA_R7_DIR}/engine-data/vpk_files.cmake")
  if(NOT EXISTS "${_r7dep}")
    message(FATAL_ERROR "RenPy-Vita: missing ${_r7dep} (docs/NATIVE_BUILD.md, \"Ren'Py 7 runtime\")")
  endif()
endforeach()
# renpy.py, renpy/common (compiled by 7.8.7) and the Ren'Py 7 boot fixture,
# under r7/ in the VPK (tools/stage_engine_data.py --prefix r7/).
include("${RENPYVITA_R7_DIR}/engine-data/vpk_files.cmake")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${RENPYVITA_R7_DIR}/engine-data/vpk_files.cmake")
set(RENPYVITA_R7_NATIVE_LIB "${RENPYVITA_R7_DIR}/native/librenpy7_native.a")
set(RENPYVITA_R7_NATIVE_INITTAB "${RENPYVITA_R7_DIR}/native/renpy7_native_inittab.c")
foreach(_r7dep "${RENPYVITA_R7_NATIVE_LIB}" "${RENPYVITA_R7_NATIVE_INITTAB}")
  if(NOT EXISTS "${_r7dep}")
    message(FATAL_ERROR "RenPy-Vita: missing ${_r7dep} (tests/device/renpy7_native/build_renpy7_native.sh)")
  endif()
endforeach()
add_executable(RenPyVita7
  app/renpy7_main.c
  runtime/python2/pyhost2.c
  platform/vita/posix2_stubs.c
  # The launcher's starting screen, drawn while a Ren'Py 7 game starts (R7-3)
  app/picker_view.c
  app/picker_backend.c
  app/ui_canvas.c
  app/ui_font.c
  app/exe_icon.c
  app/game_library.c
  app/playtime.c
  assets/stb_image_impl.c
  ${RENPYVITA_ENGINE_PLATFORM_SOURCES}
  ${RENPYVITA_R7_NATIVE_INITTAB}
)
target_include_directories(RenPyVita7 PRIVATE
  ${CMAKE_CURRENT_SOURCE_DIR}
  ${CMAKE_CURRENT_SOURCE_DIR}/third_party/stb
  "$ENV{VITASDK}/arm-vita-eabi/include/freetype2"
  "${RENPYVITA_R7_DIR}/Python-2.7.18/Include"
  "${RENPYVITA_R7_DIR}/cross2"
)
target_compile_definitions(RenPyVita7 PRIVATE
  RENPYVITA_VERSION="${RENPYVITA_VERSION}"
  RENPYVITA_TITLEID="${RENPYVITA_TITLEID}"
  RENPYVITA_APP_NAME="${RENPYVITA_APP_NAME}"
  RENPYVITA_EXECUTABLE="renpy7.bin"
)
# -fno-strict-aliasing: CPython 2 requires it of code using its headers (its
# own configure adds it; Py_RETURN_TRUE/FALSE pun PyIntObject as PyObject).
target_compile_options(RenPyVita7 PRIVATE -O2 -g -Wall -Wextra -Wno-unused-parameter -ffunction-sections -fdata-sections
  -fno-strict-aliasing)
# The Ren'Py 7 native layer (R7-2) and Python 2, then the same engine
# libraries and wraps as eboot.bin.
target_link_libraries(RenPyVita7 PRIVATE
  "-Wl,--start-group"
  "${RENPYVITA_R7_NATIVE_LIB}"
  "${RENPYVITA_R7_DIR}/cross2/libpython2.7.a"
  "-Wl,--end-group"
  ${RENPYVITA_ENGINE_LIBS}
)
# __sce_headroom (VitaSDK's armelf.x): room after the code segment for the
# SCE tables vita-elf-create appends there (module info, imports; 4800 bytes
# for renpy7.bin in R7-3). Without it the gap is whatever the 64 KiB
# alignment leaves: R7-3's renpy7.bin left 1856 bytes and vita-elf-create
# failed ("segment 1 overlaps"). eboot.bin has ~120 KiB of gap today; the same
# flag is the fix if it ever fails the same way.
# --undefined=sceUserMainThreadStackSize: the loader reads that symbol
# (app/renpy7_main.c, 4 MiB main stack); nothing in the code references it,
# so --gc-sections would drop it and the loader would use its default.
set_target_properties(RenPyVita7 PROPERTIES LINK_FLAGS
  "-Wl,--gc-sections -Wl,-z,nocopyreloc -Wl,--defsym=__sce_headroom=0x4000 -Wl,--undefined=sceUserMainThreadStackSize${RENPYVITA_WRAP_FLAGS}")
vita_create_self(renpy7.self RenPyVita7)

# Extended memory budget for the app (D-042): ATTRIBUTE2=12 in param.sfo.
set(VITA_MKSFOEX_FLAGS "${VITA_MKSFOEX_FLAGS} -d ATTRIBUTE2=12")

# Licence texts of everything the VPK contains or links (third_party/
# licenses/README.txt is the index), with the app's own GPL and the notices.
file(GLOB _renpyvita_licence_texts CONFIGURE_DEPENDS
  "${CMAKE_CURRENT_SOURCE_DIR}/third_party/licenses/*.txt")
set(RENPYVITA_LICENCE_VPK_FILES
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/LICENSE licenses/LICENSE.txt
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/third_party/THIRD_PARTY_NOTICES.md licenses/THIRD_PARTY_NOTICES.md)
foreach(_lic ${_renpyvita_licence_texts})
  get_filename_component(_lic_name "${_lic}" NAME)
  list(APPEND RENPYVITA_LICENCE_VPK_FILES FILE "${_lic}" "licenses/${_lic_name}")
endforeach()

vita_create_vpk(RenPyVita.vpk ${RENPYVITA_TITLEID} RenPyVita.self
  VERSION 00.01
  NAME "${RENPYVITA_APP_NAME}"
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/background.jpg assets/background.jpg
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/sprite.png assets/sprite.png
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/sprite_opaque.png assets/sprite_opaque.png
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/photo.jpg assets/photo.jpg
  FILE ${RENPYVITA_PYTHON_ZIP} python312.zip
  # The Ren'Py 7 runtime (D-068): its executable, stdlib, self-test, engine
  # (renpy7.zip, R7-3) and the checks that start games on it.
  FILE ${CMAKE_CURRENT_BINARY_DIR}/renpy7.self renpy7.bin
  FILE ${RENPYVITA_R7_DIR}/python27.zip python27.zip
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/runtime/python2/renpy7_selftest.py renpy7_selftest.py
  FILE ${RENPYVITA_R7_DIR}/renpy7.zip renpy7.zip
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/runtime/python2/renpy7_check.py renpy7_check.py
  ${RENPYVITA_R7_ENGINE_VPK_FILES}
  FILE ${RENPYVITA_RENPY_ZIP} renpy.zip
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/runtime/python/renpy_check.py renpy_check.py
  # Upstream renpy/common/_shaders.rpym (unmodified) for phase 15, until
  # renpy/common ships as a whole (milestone 16).
  FILE ${RENPYVITA_CPYTHON_DIR}/renpy-src/renpy/common/_shaders.rpym assets/_shaders.rpym
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/runtime/python/vita_launcher.py vita_launcher.py
  # renpy.py, renpy/common (with compiled scripts) and the boot fixture,
  # staged by tools/stage_engine_data.py.
  ${RENPYVITA_ENGINE_VPK_FILES}
  ${RENPYVITA_LICENCE_VPK_FILES}
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/fixture_script.rpyc assets/fixture_script.rpyc
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/fixture_script_corrupt.rpyc assets/fixture_script_corrupt.rpyc
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/fixture_script_ast.rpyc assets/fixture_script_ast.rpyc
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/fixture_script_hostile.rpyc assets/fixture_script_hostile.rpyc
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/fixture_game.rpyc assets/fixture_game.rpyc
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/generated/fixture_game_bomb.rpyc assets/fixture_game_bomb.rpyc
  # Owner's artwork (assets/vita/artwork), made Vita-ready by tools/make_vita_artwork.py
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/vita/sce_sys/icon0.png sce_sys/icon0.png
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/vita/sce_sys/pic0.png sce_sys/pic0.png
  # The owner's picture, drawn by the app after VitaGL's logo (pic0 is black, TEST_REPORT 7cu).
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/vita/splash.png assets/splash.png
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/vita/sce_sys/livearea/contents/bg0.png sce_sys/livearea/contents/bg0.png
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/vita/sce_sys/livearea/contents/startup.png sce_sys/livearea/contents/startup.png
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/vita/sce_sys/livearea/contents/template.xml sce_sys/livearea/contents/template.xml
  # Launcher UI fonts (D-040): Montserrat v7.222, SIL OFL 1.1 (licence shipped).
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/Montserrat-ExtraBold.ttf fonts/Montserrat-ExtraBold.ttf
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/Montserrat-Bold.ttf fonts/Montserrat-Bold.ttf
  FILE ${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/Montserrat-OFL.txt fonts/Montserrat-OFL.txt
)

# The VPK carries renpy7.bin (D-068).
add_dependencies(RenPyVita.vpk-vpk renpy7.self-self)
