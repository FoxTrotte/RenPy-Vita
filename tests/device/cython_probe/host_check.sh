#!/usr/bin/env bash
# Host-side check for the Cython module that the Vita probe links.
#
# This does not replace a device run. It proves that the Cython-generated C
# for renpy/pydict.pyx is valid and that the module's API behaves as expected
# when built against the same Python 3.12 version the Vita runtime uses.
#
# Requires:
#   RENPY_SRC    Ren'Py source tree at the pinned commit
#   HOST_PYTHON  a Python 3.12 interpreter with development headers
#   CYTHON       the cython executable (default: cython)
#
# Usage:
#   RENPY_SRC=/path/to/renpy \
#   HOST_PYTHON=/path/to/python3.12 \
#   CYTHON=/path/to/cython \
#   ./host_check.sh [outdir]

set -euo pipefail

: "${RENPY_SRC:?set RENPY_SRC to the RenPy source tree}"
: "${HOST_PYTHON:?set HOST_PYTHON to a Python 3.12 interpreter}"
: "${CYTHON:=cython}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:-$here/host-build}"
mkdir -p "$out"

CC="${CC:-cc}"
HOST_INCLUDE="${HOST_INCLUDE:-$("$HOST_PYTHON" -c \
  'import sysconfig; print(sysconfig.get_path("include"))')}"
EXT_SUFFIX="$("$HOST_PYTHON" -c \
  'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))')"

set -x

(
  cd "$RENPY_SRC"
  "$CYTHON" -Isrc -Isrc/pygame/include -Igen -I. \
    -X profile=False \
    -X embedsignature=True \
    -X embedsignature.format=python \
    renpy/pydict.pyx -o "$out/pydict.c"
)

"$CC" -shared -fPIC -O2 -Wall -Wextra \
  -I"$HOST_INCLUDE" \
  "$out/pydict.c" -o "$out/pydict$EXT_SUFFIX"

rm -rf "$out/pkg"
mkdir -p "$out/pkg/renpy"
: > "$out/pkg/renpy/__init__.py"
cp "$out/pydict$EXT_SUFFIX" "$out/pkg/renpy/"

set +x

PYTHONPATH="$out/pkg" "$HOST_PYTHON" - <<'PY'
import renpy.pydict as pydict

a, b, c, d = "alpha", "beta", "gamma", "delta"
old = pydict.DictItems({a: 1, b: 2, c: 3})
new = pydict.DictItems({a: 1, b: 20, d: 4})

assert old.as_dict() == {a: 1, b: 2, c: 3}
# Upstream semantics: changed keys keep their old value (rollback data),
# removed and added keys both map to the `deleted` sentinel.
changes = pydict.find_changes(old, new, "DELETED")
assert changes == {b: 2, c: 3, d: "DELETED"}, changes
assert pydict.find_changes(old, pydict.DictItems({a: 1, b: 2, c: 3}),
                           "DELETED") is None

print("HOST_IMPORT_OK", changes)
PY
