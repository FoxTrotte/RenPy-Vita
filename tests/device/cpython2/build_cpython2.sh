#!/usr/bin/env bash
# Build CPython 2.7.18 for the Ren'Py 7 runtime (D-068, docs/RENPY7_PLAN.md
# R7-1): a host interpreter and a static cross-build for the Vita.
#
# The host python2.7 (r7/host-python2) runs upstream's module setup
# (setup.py under Python 2 selects the Python 2 module set), Cython, the
# bytecode compiler for python27.zip / renpy7.zip and the host twin. It is
# configured like upstream renpy-build's tasks/python2.py (default Unicode
# width, ptmx/ptc off).
#
# The cross-build builds only libpython2.7.a: the modules the Vita can have
# are compiled in from Modules/Setup.local (below), so the cross setup.py
# never runs. Vita gaps are fixed by third_party/patches/cpython-2.7.18-vita-*
# (each states its reason), applied to the extracted tree; host builds are
# unaffected because every change is under __vita__ / PY_VITA_NEWLIB.
#
# Usage:  tests/device/cpython2/build_cpython2.sh
# Output: $BASE/r7/host-python2/bin/python2.7, $BASE/r7/cross2/libpython2.7.a
# Log:    $BASE/r7/build-cpython2.log
set -euo pipefail
: "${VITASDK:?VITASDK must be set}"
export PATH="$VITASDK/bin:$PATH"

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
R7="$BASE/r7"
VER=2.7.18
SHA256=da3080e3b488f648a3d7a4560ddee895284c3380b11d6de75edb986526b9a814
SRC="$R7/Python-$VER"
HOST="$R7/host-python2"
HOSTBUILD="$R7/host-build2"
CROSS="$R7/cross2"
JOBS="${JOBS:-8}"

mkdir -p "$R7"
exec > >(tee -a "$R7/build-cpython2.log") 2>&1
step() { printf '\n=== %s (%s) ===\n' "$1" "$(date -Is)"; }

step "source"
if [ ! -f "$R7/Python-$VER.tgz" ]; then
    curl -fL --retry 3 -o "$R7/Python-$VER.tgz" "https://www.python.org/ftp/python/$VER/Python-$VER.tgz"
fi
echo "$SHA256  $R7/Python-$VER.tgz" | sha256sum -c -
if [ ! -d "$SRC" ]; then
    tar -xzf "$R7/Python-$VER.tgz" -C "$R7"
    # Generated files ship in the tarball; keep them newer than their inputs
    # so make never runs the cross-compiled pgen or asdl_c.py.
    touch "$SRC/Include/graminit.h" "$SRC/Python/graminit.c" "$SRC/Include/Python-ast.h" "$SRC/Python/Python-ast.c"
fi
if [ ! -f "$SRC/.vita-patched" ]; then
    for p in $(ls "$REPO"/third_party/patches/cpython-$VER-vita-*.patch 2>/dev/null); do
        echo "--- $(basename "$p")"
        patch -d "$SRC" -p1 --forward < "$p"
    done
    touch "$SRC/.vita-patched"
fi

step "host python $VER"
if [ ! -x "$HOST/bin/python2.7" ]; then
    rm -rf "$HOSTBUILD"
    mkdir -p "$HOSTBUILD"
    cd "$HOSTBUILD"
    printf 'ac_cv_file__dev_ptmx=no\nac_cv_file__dev_ptc=no\n' > config.site
    # Python 2.7 is C99 code: GCC 15 defaults to C23, where bool/true/false
    # are keywords (Include/asdl.h defines them). PY_FAIR_GIL: the Vita's GIL
    # hand-off (cpython-2.7.18-vita-fairgil.patch), so threads behave the
    # same in the host twin.
    CFLAGS="-std=gnu99 -DPY_FAIR_GIL" CONFIG_SITE=config.site "$SRC/configure" --prefix="$HOST" --with-ensurepip=no \
        --with-computed-gotos \
        > configure.log 2>&1 \
        || { tail -30 configure.log; exit 1; }
    make -j"$JOBS" > make.log 2>&1 || { tail -40 make.log; exit 1; }
    make install > install.log 2>&1 || { tail -20 install.log; exit 1; }
fi
"$HOST/bin/python2.7" -c 'import sys, zlib, hashlib, threading; print(sys.version)'
# --with-computed-gotos (both builds, TEST_REPORT 7cq): Python 2.7 leaves
# the computed-goto bytecode dispatch off by default (3.x has it on); about
# 15-20 % on the interpreter loop. The cross build cannot run configure's
# test program, so config.site gives the answer (ac_cv_computed_gotos).
# setuptools for pygame_sdl2's setup.py (R7-2): the 41.2.0 wheel bundled in
# this tarball's ensurepip, so nothing else is downloaded.
"$HOST/bin/python2.7" -c 'import setuptools' 2>/dev/null \
    || "$HOST/bin/python2.7" -m ensurepip > "$R7/ensurepip.log" 2>&1 \
    || { tail -20 "$R7/ensurepip.log"; exit 1; }

step "cross configure"
if [ ! -f "$CROSS/Makefile" ]; then
    rm -rf "$CROSS"
    mkdir -p "$CROSS"
    cd "$CROSS"
    cat > config.site <<'EOF'
