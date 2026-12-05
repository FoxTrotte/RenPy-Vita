#!/usr/bin/env bash
# Run the exact Cython probe driver on the host.
#
# This builds tests/device/cython_probe/probe.c unchanged, with
# -DRENPY_VITA_PROBE_HOST and host_stubs.c replacing the VitaSDK calls, and
# links it against a host CPython 3.12 static library plus the same
# Cython-generated renpy/pydict.c that the Vita build uses. A failure here is
# therefore a bug in the shared driver or in the module, not a Vita issue.
#
# It does not replace a device run: it proves the driver logic and the module
# API, not the Vita toolchain, memory layout or import environment.
#
# Requires:
#   RENPY_SRC        Ren'Py source tree at the pinned commit
#   HOST_PYTHON      a Python 3.12 interpreter with development headers
#   HOST_PYTHON_BUILD  (optional) the CPython *build* directory the interpreter
#                    was made in. Needed when HOST_PYTHON is a --disable-shared
#                    build: its libpython3.12.a references the helper archives
#                    libmpdec.a, libexpat.a and libHacl_Hash_SHA2.a, which stay
#                    in the build tree under Modules/ and are not installed.
#   CYTHON           the cython executable (default: cython)
#
# Usage:
#   RENPY_SRC=/path/to/renpy \
#   HOST_PYTHON=/path/to/python3.12 \
#   [HOST_PYTHON_BUILD=/path/to/cpython-build] \
#   CYTHON=/path/to/cython \
#   ./host_probe.sh [outdir]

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
HOST_LIBPL="$("$HOST_PYTHON" -c \
  'import sysconfig; print(sysconfig.get_config_var("LIBPL") or "")')"
HOST_LIBS="$("$HOST_PYTHON" -c \
  'import sysconfig; print((sysconfig.get_config_var("LIBS") or "") + " " + (sysconfig.get_config_var("SYSLIBS") or ""))')"

# Prefer the static library so the probe does not depend on a shared
# libpython being on the loader path at run time.
if [ -f "$HOST_LIBPL/libpython3.12.a" ]; then
  PYTHON_LINK="$HOST_LIBPL/libpython3.12.a"
else
  PYTHON_LINK="-L$HOST_LIBPL -lpython3.12"
fi

# Helper archives required by a static libpython3.12.a. They are not
# installed with the interpreter, so point HOST_PYTHON_BUILD at the build
# tree when the static library is used.
HELPER_LINK=""
if [ -n "${HOST_PYTHON_BUILD:-}" ]; then
  for helper in Modules/_decimal/libmpdec/libmpdec.a \
                Modules/expat/libexpat.a \
                Modules/_hacl/libHacl_Hash_SHA2.a; do
    h="$HOST_PYTHON_BUILD/$helper"
    if [ ! -f "$h" ]; then
      echo "error: $h not found; is HOST_PYTHON_BUILD the CPython build tree?" >&2
      exit 1
    fi
    HELPER_LINK="$HELPER_LINK $h"
  done
fi

# A static libpython pulls in modules compiled against system libraries
# (zlibmodule, _bz2, _lzma need them; _cryptmodule needs libcrypt). Add each
# only if it is actually linkable, so the script stays portable.
for extra in -lz -lbz2 -llzma -lcrypt; do
  if printf 'int main(void){return 0;}\n' | "$CC" -xc - "$extra" -o /dev/null >/dev/null 2>&1; then
    HOST_LIBS="$HOST_LIBS $extra"
  fi
done

set -x

# Generate the same C the Vita build uses.
(
  cd "$RENPY_SRC"
  "$CYTHON" -Isrc -Isrc/pygame/include -Igen -I. \
    -X profile=False \
    -X embedsignature=True \
    -X embedsignature.format=python \
    renpy/pydict.pyx -o "$out/pydict.c"
)

"$CC" -std=gnu11 -O2 -Wall -Wextra \
  -I"$HOST_INCLUDE" \
  -c "$out/pydict.c" -o "$out/pydict.o"

"$CC" -std=gnu11 -O2 -Wall -Wextra \
  -DRENPY_VITA_PROBE_HOST \
  -DPROBE_LOG_PATH="\"$out/cython-probe.log\"" \
  -I"$HOST_INCLUDE" \
  -I"$here" \
  -c "$here/probe.c" -o "$out/probe.o"

"$CC" -std=gnu11 -O2 -Wall -Wextra \
  -I"$here" \
  -c "$here/host_stubs.c" -o "$out/host_stubs.o"

"$CC" -o "$out/cython_probe_host" \
  "$out/probe.o" "$out/pydict.o" "$out/host_stubs.o" \
  "$PYTHON_LINK" $HELPER_LINK \
  $HOST_LIBS

set +x

echo
echo "=== host probe output ==="
"$out/cython_probe_host"
status=$?
echo
echo "=== probe log file ($out/cython-probe.log) ==="
cat "$out/cython-probe.log"
exit "$status"
