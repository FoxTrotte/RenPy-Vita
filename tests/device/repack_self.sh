#!/usr/bin/env bash
# Repackage an existing Vita SELF without rebuilding the program.
#
# Usage:
#   ./repack_self.sh <in.self> <out.self> [extra vita-make-fself flags...]
#
# Examples:
#   # rebuild with the renderer app's packaging (safe authid, ASLR on)
#   ./repack_self.sh cpython_probe.self cpython_probe_safe.self -s
#
#   # disable ASLR so a program linked without -Wl,-q loads at its link
#   # address and its un-relocated absolute addresses stay valid
#   ./repack_self.sh cpython_probe.self cpython_probe_na.self -s -na
#
# The SELF keeps the program headers and the segment bytes, so a VELF can be
# rebuilt from it (tools/vita_self.py) and handed back to vita-make-fself.
# Section headers are not stored in a SELF and are not needed for this.
#
# Verified on the renderer app: rebuilding its VELF from its SELF and running
# `vita-make-fself -c -s` reproduces the CMake-produced SELF except for
# elf_filesize, the control-info copies of the sizes, and the module info's
# dbg_fingerprint (which vita-make-fself recomputes). Segment contents,
# module info and .sce.rel are byte-identical.

set -euo pipefail

if [ "$#" -lt 2 ]; then
    echo "usage: $0 <in.self> <out.self> [vita-make-fself flags...]" >&2
    exit 2
fi

: "${VITASDK:?VITASDK must be set}"

in_self="$1"
out_self="$2"
shift 2

[ -f "$in_self" ] || { echo "error: no such SELF: $in_self" >&2; exit 1; }

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

python3 "$repo/tools/vita_self.py" extract "$in_self" "$work/rebuild.velf"

"$VITASDK/bin/vita-make-fself" -c "$@" "$work/rebuild.velf" "$out_self"

echo
python3 "$repo/tools/vita_self.py" info "$out_self"
