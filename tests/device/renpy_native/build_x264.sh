#!/usr/bin/env bash
# Build x264 for the Vita, for converting movies on the console (D-059,
# TEST_REPORT 7bz). GPL-2.0+: allowed by the owner's decision (D-057).
#
# Pinned: the head of x264's "stable" branch, commit b35605ac (2025-06-08);
# x264 has no releases. ARM NEON assembly on, threads on (newlib pthreads),
# no command-line tool, no OpenCL.
#
# Usage:  tests/device/renpy_native/build_x264.sh
# Output: $CPYTHON_BASE/deps/x264-b35605ac-renpyvita/{lib,include}

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
COMMIT=b35605ace3ddf7c1a5d67a2eb553f034aef41d55
SHA256=6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224  # GitLab archive of the commit, fetched 2026-11-22
DEPS="$BASE/deps"
TARBALL="$DEPS/x264-$COMMIT.tar.bz2"
SRC="$DEPS/x264-$COMMIT"
PREFIX="$DEPS/x264-${COMMIT:0:8}-renpyvita"
export PATH="$VITASDK/bin:$PATH"

mkdir -p "$DEPS"
if [ ! -f "$TARBALL" ]; then
    curl -fsSL -o "$TARBALL.part" "https://code.videolan.org/videolan/x264/-/archive/$COMMIT/x264-$COMMIT.tar.bz2"
    mv "$TARBALL.part" "$TARBALL"
fi
echo "$SHA256  $TARBALL" | sha256sum -c -
rm -rf "$SRC" "$PREFIX"
tar -C "$DEPS" -xf "$TARBALL"
cd "$SRC"
for p in "$REPO"/third_party/patches/x264-*-vita-*.patch; do
    [ -e "$p" ] && patch -p1 --forward < "$p"
done

./configure \
    --prefix="$PREFIX" \
    --host=arm-linux --cross-prefix=arm-vita-eabi- \
    --enable-static --disable-cli --disable-opencl --disable-lavf --disable-swscale \
    --disable-ffms --disable-gpac --disable-lsmash --bit-depth=8 --chroma-format=420 \
    --extra-cflags="-mcpu=cortex-a9 -mfpu=neon -mfloat-abi=hard -O2" \
    > "$DEPS/x264-configure.log" 2>&1 || { tail -20 "$DEPS/x264-configure.log"; exit 1; }
make -j"${JOBS:-8}" > "$DEPS/x264-make.log" 2>&1 || { tail -30 "$DEPS/x264-make.log"; exit 1; }
make install-lib-static > "$DEPS/x264-install.log" 2>&1
grep -E "^(platform|system|asm|bit depth|chroma format|threads|lto|debug|gprof|strip|PIC|visualize)" "$DEPS/x264-configure.log" || true
ls -l "$PREFIX/lib/libx264.a"
