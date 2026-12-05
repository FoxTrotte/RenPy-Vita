#!/usr/bin/env bash
# Verify that the CPython helper archives contain no GOT-based relocations.
#
# CPython builds libmpdec and libexpat with -fPIC ($(CCSHARED)). PIC code on
# ARM addresses external symbols through the GOT, which produces
# R_ARM_BASE_PREL (25) and R_ARM_GOT_BREL (26) relocations. The static linker
# resolves them, but with -Wl,-q they survive into the final ELF, and
# vita-elf-create cannot translate them into .sce.rel entries ("Invalid
# relocation type 25!"). Nothing on the Vita side shares these archives, so
# PIC is pure cost; build_cpython.sh strips $(CCSHARED) for these two targets
# and this check guards that fix.
#
# Usage: tests/device/cpython_probe/check_no_got_relocs.sh <archive> [...]

set -euo pipefail
: "${VITASDK:?VITASDK must be set}"

rc=0
for lib in "$@"; do
    d="$(mktemp -d)"
    trap 'rm -rf "$d"' EXIT
    (cd "$d" && "${VITASDK}/bin/arm-vita-eabi-ar" x "$(cd "$(dirname "$lib")" && pwd)/$(basename "$lib")")
    for o in "$d"/*.o; do
        n="$("${VITASDK}/bin/arm-vita-eabi-readelf" -r "$o" 2>/dev/null | awk 'NF>=5 && $2 ~ /^[0-9a-f]{8}$/ {t=strtonum("0x" substr($2,7)); if (t==25||t==26) c++} END{print c+0}')"
        if [ "$n" -gt 0 ]; then
            echo "FAIL: $(basename "$lib")/$(basename "$o"): $n GOT-based relocations (types 25/26)" >&2
            rc=1
        fi
    done
    rm -rf "$d"
    trap - EXIT
    echo "ok: $(basename "$lib") has no GOT-based relocations"
done
exit "$rc"
