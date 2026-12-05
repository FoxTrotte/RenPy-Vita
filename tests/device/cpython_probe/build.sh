#!/usr/bin/env bash
# Build the CPython embedding probe for the Vita.
#
# Requires:
#   VITASDK set, arm-vita-eabi-gcc on PATH
#   an out-of-tree CPython 3.12.8 cross-build (see docs/CPYTHON_VITA_PROBE.md)
#
# Usage:
#   CPYTHON_BUILD=/path/to/cpython/build-vita ./build.sh [outdir]

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
: "${CPYTHON_BUILD:?set CPYTHON_BUILD to the CPython cross-build directory}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:-$here/build}"
mkdir -p "$out"

CC="${CC:-arm-vita-eabi-gcc}"

# VitaSDK stub libraries needed by the probe's VitaSDK calls.
VITA_STUBS=(
  -lSceKernelThreadMgr_stub
  -lSceKernelModulemgr_stub
  -lSceProcessmgr_stub
  -lSceLibKernel_stub
  -lSceIofilemgr_stub
)

# Static helper archives that libpython3.12.a's built-in modules depend on.
PY_HELPER_LIBS=(
  "$CPYTHON_BUILD/Modules/_decimal/libmpdec/libmpdec.a"
  "$CPYTHON_BUILD/Modules/_hacl/libHacl_Hash_SHA2.a"
  "$CPYTHON_BUILD/Modules/expat/libexpat.a"
)

# zlib/bz2/lzma/m/pthread are the modules CPython built statically.
PY_LIBS=(-lz -lbz2 -llzma -lm -lpthread)

set -x
"$CC" \
  -std=gnu11 -O2 -Wall -Wextra \
  -Wl,-q -Wl,-z,nocopyreloc \
  -I"$CPYTHON_BUILD/../Python-3.12.8/Include" \
  -I"$CPYTHON_BUILD" \
  -I"$VITASDK/arm-vita-eabi/include" \
  -o "$out/cpython_probe.elf" \
  "$here/probe.c" \
  -Wl,--start-group \
    "$CPYTHON_BUILD/libpython3.12.a" \
    "${PY_HELPER_LIBS[@]}" \
  -Wl,--end-group \
  "${PY_LIBS[@]}" \
  "${VITA_STUBS[@]}" \
  -L"$VITASDK/arm-vita-eabi/lib"

"$VITASDK/bin/vita-elf-create" \
  "$out/cpython_probe.elf" "$out/cpython_probe.velf"

# --- relocation guard -------------------------------------------------
# A Vita module is an ET_SCE_RELEXEC image that the kernel relocates at load
# time. vita-elf-create can only describe relocations that are still in the
# ELF, and those only survive the link with -Wl,-q (--emit-relocs), which the
# official VitaSDK toolchain file always passes. Without them the kernel cannot
# fix the absolute addresses baked into movw/movt pairs and the program dies
# before main() with a prefetch abort (docs/TEST_REPORT.md section 7c).
# Fail the build rather than ship that again.
rel_hex=$(arm-vita-eabi-readelf -S "$out/cpython_probe.velf" | awk '$2==".sce.rel"{print $6}')
if [ -z "$rel_hex" ]; then
    echo "error: no .sce.rel in the VELF; the link is missing -Wl,-q" >&2
    exit 1
fi
rel_size=$((16#$rel_hex))
echo "relocation table: $rel_hex bytes ($((rel_size / 12)) entries)"
if [ "$rel_size" -lt 12000 ]; then
    echo "error: .sce.rel is only $rel_size bytes; expected > 12000 for a" >&2
    echo "       CPython-sized image. Did the link lose -Wl,-q?" >&2
    exit 1
fi

# -c compresses the SELF. The stripped VELF is the true in-memory image size.
"$VITASDK/bin/vita-make-fself" -c -s \
  "$out/cpython_probe.velf" "$out/cpython_probe.self"

echo
echo "ELF image (text+data+bss):"
arm-vita-eabi-size "$out/cpython_probe.elf"
echo "Packaged SELF:"
ls -l "$out/cpython_probe.self"
