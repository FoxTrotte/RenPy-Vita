#!/usr/bin/env bash
# Builds the RenPy-Vita video fixture into DEST (TEST_REPORT 7bv).
#
#   tests/fixtures/video_game/make_fixture.sh DEST
#
# Copies the fixture game to DEST and generates its synthetic clips into
# DEST/game/movies with make_clip.c, compiled against the PC's FFmpeg
# (needs the libavcodec/libavformat development headers and the libvpx,
# libtheora and libx264 encoders, as Ubuntu's FFmpeg has). The clips are
# generated, not committed: about 9 MB, and reproducible from the source.

set -euo pipefail

DEST="${1:?usage: make_fixture.sh DEST}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cc -std=c11 -O2 -Wall -Wextra -Werror -D_DEFAULT_SOURCE -o "$WORK/make_clip" "$HERE/make_clip.c" \
    $(pkg-config --cflags --libs libavformat libavcodec libavutil) -lm

rm -rf "$DEST"
mkdir -p "$DEST"
cp -r "$HERE/game" "$DEST/game"
mkdir -p "$DEST/game/movies"

# name encoder width height seconds fps kbps (bitrates in the range of the
# VP9 movies in the game that prompted this, 7bu)
while read -r name enc w h s fps kbps; do
    [ -z "$name" ] && continue
    "$WORK/make_clip" "$DEST/game/movies/$name" "$enc" "$w" "$h" "$s" "$fps" "$kbps"
    printf '%-22s %8d bytes\n' "$name" "$(stat -c %s "$DEST/game/movies/$name")"
done <<'EOF'
vp9_1920x1080.webm  libvpx-vp9 1920 1080 6 30 4000
vp9_1280x720.webm   libvpx-vp9 1280  720 6 30 2000
vp9_960x540.webm    libvpx-vp9  960  540 6 30 1200
vp8_960x540.webm    libvpx      960  540 6 30 1200
theora_960x540.ogv  libtheora   960  540 6 30 1500
h264_960x540.mp4    libx264     960  540 6 30 1200
h264_1280x720.mp4   libx264    1280  720 6 30 2000
EOF
