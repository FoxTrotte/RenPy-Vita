#!/usr/bin/env bash
# Build HarfBuzz 14.5.0 for the Vita with the upstream stream-face deadlock
# fix (third_party/patches/harfbuzz-14.5.0-ft-stream-deadlock.patch).
#
# Why not the vdpm package: vdpm's HarfBuzz 14.5.0 self-deadlocks in
# hb_font_destroy() for Ren'Py's stream-backed fonts (TEST_REPORT 7an).
# Upstream fixed it in 15.0.0; this keeps the version the SDK headers (and so
# the Cython modules) were built against and adds only that fix. The vdpm
# install in $VITASDK is left untouched; the app links this archive by path.
#
# Same configuration as vdpm's recipe (vitasdk/packages harfbuzz/VITABUILD):
# CMake, Release, HB_HAVE_FREETYPE=ON, the same C/C++ flags.
#
# Usage:  tests/device/renpy_native/build_harfbuzz.sh
# Output: $CPYTHON_BASE/deps/harfbuzz-14.5.0-vita/{lib/libharfbuzz.a,include}

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
VER=14.5.0
SHA256=b7132e148358a45185c9feafd049dbaf243649d3c44414b3534d9c95d18592b9
DEPS="$BASE/deps"
SRC="$DEPS/harfbuzz-$VER"
PREFIX="$DEPS/harfbuzz-$VER-vita"
TARBALL="$DEPS/harfbuzz-$VER.tar.xz"

mkdir -p "$DEPS"
if [ ! -f "$TARBALL" ]; then
    curl -fL --retry 3 -o "$TARBALL" \
        "https://github.com/harfbuzz/harfbuzz/releases/download/$VER/harfbuzz-$VER.tar.xz"
fi
echo "$SHA256  $TARBALL" | sha256sum -c -

rm -rf "$SRC" "$PREFIX"
tar -xf "$TARBALL" -C "$DEPS"
patch -d "$SRC" -p1 < "$REPO/third_party/patches/harfbuzz-$VER-ft-stream-deadlock.patch"
grep -q "self-deadlock" "$SRC/src/hb-ft.cc"

FLAGS="-Wno-error=implicit-function-declaration -Wno-error=int-conversion -Wno-error=incompatible-pointer-types"
cmake -S "$SRC" -B "$SRC/build" \
    -DCMAKE_TOOLCHAIN_FILE="$VITASDK/share/vita.toolchain.cmake" \
    -DCMAKE_INSTALL_PREFIX="$PREFIX" \
    -DCMAKE_BUILD_TYPE=Release \
    -DHB_HAVE_FREETYPE=ON \
    -DCMAKE_C_FLAGS="-std=gnu11 $FLAGS" \
    -DCMAKE_CXX_FLAGS="-std=gnu++11 $FLAGS" > "$DEPS/harfbuzz-configure.log" 2>&1
cmake --build "$SRC/build" --parallel "${JOBS:-8}" > "$DEPS/harfbuzz-make.log" 2>&1
cmake --install "$SRC/build" > "$DEPS/harfbuzz-install.log" 2>&1

ls -l "$PREFIX/lib/libharfbuzz.a"
