#!/usr/bin/env bash
# Build the RenPy-Vita startup stage probe.
#
# Usage:
#   ./build.sh [small|big] [outdir]
#
#   small : ~700 KB image, comparable to the renderer app
#   big   : same source padded to ~5.5 MB of RX plus 300 KB of .bss, i.e. the
#           same shape as the CPython probe image
#
# Environment:
#   PROBE_NO_RELOCS=1  omit -Wl,-q (--emit-relocs). This reproduces how the
#                      Phase 4 probes were linked and is expected to crash on
#                      hardware if the kernel relocates the module.
#   FSELF_SAFE=        empty value omits vita-make-fself -s (the Phase 4
#                      probes' authid 0x2F00000000000001).
#
# Defaults match what the official VitaSDK CMake toolchain does for the
# renderer app, which is the only build known to run on hardware:
#   -Wl,-q -Wl,-z,nocopyreloc  +  vita-elf-create  +  vita-make-fself -c -s
#
# Requires VITASDK on PATH. No CPython and no Ren'Py source are needed.

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
variant="${1:-small}"
out="${2:-$here/build}"

case "$variant" in
    small|big) ;;
    *) echo "usage: $0 [small|big] [outdir]" >&2; exit 2 ;;
esac

mkdir -p "$out"
out="$(cd "$out" && pwd)"

CC="${CC:-arm-vita-eabi-gcc}"

extra=()
if [ "$variant" = "big" ]; then
    extra+=(-DBIG_IMAGE)
fi

# Link mode. The VitaSDK toolchain file always passes -Wl,-q, because the Vita
# loader relocates modules and needs .sce.rel to do it. A bare gcc command
# line does not, which is the difference under test.
suffix=""
link_flags=()
if [ "${PROBE_NO_RELOCS:-0}" = "1" ]; then
    suffix="${suffix}_noq"
else
    link_flags+=(-Wl,-q -Wl,-z,nocopyreloc)
fi

# vita-make-fself -s selects the "safe" authid (0x2F00000000000002).
safe_flag="${FSELF_SAFE--s}"
if [ -z "$safe_flag" ]; then
    suffix="${suffix}_nosafe"
fi

name="stage_${variant}${suffix}"

set -x
"$CC" \
    -std=gnu11 -O2 -g -Wall -Wextra \
    -ffunction-sections -fdata-sections \
    "${extra[@]}" "${link_flags[@]}" \
    -o "$out/${name}.elf" \
    "$here/probe.c"

"$VITASDK/bin/vita-elf-create" \
    "$out/${name}.elf" "$out/${name}.velf"

"$VITASDK/bin/vita-make-fself" -c ${safe_flag} \
    "$out/${name}.velf" "$out/${name}.self"
set +x

echo
echo "ELF image (text+data+bss):"
arm-vita-eabi-size "$out/${name}.elf"
echo
echo "Link-time symbol addresses:"
arm-vita-eabi-nm "$out/${name}.elf" \
    | grep -E " (main|log_init|probe_ctor_first|probe_ctor_last|probe_reloc_main|probe_reloc_init_array|__init_array_start|__init_array_end)$"
echo
echo "Relocation table in the packaged SELF:"
arm-vita-eabi-readelf -S "$out/${name}.velf" | grep -E "sce\.rel" || true
echo
ls -l "$out/${name}.self"
