#!/usr/bin/env bash
# Build the Ren'Py 7 "host twin" (D-068, R7-2): the engine renpy7.bin runs,
# on x86-64, linked the way renpy7.bin is.
#
# One host interpreter, python2-renpy7, with every Ren'Py 7 native module
# linked in statically and registered from the same generated inittab as
# renpy7.bin, on the host CPython 2.7.18 (same patched tarball, with the
# Vita's GIL hand-off). Same inputs as the Vita build
# (build_renpy7_native.sh): the gen-static C of the same patched scratch
# trees and the same source list (jobs.txt, from upstream's Setup files).
# Python 2 imports a statically linked submodule (renpy.display.render)
# only through the importer in runtime/python2/site.py, which the twin
# loads first, as renpy7.bin does; so the twin takes the device's import
# path, not the .so path of a desktop build.
#
# The Python side is renpy7.zip and python27.zip, the files renpy7.bin ships
# (pack_renpy7_zip.sh, build_python27_zip.sh); run_host_twin7.py sets the
# device's sys.path.
#
# Cannot reproduce: Vita memory/CPU limits, newlib gaps, VitaGL. A host-twin
# pass is not a device pass (CLAUDE.md rule 11).
#
# Usage: tests/device/renpy7_native/build_host_twin7.sh   (after build_renpy7_native.sh)
# Output: $BASE/r7/host-twin/python2-renpy7
set -euo pipefail

BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
R7="$BASE/r7"
N="$R7/native"
T="$R7/host-twin"
HOSTPY="$R7/host-python2"
PKGS="sdl2 SDL2_image libavformat libavcodec libavutil libswresample libswscale harfbuzz freetype2 fribidi libpng libjpeg zlib"

[ -f "$N/jobs.txt" ] || { echo "run build_renpy7_native.sh first" >&2; exit 1; }

rm -rf "$T"
mkdir -p "$T/obj"

# 1. The module list (the inittab's order).
cut -f1 "$N/jobs.txt" | awk '!seen[$0]++' > "$T/modules.txt"

# 2. Every source of jobs.txt, compiled once for the host, as for the Vita.
CFLAGS_PKG="$(pkg-config --cflags $PKGS)"
compile() {
    gcc -std=gnu99 -O1 -w -fno-strict-aliasing -I"$HOSTPY/include/python2.7" -I"$N/include" \
        -I"$N/renpy/module" -I"$N/renpy/module/gen-static" \
        -I"$N/pygame_sdl2" -I"$N/pygame_sdl2/src" -I"$N/pygame_sdl2/gen-static" \
        $CFLAGS_PKG -c "$1" -o "$2"
}
fails=0
objs=()
while IFS=$'\t' read -r name src; do
    obj="$T/obj/$(basename "${src%.*}").o"
    if compile "$src" "$obj" > "$obj.log" 2>&1; then
        objs+=("$obj")
    else
        echo "FAIL $name $(basename "$src") (see $obj.log)"
        fails=$((fails + 1))
    fi
done < "$N/jobs.txt"
[ "$fails" -eq 0 ] || { echo "host twin: $fails sources failed" >&2; exit 1; }

# 3. The interpreter: Py_Main with the inittab renpy7.bin uses.
cat > "$T/obj/twin_main.c" <<'EOF'
/* Host twin of renpy7.bin's module registration (pyhost2.c). */
#include <Python.h>
extern struct _inittab renpy7_native_inittab[];
int main(int argc, char **argv)
{
    if (PyImport_ExtendInittab(renpy7_native_inittab) != 0)
        return 1;
    return Py_Main(argc, argv);
}
EOF
compile "$T/obj/twin_main.c" "$T/obj/twin_main.o"
compile "$N/renpy7_native_inittab.c" "$T/obj/inittab.o"
# -export-dynamic: the host stdlib's lib-dynload modules (zlib, _socket, ...)
# resolve Python's symbols from the executable.
gcc -o "$T/python2-renpy7" -Wl,-export-dynamic "$T/obj/twin_main.o" "$T/obj/inittab.o" "${objs[@]}" \
    "$HOSTPY/lib/libpython2.7.a" $(pkg-config --libs $PKGS) -lpthread -ldl -lutil -lm

echo "host twin: $(grep -c . "$T/modules.txt") modules linked into $T/python2-renpy7 ($(stat -c %s "$T/python2-renpy7") bytes)"
