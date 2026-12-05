#!/usr/bin/env bash
# Cross-build the upstream Ren'Py Cython modules the runtime needs first.
#
# The engine import graph is being walked in dependency order (docs/
# UPSTREAM_AUDIT.md section 4). Host discovery (2026-11-18) established that
# `import renpy.ast` needs exactly these compiled modules on top of the pure
# Python tree, plus a generated renpy/vc_version.py:
#
#   renpy.cslots       compressed object slots (renpy/ast.py imports it)
#   renpy.astsupport   hash32/PyExpr helpers (renpy/ast.py imports it)
#
# Both use only cpython-level Cython APIs, so the pydict cross-build recipe
# applies unchanged. Output objects are linked into the application.
#
# Usage:
#   CPYTHON_BUILD=/path/to/build-cpython RENPY_SRC=/path/to/renpy \
#   CYTHON=/path/to/cython ./build_renpy_modules.sh

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
: "${CPYTHON_BUILD:?set CPYTHON_BUILD to the CPython cross-build directory}"
: "${RENPY_SRC:?set RENPY_SRC to the pinned RenPy source tree}"
: "${CYTHON:=cython}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${CPYTHON_BUILD}/renpy-modules"
mkdir -p "$out"

CC="${CC:-arm-vita-eabi-gcc}"
PYTHON_SRC="${PYTHON_SRC:-$CPYTHON_BUILD/Python-3.12.8}"

MODULES=(cslots astsupport)

for mod in "${MODULES[@]}"; do
    src="$RENPY_SRC/renpy/${mod}.pyx"
    [ -f "$src" ] || { echo "error: missing $src" >&2; exit 1; }

    "$CYTHON" -3 -I"$RENPY_SRC" "$src" -o "$out/${mod}.c"

    "$CC" \
      -std=gnu11 -O2 -Wall -Wextra \
      -DSSIZE_MAX=2147483647 \
      -Wl,-q -Wl,-z,nocopyreloc \
      -I"$CPYTHON_BUILD/cross" \
      -I"$PYTHON_SRC/Include" \
      -I"$VITASDK/arm-vita-eabi/include" \
      -c "$out/${mod}.c" -o "$out/${mod}.o"

    echo "built $out/${mod}.o"
done

echo
echo "Ren'Py modules cross-built. Object sizes:"
ls -l "$out"/*.o
