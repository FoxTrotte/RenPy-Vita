#!/usr/bin/env bash
# Build FFmpeg 9.0.2 for the app (D-055, TEST_REPORT 7bu).
#
# Same release and the same configure base as the SDK's vdpm package
# (vitasdk/packages ffmpeg/VITABUILD: ffmpeg-9.0.2 tarball, no patches), so
# Ren'Py's ffmedia, compiled against the SDK headers, links unchanged. Changes:
#   - video decoders Ren'Py games use: vp8, vp9, theora, h264 (+ parsers);
#     the SDK build has only mpeg4, cinepak and svq1, so WebM/OGV/MP4 movies
#     could not play;
#   - MPEG-1/2 movies (.mpg/.mpeg, D-070): the mpegps/mpegts/mpegvideo
#     demuxers, mpeg1video/mpeg2video/mp2 decoders and the mpegvideo parser,
#     as upstream renpy-build's tasks/ffmpeg.py enables them; without them
#     such a movie could neither play nor be converted on the Vita;
#   - no -ffast-math (it removed isfinite() from av_ts_make_time_string2,
#     a 25-42 s stall per sound opened, TEST_REPORT 7bo);
#   - no --enable-small (size over speed; video decoding needs the speed);
#   - decoding only: no encoders, muxers or libmp3lame;
#   - h264_vita: the Vita's hardware H.264 decoder (SceAvcdec), source
#     platform/vita/ffmpeg/vitaavcdec.c, registered by
#     third_party/patches/ffmpeg-9.0.2-vita-avcdec.patch (D-058); the app
#     picks it over the software h264 decoder (platform/vita/video_hw.c);
#   - for converting movies on the Vita (D-059): --enable-gpl with libx264
#     (tests/device/renpy_native/build_x264.sh, run first) and the Matroska
#     muxer. GPL allowed by the owner (D-057).
#
# Usage:  tests/device/renpy_native/build_ffmpeg.sh
# Output: $CPYTHON_BASE/deps/ffmpeg-9.0.2-renpyvita/{lib,include}

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
VER=9.0.2
DEPS="$BASE/deps"
TARBALL="$DEPS/ffmpeg-$VER.tar.xz"
SRC="$DEPS/ffmpeg-$VER"
PREFIX="$DEPS/ffmpeg-$VER-renpyvita"
X264="$DEPS/x264-b35605ac-renpyvita"
[ -f "$X264/lib/libx264.a" ] || { echo "missing $X264: run build_x264.sh first" >&2; exit 1; }
export PKG_CONFIG_LIBDIR="$X264/lib/pkgconfig" PKG_CONFIG_PATH=
export PATH="$VITASDK/bin:$PATH"

mkdir -p "$DEPS"
if [ ! -f "$TARBALL" ]; then
    curl -fsSL -o "$TARBALL.part" "https://ffmpeg.org/releases/ffmpeg-$VER.tar.xz"
    mv "$TARBALL.part" "$TARBALL"
fi
sha256sum "$TARBALL"
rm -rf "$SRC" "$PREFIX"
tar -C "$DEPS" -xf "$TARBALL"
cd "$SRC"
patch -p1 --forward < "$REPO/third_party/patches/ffmpeg-9.0.2-vita-avcdec.patch"
cp "$REPO/platform/vita/ffmpeg/vitaavcdec.c" libavcodec/vitaavcdec.c

./configure \
    --prefix="$PREFIX" \
    --enable-cross-compile --cross-prefix="$VITASDK/bin/arm-vita-eabi-" \
    --arch=armv7-a --cpu=cortex-a9 --target-os=none \
    --disable-shared --enable-static --disable-runtime-cpudetect \
    --disable-armv5te --disable-armv6t2 \
    --disable-programs --disable-doc --disable-network --disable-debug \
    --disable-everything \
    --enable-decoder='aac,adpcm_ima_qt,alac,ape,ac3,cinepak,flac,mp2,mp3,mpeg1video,mpeg2video,mpeg4,opus,pcm_s16le,pcm_s24le,pcm_s32le,pcm_s8,pcm_u8,svq1,tta,vorbis,wmalossless,wavpack,vp8,vp9,theora,h264,h264_vita' \
    --enable-demuxer='aac,ac3,aiff,ape,asf,avi,caf,cine,flac,matroska,mp3,mp4,m4a,mpegps,mpegts,mpegvideo,pcm_s16le,pcm_s24le,pcm_s32le,pcm_s8,pcm_u8,ogg,opus,tta,wav,webm,wv,mov' \
    --enable-parser='aac,ac3,flac,h263,mpeg4video,mpegaudio,mpegvideo,opus,vorbis,vp8,vp9,h264' \
    --enable-protocol=file \
    --enable-bsf=h264_mp4toannexb \
    --enable-gpl --enable-libx264 --enable-encoder=libx264 --enable-muxer=matroska \
    --pkg-config=pkg-config \
    --enable-swscale --enable-swresample \
    --extra-cflags='-std=gnu11 -Wno-error=implicit-function-declaration -Wno-error=int-conversion -Wno-error=incompatible-pointer-types -Wl,-q -O2 -ftree-vectorize -fomit-frame-pointer -D_BSD_SOURCE' \
    --disable-bzlib --disable-iconv --disable-lzma --disable-sdl2 --disable-securetransport --disable-xlib \
    --enable-pthreads > "$DEPS/ffmpeg-configure.log" 2>&1 || { tail -20 "$DEPS/ffmpeg-configure.log"; exit 1; }

make -j"${JOBS:-8}" > "$DEPS/ffmpeg-make.log" 2>&1 || { tail -30 "$DEPS/ffmpeg-make.log"; exit 1; }
make install > "$DEPS/ffmpeg-install.log" 2>&1
grep -E "^(Enabled decoders|vp9|vp8|theora|h264)" -A2 "$DEPS/ffmpeg-configure.log" | head -12 || true
ls -l "$PREFIX/lib"/*.a
