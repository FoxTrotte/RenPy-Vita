#!/usr/bin/env bash
# Cross-build the COMPLETE upstream Ren'Py native module set for the Vita.
#
# Replaces the per-module approach of ../renpy_modules/ (which built only
# cslots + astsupport). The module list, extra C sources and Cython flags are
# taken from upstream setup.py itself (collect_extensions.py), using
# upstream's RENPY_STATIC mode so every init function gets a unique,
# package-qualified name (PyInit_renpy_pygame_display, ...).
#
# Output (all under $CPYTHON_BUILD/renpy-native/):
#   extensions.json          upstream's module list, as collected
#   obj/                     one .o per source file
#   librenpy_native.a        everything, ready to link with libpython3.12.a
#   renpy_native_inittab.c   _inittab table for PyImport_ExtendInittab
#   build.log                full compiler output
#
# Usage:
#   CPYTHON_BUILD=$PWD/../build-cpython \
#     tests/device/renpy_native/build_renpy_native.sh
#
# Requires (installed once, see docs/NATIVE_BUILD.md):
#   vdpm: sdl2 sdl2_image freetype harfbuzz ffmpeg libwebp libpng libjpeg-turbo zlib
#   fribidi 1.0.16 cross-built into $VITASDK/arm-vita-eabi
#   $CPYTHON_BUILD/cyvenv-3.2.4 with cython==3.2.4 (upstream uv.lock pin)

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"
: "${CPYTHON_BUILD:?set CPYTHON_BUILD to the build-cpython directory}"
export PATH="$VITASDK/bin:$PATH"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
N="$CPYTHON_BUILD/renpy-native"
SRC="$N/src"
CYVENV="${CYVENV:-$CPYTHON_BUILD/cyvenv-3.2.4}"
PYTHON_SRC="${PYTHON_SRC:-$CPYTHON_BUILD/Python-3.12.8}"
CC=arm-vita-eabi-gcc
CXX=arm-vita-eabi-g++
SYSINC="$VITASDK/arm-vita-eabi/include"

# Modules deliberately NOT built, with the reason. Each must have a
# documented replacement or be optional upstream.
#   renpy.tfd          tinyfiledialogs = desktop file dialogs. A Python
#                      stand-in answering every dialog as closed is shipped
#                      (runtime/renpy/overlay/renpy/tfd.py): some games import
#                      _renpytfd unconditionally (TEST_REPORT 7bu).
#   renpy.gl2.assimp   needs the assimp C++ library (3D glTF models). A
#                      Python stub raising a clear "unsupported" error is
#                      shipped instead (runtime/renpy/overlay/renpy/gl2/).
SKIP=" renpy.tfd renpy.gl2.assimp "

# No -fsingle-precision-constant (it was here until TEST_REPORT 7bv): it turns
# every floating-point literal into a float, which changes upstream's
# arithmetic. ffmedia's movie clock, av_gettime() * 1e-6, became a float with
# about two minutes of resolution, so no movie got past its first frame.
COMMON_FLAGS=(
  -O2 -g0 -ffunction-sections -fdata-sections
  -fno-strict-aliasing
  -Wno-unused-function -Wno-deprecated-declarations
  -DSSIZE_MAX=2147483647
  -D__vita__
  -I"$CPYTHON_BUILD/cross" -I"$PYTHON_SRC/Include"
  -I"$SYSINC" -I"$SYSINC/SDL2" -I"$SYSINC/freetype2" -I"$SYSINC/harfbuzz"
  -I"$SYSINC/fribidi"
)

compile_one() {
    local name="$1" lang="$2" src="$3" incs="$4" defs="$5"
    local base obj compiler std
    base="$(basename "$src")"
    obj="$N/obj/${base%.*}.o"
    local -a args=()
    IFS=';' read -ra inc_arr <<< "$incs"
    for d in "${inc_arr[@]}"; do [ -n "$d" ] && args+=(-I"$d"); done
    IFS=';' read -ra def_arr <<< "$defs"
    for d in "${def_arr[@]}"; do [ -n "$d" ] && args+=(-D"$d"); done
    if [ "$lang" = "c++" ]; then compiler=$CXX; std=-std=gnu++17; else compiler=$CC; std=-std=gnu99; fi
    if "$compiler" $std "${COMMON_FLAGS[@]}" "${args[@]}" -c "$src" -o "$obj" > "$obj.log" 2>&1; then
        echo "ok    $name  $base"
    else
        echo "FAIL  $name  $base  (see $obj.log)"
    fi
}

