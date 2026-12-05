#!/usr/bin/env bash
# Build the Ren'Py Cython module probe for the Vita.
#
# Requires:
#   VITASDK set, arm-vita-eabi-gcc on PATH
#   an out-of-tree CPython 3.12.8 cross-build (docs/CPYTHON_VITA_PROBE.md)
#   a Ren'Py source tree at the pinned commit (docs/UPSTREAM_BASELINE.md)
#   Cython on PATH, or CYTHON=/path/to/cython
#
# Usage:
#   CPYTHON_BUILD=/path/to/build-vita \
#   RENPY_SRC=/path/to/renpy \
#   CYTHON=/path/to/cython \
#   ./build.sh [outdir]

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
: "${CPYTHON_BUILD:?set CPYTHON_BUILD to the CPython cross-build directory}"
: "${RENPY_SRC:?set RENPY_SRC to the RenPy source tree}"
: "${CYTHON:=cython}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:-$here/build}"
mkdir -p "$out"

CC="${CC:-arm-vita-eabi-gcc}"
PYTHON_SRC="${PYTHON_SRC:-$CPYTHON_BUILD/../Python-3.12.8}"

VITA_STUBS=(
  -lSceKernelThreadMgr_stub
  -lSceKernelModulemgr_stub
  -lSceProcessmgr_stub
  -lSceLibKernel_stub
  -lSceIofilemgr_stub
)

PY_HELPER_LIBS=(
  "$CPYTHON_BUILD/Modules/_decimal/libmpdec/libmpdec.a"
  "$CPYTHON_BUILD/Modules/_hacl/libHacl_Hash_SHA2.a"
  "$CPYTHON_BUILD/Modules/expat/libexpat.a"
)

PY_LIBS=(-lz -lbz2 -llzma -lm -lpthread)

set -x

# Generate C from the pinned Ren'Py source, using Ren'Py's own Cython flags.
(
  cd "$RENPY_SRC"
  "$CYTHON" -Isrc -Isrc/pygame/include -Igen -I. \
    -X profile=False \
    -X embedsignature=True \
    -X embedsignature.format=python \
    renpy/pydict.pyx -o "$out/pydict.c"
)

# Cross-compile the generated extension for the Vita Python ABI.
"$CC" \
  -std=gnu11 -O2 -Wall -Wextra \
  -DSSIZE_MAX=2147483647 \
  -Wl,-q -Wl,-z,nocopyreloc \
  -I"$CPYTHON_BUILD" \
  -I"$PYTHON_SRC/Include" \
  -I"$VITASDK/arm-vita-eabi/include" \
  -c "$out/pydict.c" -o "$out/pydict.o"

"$CC" \
  -std=gnu11 -O2 -Wall -Wextra \
  -DSSIZE_MAX=2147483647 \
  -Wl,-q -Wl,-z,nocopyreloc \
  -I"$CPYTHON_BUILD" \
  -I"$PYTHON_SRC/Include" \
  -I"$VITASDK/arm-vita-eabi/include" \
  -o "$out/cython_probe.elf" \
  "$here/probe.c" \
  "$out/pydict.o" \
  -Wl,--start-group \
    "$CPYTHON_BUILD/libpython3.12.a" \
    "${PY_HELPER_LIBS[@]}" \
  -Wl,--end-group \
  "${PY_LIBS[@]}" \
  "${VITA_STUBS[@]}" \
  -L"$VITASDK/arm-vita-eabi/lib"

"$VITASDK/bin/vita-elf-create" \
  "$out/cython_probe.elf" "$out/cython_probe.velf"

# --- relocation guard -------------------------------------------------
# A Vita module is an ET_SCE_RELEXEC image that the kernel relocates at load
# time. vita-elf-create can only describe relocations that are still in the
# ELF, and those only survive the link with -Wl,-q (--emit-relocs), which the
# official VitaSDK toolchain file always passes. Without them the kernel cannot
# fix the absolute addresses baked into movw/movt pairs and the program dies
# before main() with a prefetch abort (docs/TEST_REPORT.md section 7c).
# Fail the build rather than ship that again.
rel_hex=$(arm-vita-eabi-readelf -S "$out/cython_probe.velf" | awk '$2==".sce.rel"{print $6}')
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

"$VITASDK/bin/vita-make-fself" -c -s \
  "$out/cython_probe.velf" "$out/cython_probe.self"

echo
echo "ELF image (text+data+bss):"
arm-vita-eabi-size "$out/cython_probe.elf"
echo "Packaged SELF:"
ls -l "$out/cython_probe.self"
