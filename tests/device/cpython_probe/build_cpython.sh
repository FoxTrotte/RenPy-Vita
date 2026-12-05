#!/usr/bin/env bash
# Rebuild CPython 3.12.8 for the Vita, persistently.
#
# The previous cross-build lived under /tmp, which on this machine is a 3.9 GB
# tmpfs that gets wiped. That is why the probe VPKs on the desktop could not be
# rebuilt after the link-flag fix: libpython3.12.a was gone.
#
# This script keeps everything under ../build-cpython (beside the repository),
# outside the git repository, and is safe to re-run: each stage is skipped if
# its output already exists.
#
# Usage:  tests/device/cpython_probe/build_cpython.sh
# Log:    $BASE/build.log

set -euo pipefail

: "${VITASDK:?VITASDK must be set}"

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
VER=3.12.8
PYMIN=3.12          # the installed binary is python3.12, not python3.12.8
SRC="$BASE/Python-$VER"
HOST_PY="$BASE/host-python"
CROSS="$BASE/cross"

JOBS="${JOBS:-8}"

mkdir -p "$BASE"
exec > >(tee -a "$BASE/build.log") 2>&1

step() { printf '\n=== %s (%s) ===\n' "$1" "$(date -Is)"; }

step "environment"
echo "repo=$REPO"
echo "base=$BASE"
echo "VITASDK=$VITASDK"
arm-vita-eabi-gcc --version | head -1
gcc --version | head -1
nproc

step "download"
if [ ! -f "$BASE/Python-$VER.tgz" ]; then
    curl -fL --retry 3 -o "$BASE/Python-$VER.tgz" \
        "https://www.python.org/ftp/python/$VER/Python-$VER.tgz"
fi
ls -l "$BASE/Python-$VER.tgz"
sha256sum "$BASE/Python-$VER.tgz"

step "extract"
if [ ! -d "$SRC" ]; then
    tar -xzf "$BASE/Python-$VER.tgz" -C "$BASE"
fi
ls -d "$SRC"

step "patches"
if [ ! -f "$SRC/.vita-patched" ]; then
    for p in cpython-3.12.8-vita-posix.patch \
             cpython-3.12.8-vita-time.patch \
             cpython-3.12.8-vita-modules.patch \
             cpython-3.12.8-vita-subprocess.patch \
             cpython-3.12.8-vita-threadstack.patch \
             cpython-3.12.8-vita-condclock.patch \
             cpython-3.12.8-vita-socket.patch; do
        echo "--- $p"
        patch -d "$SRC" -p1 --forward < "$REPO/third_party/patches/$p"
    done
    touch "$SRC/.vita-patched"
else
    echo "already patched"
fi

step "host python $VER (needed for --with-build-python)"
if [ ! -x "$HOST_PY/bin/python$PYMIN" ]; then
    mkdir -p "$BASE/host-build"
    cd "$BASE/host-build"
    "$SRC/configure" \
        --prefix="$HOST_PY" \
        --without-ensurepip \
        --disable-test-modules
    make -j"$JOBS"
    make install
fi
"$HOST_PY/bin/python$PYMIN" -V

step "cross configure"
if [ ! -f "$CROSS/Makefile" ]; then
    mkdir -p "$CROSS"
    cd "$CROSS"

    export CC=arm-vita-eabi-gcc
    export CXX=arm-vita-eabi-g++
    export AR=arm-vita-eabi-ar
    export RANLIB=arm-vita-eabi-ranlib
    export STRIP=arm-vita-eabi-strip
    export CFLAGS="-O2 -I$VITASDK/arm-vita-eabi/include -DSSIZE_MAX=2147483647"
    export LDFLAGS="-L$VITASDK/arm-vita-eabi/lib"
    export LIBS="-lm"

    export ac_cv_file__dev_ptmx=no
    export ac_cv_file__dev_ptc=no
    export ac_cv_func_symlink=no
    export ac_cv_func_umask=no

    "$SRC/configure" \
        --host=arm-linux-gnueabihf \
        --build=x86_64-pc-linux-gnu \
        --with-build-python="$HOST_PY/bin/python$PYMIN" \
        --disable-shared \
        --without-ensurepip \
        --disable-test-modules \
        --disable-ipv6

    # CPython builds libmpdec and libexpat with -fPIC ($(CCSHARED)). PIC code
    # on ARM addresses external symbols through the GOT, which produces
    # R_ARM_BASE_PREL (25) and R_ARM_GOT_BREL (26) relocations. The static
    # linker resolves them, but -Wl,-q keeps them in the final ELF and
    # vita-elf-create cannot translate them: "Invalid relocation type 25!".
    # Nothing shares these archives at runtime, so the GOT indirection is pure
    # cost. Strip $(CCSHARED) from the two archive targets and verify below.
    sed -i \
        's/^LIBMPDEC_CFLAGS=\(.*\)\$(CCSHARED)/LIBMPDEC_CFLAGS=\1/; s/^LIBEXPAT_CFLAGS=\(.*\)\$(CCSHARED)/LIBEXPAT_CFLAGS=\1/' \
        Makefile
    grep -q '\$(CCSHARED)$' <(grep -E '^LIB(MPDEC|EXPAT)_CFLAGS=' Makefile) && {
        echo "error: $(CCSHARED) still present in libmpdec/libexpat flags" >&2
        exit 1
    }
fi

step "cross make"
cd "$CROSS"
make -j"$JOBS" EXTRA_CFLAGS="-DPY_VITA_NO_DIRENT_D_INO -DPY_VITA_NEWLIB"

step "artifacts"
ls -l "$CROSS/libpython$PYMIN.a"
"$REPO/tests/device/cpython_probe/check_no_got_relocs.sh" \
    "$CROSS/Modules/_decimal/libmpdec/libmpdec.a" \
    "$CROSS/Modules/expat/libexpat.a"
for helper in Modules/_decimal/libmpdec/libmpdec.a \
              Modules/_hacl/libHacl_Hash_SHA2.a \
              Modules/expat/libexpat.a; do
    ls -l "$CROSS/$helper" || echo "MISSING: $helper"
done

step "done"
echo "CPYTHON_BUILD=$CROSS"
echo "rebuild the probes with:"
echo "  CPYTHON_BUILD=$CROSS $REPO/tests/device/cpython_probe/build.sh"