# Self-invocation used by xargs below: one compile per process.
if [ "${1:-}" = "--compile-one" ]; then
    shift
    compile_one "$@"
    exit 0
fi

mkdir -p "$N/obj"
: > "$N/build.log"

# 1. Scratch copy of the pinned source (setup.py writes tmp/ inside it).
rsync -a --delete --exclude tmp --exclude .git "$CPYTHON_BUILD/renpy-src/" "$SRC/"

# 1a. RenPy-Vita C headers the patches include (src/ is on the include path
#     of every extension): runtime/renpy/native/*.h.
cp "$here/../../../runtime/renpy/native/"*.h "$SRC/src/"

# 1b. Vita patches to upstream C/Cython sources, applied to the scratch copy
#     only. Each patch is listed in runtime/renpy/native_patches/README.md.
for p in "$here/../../../runtime/renpy/native_patches/"*.patch; do
    [ -e "$p" ] || continue
    patch -s -p1 -d "$SRC" < "$p"
    echo "applied $(basename "$p")" >> "$N/build.log"
done

# 2. Cython generation, driven by upstream setup.py.
RENPY_STATIC=1 RENPY_CYTHON="$CYVENV/bin/cython" \
  "$CYVENV/bin/python" "$here/collect_extensions.py" "$SRC" "$N/extensions.json" \
  >> "$N/build.log" 2>&1

# 3. Plan the compile: one job per unique source file. Shared C helpers
#    (src/ftsupport.c is listed by both ftfont and hbfont) must be compiled
#    once, otherwise the static link sees duplicate symbols.
"$CYVENV/bin/python" - "$N/extensions.json" "$SKIP" > "$N/jobs.txt" <<'EOF'
import json, sys
data = json.load(open(sys.argv[1]))
skip = set(sys.argv[2].split())
seen = set()
for m in data["modules"]:
    if m["name"] in skip:
        continue
    for s in m["sources"]:
        if s in seen:
            continue
        seen.add(s)
        incs = ";".join(m["include_dirs"])
        defs = ";".join(f"{k}={v}" if v is not None else k for k, v in m["define_macros"])
        print("\t".join([m["name"], m["language"], s, incs, defs]))
EOF

rm -f "$N"/obj/*.o "$N"/obj/*.log
results="$N/compile-results.txt"
tr '\t\n' '\0\0' < "$N/jobs.txt" \
  | xargs -0 -n5 -P"$(nproc)" "$0" --compile-one > "$results"

cat "$N"/obj/*.log >> "$N/build.log" 2>/dev/null || true
sort "$results"
fails=$(grep -c '^FAIL' "$results" || true)
oks=$(grep -c '^ok' "$results" || true)
echo
echo "compiled: $oks ok, $fails failed"
[ "$fails" -eq 0 ] || { echo "error: compile failures; see $N/build.log" >&2; exit 1; }

# 4. Archive.
rm -f "$N/librenpy_native.a"
arm-vita-eabi-ar rcs "$N/librenpy_native.a" "$N"/obj/*.o

# 5. Inittab, from the same module list (static names follow upstream's
#    RENPY_STATIC rule: PyInit_ + dotted name with '.' -> '_').
"$CYVENV/bin/python" - "$N/extensions.json" "$SKIP" > "$N/renpy_native_inittab.c" <<'EOF'
import json, sys
data = json.load(open(sys.argv[1]))
skip = set(sys.argv[2].split())
mods = [m["name"] for m in data["modules"] if m["name"] not in skip]
print("/* Generated by tests/device/renpy_native/build_renpy_native.sh. Do not edit. */")
print("#include <Python.h>\n")
for n in mods:
    print(f"PyMODINIT_FUNC PyInit_{n.replace('.', '_')}(void);")
print("\nstruct _inittab renpy_native_inittab[] = {")
for n in mods:
    print(f'    {{"{n}", PyInit_{n.replace(".", "_")}}},')
print("    {NULL, NULL}\n};")
print(f"\nconst int renpy_native_module_count = {len(mods)};")
EOF

echo "library: $N/librenpy_native.a ($(stat -c %s "$N/librenpy_native.a") bytes)"
echo "inittab: $N/renpy_native_inittab.c ($(grep -c '{"' "$N/renpy_native_inittab.c") modules)"