ac_cv_file__dev_ptmx=no
ac_cv_file__dev_ptc=no
ac_cv_little_endian_double=yes
ac_cv_func_symlink=no
ac_cv_func_readlink=no
ac_cv_func_umask=no
ac_cv_func_getgroups=no
ac_cv_func_setgroups=no
ac_cv_func_fork=no
ac_cv_func_fork1=no
ac_cv_func_forkpty=no
ac_cv_func_openpty=no
ac_cv_func_wait3=no
ac_cv_func_wait4=no
ac_cv_func_waitpid=yes
ac_cv_computed_gotos=yes
ac_cv_func_execv=no
ac_cv_func_system=no
ac_cv_func_mknod=no
ac_cv_func_mkfifo=no
ac_cv_func_nice=no
ac_cv_func_getpgrp=no
ac_cv_func_setpgrp=no
ac_cv_func_getsid=no
ac_cv_func_setsid=no
ac_cv_func_chroot=no
ac_cv_func_lchown=no
ac_cv_func_chown=no
ac_cv_func_fchown=no
ac_cv_func_link=no
ac_cv_func_dup2=yes
ac_cv_func_sem_open=no
ac_cv_func_sem_timedwait=no
ac_cv_func_sem_unlink=no
ac_cv_func_gethostbyname_r=no
ac_cv_header_langinfo_h=no
ac_cv_func_pthread_sigmask=no
ac_cv_func_sigaction=no
ac_cv_func_siginterrupt=no
ac_cv_func_sigrelse=no
ac_cv_func_alarm=no
ac_cv_func_pause=no
ac_cv_func_killpg=no
ac_cv_func_kill=no
ac_cv_func_getpriority=no
ac_cv_func_setitimer=no
ac_cv_func_getitimer=no
ac_cv_func_ctermid=no
ac_cv_func_ttyname=no
ac_cv_func_tcgetpgrp=no
ac_cv_func_tcsetpgrp=no
ac_cv_func_getlogin=no
ac_cv_func_getloadavg=no
ac_cv_func_confstr=no
ac_cv_func_sysconf=no
ac_cv_func_fpathconf=no
ac_cv_func_pathconf=no
ac_cv_func_statvfs=no
ac_cv_func_fstatvfs=no
ac_cv_func_mremap=no
ac_cv_func_plock=no
ac_cv_func_getpwent=no
ac_cv_func_setegid=no
ac_cv_func_seteuid=no
ac_cv_func_setregid=no
ac_cv_func_setreuid=no
ac_cv_func_setresgid=no
ac_cv_func_setresuid=no
ac_cv_func_getresgid=no
ac_cv_func_getresuid=no
ac_cv_func_setgid=no
ac_cv_func_setuid=no
ac_cv_func_getspnam=no
ac_cv_func_getspent=no
EOF
    export CONFIG_SITE="$CROSS/config.site"
    export CC=arm-vita-eabi-gcc CXX=arm-vita-eabi-g++ AR=arm-vita-eabi-ar RANLIB=arm-vita-eabi-ranlib
    export READELF=arm-vita-eabi-readelf STRIP=arm-vita-eabi-strip
    export CFLAGS="-std=gnu99 -O2 -Wl,-q -I$VITASDK/arm-vita-eabi/include -DSSIZE_MAX=2147483647 -DPY_VITA_NEWLIB"
    export LDFLAGS="-L$VITASDK/arm-vita-eabi/lib"
    export LIBS="-lm"
    export PATH="$HOST/bin:$PATH"   # configure's PYTHON_FOR_BUILD finds python2.7 here
    "$SRC/configure" --host=arm-linux-gnueabihf --build=x86_64-pc-linux-gnu --prefix=/app0 \
        --disable-shared --disable-ipv6 --with-threads --with-ensurepip=no --without-doc-strings \
        --with-computed-gotos \
        > configure.log 2>&1 || { tail -40 configure.log; exit 1; }
    # Built-in modules (makesetup): what Ren'Py 7 and its pure-Python
    # dependencies import, minus what the Vita lacks (OpenSSL, libffi,
    # dlopen, terminals, users, process control). hashlib falls back to
    # Python's own _md5/_sha/_sha256/_sha512 without OpenSSL. No fcntl (no
    # sys/ioctl.h; subprocess.py patched to do without). _socket is needed:
    # python-future's builtins, which Ren'Py 7 imports first, import socket.
    cat > Modules/Setup.local <<'EOF'
*static*
_bisect _bisectmodule.c
_collections _collectionsmodule.c
_csv _csv.c
_functools _functoolsmodule.c
_heapq _heapqmodule.c
_io -I$(srcdir)/Modules/_io _io/_iomodule.c _io/iobase.c _io/fileio.c _io/bytesio.c _io/bufferedio.c _io/textio.c _io/stringio.c
_json _json.c
_random _randommodule.c
_struct _struct.c
_md5 md5module.c md5.c
_sha shamodule.c
_sha256 sha256module.c
_sha512 sha512module.c
array arraymodule.c
binascii binascii.c -DUSE_ZLIB_CRC32 -lz
cPickle cPickle.c
cStringIO cStringIO.c
cmath cmathmodule.c
datetime datetimemodule.c
future_builtins future_builtins.c
itertools itertoolsmodule.c
math mathmodule.c _math.c
operator operator.c
select selectmodule.c
strop stropmodule.c
time timemodule.c
unicodedata unicodedata.c
zlib zlibmodule.c -lz
_socket socketmodule.c
EOF
fi

step "cross make libpython2.7.a"
cd "$CROSS"
export PATH="$HOST/bin:$PATH"
make -j"$JOBS" libpython2.7.a > make.log 2>&1 || { grep -E "error|Error" make.log | head -40; exit 1; }
ls -l "$CROSS/libpython2.7.a"
grep -c "warning" make.log || true

step "done"
echo "HOST_PYTHON2=$HOST/bin/python2.7"
echo "CPYTHON2_BUILD=$CROSS"
