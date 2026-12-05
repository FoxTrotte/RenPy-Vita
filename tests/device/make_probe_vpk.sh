#!/usr/bin/env bash
# Package a probe SELF as an installable Vita VPK.
#
# The VPK bundles the pure-Python standard library next to eboot.bin, so the
# installed app finds it at app0:/python312.zip without any manual file copy.
#
# Usage:
#   ./make_probe_vpk.sh <self> <titleid> <title-name> <outdir> [stdlib-zip]
#
# Example:
#   ./make_probe_vpk.sh /tmp/opencode/cpython-probe-build/cpython_probe.self \
#       RPVT00002 "RenPy-Vita CPython Probe" /tmp/opencode/vpk \
#       /tmp/opencode/python312.zip
#
# Requires VITASDK set (vita-mksfoex, vita-pack-vpk).

set -euo pipefail

if [ "$#" -lt 4 ]; then
    echo "usage: $0 <self> <titleid> <title-name> <outdir> [stdlib-zip]" >&2
    exit 2
fi

self="$1"
titleid="$2"
name="$3"
outdir="$4"
stdlib="${5:-}"

: "${VITASDK:?VITASDK must be set}"

for tool in vita-mksfoex vita-pack-vpk; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "error: $tool not found (is VITASDK on PATH?)" >&2
        exit 1
    }
done

[ -f "$self" ] || { echo "error: no such SELF: $self" >&2; exit 1; }

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
icon="$repo/assets/vita/sce_sys/icon0.png"

mkdir -p "$outdir"
outdir="$(cd "$outdir" && pwd)"
base="$(basename "$self" .self)"

sfo="$outdir/$base-param.sfo"
vpk="$outdir/$base.vpk"

vita-mksfoex \
    -s TITLE_ID="$titleid" \
    -s APP_VER=00.01 \
    "$name" "$sfo"

args=(
    -s "$sfo"
    -b "$self"
    -a "$icon=sce_sys/icon0.png"
)

if [ -n "$stdlib" ]; then
    [ -f "$stdlib" ] || { echo "error: no such stdlib zip: $stdlib" >&2; exit 1; }
    args+=(-a "$stdlib=python312.zip")
fi

vita-pack-vpk "${args[@]}" "$vpk"

echo
echo "SFO: $sfo"
echo "VPK: $vpk ($(stat -c %s "$vpk") bytes)"
