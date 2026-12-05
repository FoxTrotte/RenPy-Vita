#!/usr/bin/env bash
# Build VitaGL at the pinned commit with the app's flags plus HAVE_SHADER_CACHE
# (D-045, TEST_REPORT 7bj) and the patches in vitagl_patches/ (D-046).
#
# Why: Ren'Py compiles each new combination of shader parts at run time; on
# the Vita every compile + link through libshacccg costs 0.2-1 s, and scenes
# that introduce many combinations froze for 20 s, in every session (Ren'Py
# only records its shader list in developer mode). HAVE_SHADER_CACHE makes
# VitaGL store each compiled shader and linked program under
# ux0:data/shader_cache/<titleid>/ and reuse it, keyed by source hash. It is a
# cache, not one of VitaGL's speedhack flags (CLAUDE.md rule 9).
#
# Same flags as the SDK install (UPSTREAM_BASELINE: LOG_ERRORS=1
# HAVE_PROFILING=1) plus HAVE_SHADER_CACHE=1 and HAVE_WRAPPED_ALLOCATORS=1
# (D-047: the app wraps malloc; VitaGL's GPU-mapped fallback memory must come
# from the real newlib heap, which is the region it maps for the GPU). The SDK copy in $VITASDK is left
# untouched; CMakeLists.txt links this archive by path.
#
# Patches (vitagl_patches/*.patch, applied in order with git apply):
#   0001  glViewport keeps the half pixel of odd sizes (TEST_REPORT 7bk). The
#         integer half extents made every odd-sized draw one pixel short;
#         VitaGL re-applies its viewport after glClear, scissor updates and
#         framebuffer changes, so a fix outside VitaGL could not cover them.
#   0002  gpu_alloc_mipmaps returns when GPU memory runs out instead of
#         copying into NULL (device crash).
#   0003  Out of GPU memory, the allocator waits for the garbage collector's
#         cycle to finish (its semaphore, at most 1 s) instead of sleeping
#         1 s per cycle: 1-4 s stalls per allocation in WaniGame's metro
#         scene and drawing game (TEST_REPORT 7cj, D-067).
#
# Usage:  tests/device/renpy_native/build_vitagl.sh
# Output: $CPYTHON_BASE/deps/vitagl-<commit>-cache/lib/libvitaGL.a

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
COMMIT=e119b3ec158067725659a25b650ebb8f537d1e8f
DEPS="$BASE/deps"
SRC="$DEPS/vitagl-src"
PREFIX="$DEPS/vitagl-${COMMIT:0:8}-renpyvita"
PATCHES="$(cd "$(dirname "$0")" && pwd)/vitagl_patches"
export PATH="$VITASDK/bin:$PATH"

mkdir -p "$DEPS"
if [ ! -d "$SRC/.git" ]; then
    git clone --quiet https://github.com/Rinnegatamante/vitaGL "$SRC"
fi
git -C "$SRC" fetch --quiet origin "$COMMIT" 2>/dev/null || true
git -C "$SRC" checkout --quiet --detach "$COMMIT"
test "$(git -C "$SRC" rev-parse HEAD)" = "$COMMIT"
git -C "$SRC" reset --quiet --hard
git -C "$SRC" clean -fdxq
for p in "$PATCHES"/*.patch; do
    git -C "$SRC" apply "$p"
    echo "applied $(basename "$p")"
done

make -C "$SRC" -j"${JOBS:-8}" LOG_ERRORS=1 HAVE_PROFILING=1 HAVE_SHADER_CACHE=1 HAVE_WRAPPED_ALLOCATORS=1 > "$DEPS/vitagl-make.log" 2>&1
mkdir -p "$PREFIX/lib"
cp "$SRC/libvitaGL.a" "$PREFIX/lib/libvitaGL.a"
test "$(arm-vita-eabi-nm "$PREFIX/lib/libvitaGL.a" 2>/dev/null | grep -c " vgl_shader_cache_path")" -gt 0
ls -l "$PREFIX/lib/libvitaGL.a"
