#!/usr/bin/env bash
# Pack renpy7.zip (D-068, docs/RENPY7_PLAN.md R7-3): the Python side of the
# Ren'Py 7.8.7 engine as Python 2.7.18 bytecode, for renpy7.bin and the host
# twin (run_host_twin7.py imports the engine from this same file).
#
# Contents, from the scratch trees build_renpy7_native.sh compiled (so the
# Python matches the native modules it was built with):
#   renpy/        the engine package, with vc_version.py (7.8.7.25031702);
#                 not renpy/common, which is engine data
#                 (tools/stage_engine_data.py, under app0:/r7/renpy/common)
#   pygame_sdl2/  its Python modules (the Cython ones are linked in)
#   runtime/renpy/python_patches_7/*.patch  applied to the staged Python
#   runtime/renpy/overlay7/*.py  stand-ins for native modules not built
#                 (_renpytfd); each must replace a .pyx and shadow no .py.
# Bytecode only, co_filename app0:/renpy7.zip/<name> (tools/pack_python27_zip.py).
#
# Usage: tests/device/renpy7_native/pack_renpy7_zip.sh   (after build_renpy7_native.sh)
# Output: $BASE/r7/renpy7.zip
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
R7="$BASE/r7"
N="$R7/native"
PY2="$R7/host-python2/bin/python2.7"
STAGE="$R7/renpy7-stage"

[ -f "$N/renpy/renpy/vc_version.py" ] || { echo "run build_renpy7_native.sh first" >&2; exit 1; }

rm -rf "$STAGE"
mkdir -p "$STAGE"
rsync -a --exclude '/common/' --include '*/' --include '*.py' --exclude '*' --prune-empty-dirs \
    "$N/renpy/renpy/" "$STAGE/renpy/"
rsync -a --include '*/' --include '*.py' --exclude '*' --prune-empty-dirs \
    "$N/pygame_sdl2/src/pygame_sdl2/" "$STAGE/pygame_sdl2/"
# Patches to the engine's Python (runtime/renpy/python_patches_7/README.md),
# on the staged copy only.
for p in "$REPO"/runtime/renpy/python_patches_7/*.patch; do
    [ -e "$p" ] || continue
    patch -s -p1 -d "$STAGE" < "$p"
    echo "applied $(basename "$p")"
done
for f in "$REPO"/runtime/renpy/overlay7/*.py; do
    name="$(basename "$f" .py)"
    [ -f "$N/renpy/module/$name.pyx" ] || { echo "overlay7 $name.py stands in for no upstream .pyx" >&2; exit 1; }
    [ ! -e "$STAGE/$name.py" ] || { echo "overlay7 $name.py would shadow an upstream module" >&2; exit 1; }
    cp "$f" "$STAGE/"
done

"$PY2" "$REPO/tools/pack_python27_zip.py" --archive app0:/renpy7.zip --all "$R7/renpy7.zip" "$STAGE"
sha256sum "$R7/renpy7.zip"
