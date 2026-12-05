# CPython 3.12 on Vita — feasibility probe

Status: **cross-build, link and Vita3K execution verified for CPython and for
`renpy.pydict`. Physical hardware unverified.** This document records the
exact commands, the newlib gaps, the patches applied and what remains
unverified. It is not a claim that CPython runs on a Vita.

## Goal

Ren'Py 8.5.3 requires Python `>=3.12.8,<3.13`. Before integrating any Ren'Py
subsystem, prove that CPython 3.12.8 can be cross-compiled for the VitaSDK
toolchain and linked into an ARM Vita binary. If it cannot, use the fallback
ladder in `docs/EXECUTION_STRATEGY.md` rather than silently replacing the
language runtime.

## Pinned inputs

| Item | Value |
|---|---|
| CPython | 3.12.8 (`Python-3.12.8.tgz`, python.org) |
| Host build Python | 3.12.8 built from the same source at `$HOME/APP_DEV/Vita/build-cpython/host-python` |
| Cross compiler | `arm-vita-eabi-gcc` 15.2.0 |
| VitaSDK | 2026.08.1-1, `VITASDK=/usr/local/vitasdk` |
| Ren'Py target | 8.5.3.26051504, `39895c1e017f0b36ffea2447d97eccd69d76ee1c` |

The whole cross-build is scripted:

```bash
VITASDK=/usr/local/vitasdk JOBS=8 ./tests/device/cpython_probe/build_cpython.sh
# -> $HOME/APP_DEV/Vita/build-cpython/cross/libpython3.12.a
```

It is idempotent (each stage is skipped if its output exists) and logs to
`$HOME/APP_DEV/Vita/build-cpython/build.log`. The manual commands below
are what the script runs.

**Build outside `/tmp`.** The first cross-build was done under
`/tmp/opencode/cpython-probe`, which on this machine is a 3.9 GB tmpfs that gets
wiped. That is why the probe VPKs could not be rebuilt after the `-Wl,-q` fix
was found: `libpython3.12.a` was gone and had to be produced again from
scratch. `build_cpython.sh` keeps everything under
`$HOME/APP_DEV/Vita/build-cpython`, outside the repository.

CPython refuses to cross-compile without a matching `--with-build-python`, so
the host 3.12.8 build is a prerequisite:

```bash
cd $HOME/APP_DEV/Vita/build-cpython
mkdir -p host-build && cd host-build
../Python-3.12.8/configure \
  --prefix=$HOME/APP_DEV/Vita/build-cpython/host-python \
  --without-ensurepip --disable-test-modules
make -j8 && make install
```

## Configure command

CPython's `configure` only accepts known cross targets. `--host=arm-vita-eabi`
is rejected (`cross build not supported for arm-vita-eabi`). The probe uses a
Linux-style triplet as a **diagnostic workaround** while keeping the Vita
compiler:

```bash
cd $HOME/APP_DEV/Vita/build-cpython
rm -rf cross && mkdir cross && cd cross

export CC=arm-vita-eabi-gcc
export AR=arm-vita-eabi-ar
export RANLIB=arm-vita-eabi-ranlib
export STRIP=arm-vita-eabi-strip
export PKG_CONFIG=/usr/bin/pkg-config   # absent; configure warns and continues
export CFLAGS="-O2 -I$VITASDK/arm-vita-eabi/include -DSSIZE_MAX=2147483647"
export CPPFLAGS="-I$VITASDK/arm-vita-eabi/include -DSSIZE_MAX=2147483647"
export LDFLAGS="-L$VITASDK/arm-vita-eabi/lib"
export LIBS="-lm"

export ac_cv_file__dev_ptmx=no
export ac_cv_file__dev_ptc=no
export ac_cv_func_symlink=no
export ac_cv_func_umask=no

../Python-3.12.8/configure \
  --host=arm-linux-gnueabihf \
  --build=x86_64-pc-linux-gnu \
  --with-build-python=$HOME/APP_DEV/Vita/build-cpython/host-python/bin/python3.12 \
  --disable-shared \
  --without-ensurepip \
  --disable-test-modules \
  --disable-ipv6

make -j16 EXTRA_CFLAGS="-DPY_VITA_NO_DIRENT_D_INO -DPY_VITA_NEWLIB"
```

`ac_cv_file__dev_ptmx=no` / `ac_cv_file__dev_ptc=no` avoid probing device nodes
that do not exist. `--disable-ipv6` avoids a `getaddrinfo` check that newlib
fails. `ac_cv_func_symlink=no` and `ac_cv_func_umask=no` reflect the Vita
filesystem (no symlinks, no Unix permission mask).

Configure warns that:

- `pkg-config` is missing, so some optional dependencies are not detected;
- platform `arm-unknown-linux-gnueabihf` is not supported by the CPython core
  team (PEP 11);
- `wchar_t` is **signed**, so `wchar_t is usable... no`.

The `wchar_t` result is expected on newlib/ARM. CPython has a
`HAVE_USABLE_WCHAR_T` fallback and uses `Py_UCS4` internally; the build
compiles with the fallback. Wide-character APIs still take a 32-bit `wchar_t`,
which can hold every Unicode scalar value, but this must be tested at runtime
before relying on `PyUnicode_AsWideCharString`.

## newlib gaps and patches

All patches are in `third_party/patches/`. They are minimal and guarded by
Vita-specific macros where possible.

| Problem | Resolution | Patch / flag |
|---|---|---|
| `SSIZE_MAX` is not defined in newlib `limits.h` | define it for 32-bit `ssize_t` | `-DSSIZE_MAX=2147483647` |
| `struct dirent` has no `d_ino` (VitaSDK uses `SceIoStat d_stat`) | use `(ino_t)0` when `PY_VITA_NO_DIRENT_D_INO` | `cpython-3.12.8-vita-posix.patch` |
| `timezone` / `daylight` are `_timezone` / `_daylight` in newlib | reuse CPython's MSVC mapping | `cpython-3.12.8-vita-time.patch` + `-DPY_VITA_NEWLIB` |
| `struct rusage` lacks most `ru_*` fields | disable the `resource` module | `cpython-3.12.8-vita-modules.patch` |
| `-shared` extension links fail with `dangerous relocation` | build stdlib modules statically | `cpython-3.12.8-vita-modules.patch` (`*static*`) |
| `_multiprocessing` needs `SEM_FAILED` and a different `sem_open` signature | disable it (no fork/process model on Vita) | `cpython-3.12.8-vita-modules.patch` |
| `_socket` needs `SOMAXCONN` and `h_errno` | disabled for the probe; since 2026-11-22 built, with both defined for newlib (games import `socket`, TEST_REPORT 7bu) | `cpython-3.12.8-vita-socket.patch` |
| `_posixsubprocess` needs `execv` / `umask` | disable it (no process execution on Vita) | `cpython-3.12.8-vita-modules.patch` |
| `symlink` is declared but not implemented | configure with `ac_cv_func_symlink=no` | configure cache variable |

Apply order:

```bash
cd /tmp/opencode/cpython-probe/Python-3.12.8
patch -p1 < /path/to/repo/third_party/patches/cpython-3.12.8-vita-posix.patch
patch -p1 < /path/to/repo/third_party/patches/cpython-3.12.8-vita-time.patch
patch -p1 < /path/to/repo/third_party/patches/cpython-3.12.8-vita-modules.patch
```

## The PIC fix (libmpdec / libexpat)

CPython builds `libmpdec.a` and `libexpat.a` with `$(CCSHARED)` = `-fPIC`.
PIC code on ARM addresses external symbols through the GOT, which produces
`R_ARM_BASE_PREL` (25) and `R_ARM_GOT_BREL` (26) relocations. `vita-elf-create`
cannot translate them once `-Wl,-q` keeps them in the final ELF — it fails with
`Invalid relocation type 25!` — so the probe cannot be packaged.

`build_cpython.sh` strips `$(CCSHARED)` from the two archive targets right
after `configure` and verifies the rebuilt archives with
`tests/device/cpython_probe/check_no_got_relocs.sh`. See D-024. Do not
"fix" this by rewriting relocation types in the ELF; build the offending
archive non-PIC instead.

## Modules

Present (compiled statically in the probe): `array`, `_asyncio`, `_bisect`,
`_contextvars`, `_csv`, `_heapq`, `_json`, `_lsprof`, `_opcode`, `_pickle`,
`_queue`, `_random`, `_struct`, `_zoneinfo`, `audioop`, `math`, `cmath`,
`_statistics`, `_datetime`, `_decimal`, `binascii`, `_bz2`, `_lzma`, `zlib`,
`_md5`, `_sha1`, `_sha2`, `_sha3`, `_blake2`, `pyexpat`, `_elementtree`,
`_codecs_*`, `unicodedata`, `select`, `posix`, `signal`, `_codecs`,
`_collections`, `errno`, `_io`, `itertools`, `_sre`, `_thread`, `time`,
`_typing`, `_weakref`, `_abc`, `_functools`, `_locale`, `_operator`, `_stat`,
`symtable`, plus the frozen bootstrap.

Missing or disabled by configure: `_ctypes`, `_curses`, `_curses_panel`,
`_dbm`, `_gdbm`, `_sqlite3`, `_ssl`, `_hashlib`, `_uuid`, `_crypt`, `_posixshmem`,
`fcntl`, `mmap`, `pwd`, `spwd`, `syslog`, `termios`, `readline`, `nis`,
`ossaudiodev`, `_tkinter`, `xxlimited`, `xxlimited_35`.

Disabled deliberately for the probe: `resource`, `_socket`, `_multiprocessing`,
`_posixsubprocess`. (`_socket` is built again since 2026-11-22: games import
`socket`; `cpython-3.12.8-vita-socket.patch`, TEST_REPORT 7bu.)

Implications for Ren'Py:

- `_ssl`/`_hashlib` missing blocks HTTPS, the updater and any network feature.
  Ren'Py's core save/load hashing uses `hashlib` (pure-Python fallback may
  apply) and `zlib` (present).
- `_ctypes` missing blocks any C-level FFI. Ren'Py itself does not require it
  for core visual novels, but third-party extensions might.
- `mmap` missing may affect large-file or image-cache strategies; the runtime
  must use bounded reads instead.
- `fcntl`/`termios` are not needed for a game runtime.
- `_sqlite3` missing affects only features that use it (not core VN flow).

## Result

**CPython 3.12.8 cross-builds and links for the VitaSDK toolchain.**

The clean build (`CONFIGURE_EXIT=0`, `MAKE_EXIT=0`) produces a statically
linked ARM executable and a static library:

| Artifact | Size |
|---|---:|
| `python` (unstripped, with debug info) | 34,769,576 B |
| `python` (stripped) | 6,536,908 B |
| `libpython3.12.a` | 48,861,834 B |
| text / data / bss | 5,585,818 / 943,998 / 297,744 B |

`file python`:

```text
ELF 32-bit LSB executable, ARM, EABI5 version 1 (SYSV), statically linked,
with debug_info, not stripped
```

Configure reports: `Checked 110 modules (73 built-in, 0 shared, 1 n/a on
linux-arm, 10 disabled, 22 missing, 4 failed on import)`.

The embedding probe in `tests/device/cpython_probe/` links
`libpython3.12.a` into a Vita program and produces a bootable artifact:

```text
arm-vita-eabi-gcc ... -Wl,-q -Wl,-z,nocopyreloc -o cpython_probe.elf
vita-elf-create -s cpython_probe.elf cpython_probe.velf   -> ok
vita-make-fself -c -s cpython_probe.velf cpython_probe.self -> ok
```

`-Wl,-q` (`--emit-relocs`) is mandatory and is what the official VitaSDK
toolchain file passes for every CMake build. The probe was originally linked
without it, which produced 139 relocation entries instead of thousands and made
the module die on hardware before `main()`; see `docs/TEST_REPORT.md` §7c.
`tests/device/cpython_probe/build.sh` now passes the flag and fails the build
if `.sce.rel` is under 12,000 bytes.

| Probe artifact | Size |
|---|---:|
| ELF text / data / bss | 5,582,640 / 944,006 / 297,744 B |
| In-memory image | 6,824,390 B (6.5 MiB) |
| Stripped VELF | 6,536,724 B |
| Compressed SELF | 2,871,328 B |

The probe exercises `Py_InitializeFromConfig`, `PyRun_SimpleString`,
`PyRun_String`, extension import (`zlib`, `_struct`), `PyMem_RawMalloc`/`Free`
and VitaSDK calls. It compiles warning-free.

**Not verified:** physical-hardware execution. Both probes pass in Vita3K (see
below) but on a real Vita they die before `main()` with a prefetch abort; the
cause is the missing `-Wl,-q` described above (`docs/TEST_REPORT.md` §7c). The
next hardware test uses the probes repacked with ASLR disabled (§7e) so the
diagnosis can be confirmed without rebuilding CPython.

## Cython extension follow-up (2026-11-09)

The plain probe links `libpython3.12.a`. The follow-up in
`tests/device/cython_probe/` proves the next link in the chain: a real Ren'Py
Cython module can be generated, cross-compiled against the Vita Python ABI and
linked into the same kind of image.

Module: `renpy/pydict.pyx` (183 lines, uses only `cpython.dict`,
`cpython.object`, `cpython.ref` and libc).

```bash
cd /tmp/opencode/renpy-src/renpy-<commit>
cython -Isrc -Isrc/pygame/include -Igen -I. \
  -X profile=False -X embedsignature=True \
  -X embedsignature.format=python \
  renpy/pydict.pyx -o /tmp/opencode/cython-spike/pydict.c

arm-vita-eabi-gcc -std=gnu11 -O2 -Wall -Wextra -DSSIZE_MAX=2147483647 \
  -I/tmp/opencode/cpython-probe/build-vita \
  -I/tmp/opencode/cpython-probe/Python-3.12.8/Include \
  -I"$VITASDK/arm-vita-eabi/include" \
  -c /tmp/opencode/cython-spike/pydict.c \
  -o /tmp/opencode/cython-spike/pydict-vita.o
```

`pydict.c` (Cython 3.3.1) is 423 KiB; the ARM object is 53 KiB. The generated
C compiles warning-free with `-Wall -Wextra` once `SSIZE_MAX` is defined.

The probe registers `renpy` and `renpy.pydict` with `PyImport_AppendInittab`
before `Py_InitializeFromConfig`, then imports `renpy.pydict` and runs
`DictItems`/`find_changes`. Built-ins are used because the Vita build disables
shared objects; this is also how the runtime will register its statically
linked engine modules.

| Artifact | Size |
|---|---:|
| ELF text / data / bss | 5,610,240 / 945,166 / 298,128 B |
| In-memory image | 6,853,534 B (6.54 MiB) |
| Compressed SELF | 2,886,291 B |

Compared with the plain probe, the module adds about 28 KiB. The pinned tree
has 55 `.pyx` files (52 engine modules under `renpy/`), so extension size is a
real budget item, not a rounding error.

The same generated C was built against host Python 3.12.8 and imported; the
module's real API returned the expected store delta:

```text
HOST_IMPORT_OK {'beta': 2, 'gamma': 3, 'delta': 'DELETED'}
```

That is host execution of the generated C, not Vita execution. The Vita SELF
passes in Vita3K (below) and has not been run on hardware.

## Vita3K execution (2026-11-09)

Vita3K v0.2.1 4278-295d4abf, Windows 11, stock settings, no overclock. Both
probes were installed from their VPKs, so the stdlib came from
`app0:/python312.zip` (resolved to `ux0:/app/RPVT0000X/python312.zip`).

CPython probe — **PASS**:

```text
[ OK ] found stdlib app0:/python312.zip
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov  9 2026, 01:59:32) [GCC 15.2.0]
[ OK ] executed Python, text=renpy-332833500 (15 bytes utf-8)
[ OK ] imported extension module zlib
[ OK ] imported extension module _struct
[ OK ] PyMem_RawMalloc/Free 8388608 bytes
=== RESULT: PASS ===
```

Cython probe — the module imported, then the probe's own checks failed:

```text
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] Py_InitializeFromConfig, Python 3.12.8 ...
[ OK ] imported renpy.pydict
[FAIL] running pydict checks failed
=== RESULT: FAIL ===
```

Cause: `PyRun_String(..., Py_eval_input, ...)` was given a block of statements,
which raises `SyntaxError`; `Py_eval_input` accepts one expression. This was a
probe defect, not a Ren'Py or Vita failure. It is fixed by using
`Py_file_input`, reading the stored `check_ok` back, and logging the exception
type/message plus a best-effort traceback to the probe log. The exact driver
now passes on the host (`tests/device/cython_probe/host_probe.sh`).

Non-fatal `getpath` warnings about `<prefix>`/`<exec_prefix>` appeared on the
emulated TTY and did not prevent initialisation.

Fixed build (2026-11-15) — **PASS**:

```text
[ OK ] registered built-in modules renpy, renpy.pydict
[ OK ] Py_InitializeFromConfig, Python 3.12.8 (main, Nov 10 2026, 09:00:24) [GCC 15.2.0]
[ OK ] imported renpy.pydict
[INFO] (old_snapshot, changes) = ({'alpha': 1, 'beta': 2, 'gamma': 3}, {'beta': 2, 'gamma': 3, 'delta': 'DELETED'})
[ OK ] renpy.pydict DictItems/find_changes
=== RESULT: PASS ===
```

Both probes are also affected by a packaging rule the emulator ignores:
LiveArea images must be 8-bit indexed PNGs or the console installer aborts
with `0x8010113D`. See `docs/TEST_REPORT.md` §6e.

These are emulator results. Neither probe has been run on a physical Vita; on
hardware both currently die before `main()` (`docs/TEST_REPORT.md` §7).

## Upstream package on the device (2026-11-18)

`import renpy.ast` was traced on the host to a minimal dependency set: the
pure-Python tree plus two Cython modules (`renpy.cslots`,
`renpy.astsupport`) and a generated `renpy/vc_version.py`. That is now built
and packaged as phase 11 of the self-test application.

```bash
B=$HOME/APP_DEV/Vita/build-cpython

# 1. Cross-build the two Cython modules (objects land in $B/renpy-modules).
CPYTHON_BUILD=$B \
RENPY_SRC=$B/renpy-src \
CYTHON=$B/cyvenv/bin/cython \
  ./tests/device/renpy_modules/build_renpy_modules.sh

# 2. Pack the pure-Python tree with 3.12 bytecode (deterministic; includes
#    vc_version.py). Needs the pinned host python3.12; --no-bytecode gives the
#    source-only archive used for A/B timing.
python3 tools/pack_renpy_zip.py
# -> $B/renpy.zip, 330 entries (165 .py + 165 .pyc), 2.4 MiB, byte-identical
#    across runs

# 3. Normal Vita build; CMake requires the three artifacts above.
cmake --build build-vita --parallel
```

At runtime the app registers `renpy.pydict`, `renpy.cslots` and
`renpy.astsupport` in the import table and adds `app0:/renpy.zip` to
`module_search_paths`, so `import renpy` executes the real upstream
`__init__.py` from the zip and the compiled submodules resolve as built-ins.
`renpy.object` is imported before `renpy.ast` (see
`docs/UPSTREAM_AUDIT.md` section 4).

The whitelisted unpickler lives in `runtime/python/renpy_check.py`, shipped
as `app0:/renpy_check.py` and executed as data by `pyhost.c`; it is not on
`sys.path`. Host tests (`tests/host/test_renpy_check.py`,
`tests/host/test_renpy_zip.py`) cover the allowlist and the packer. Device
result: **PASS on device** (2026-11-18, `docs/TEST_REPORT.md` §7z) - the
real `renpy/__init__.py` runs on the Vita, `renpy.object`/`renpy.ast`
import, and a payload unpickles into `renpy.ast.Say`/`Menu` while an
`os.system` payload is refused.

Two costs measured on that run, both relevant to the next milestone:

- `import renpy.pydict` took **8.78 s**, almost all of it compiling
  `renpy/__init__.py`, `renpy/compat/*` and `platform.py` from source.
  A zip cannot hold a bytecode cache, so every launch paid it, and the
  full engine is many more modules.
- The first phase-11 run failed because `site.main()` rewrote the
  `app0:/` search paths; see `docs/DECISIONS.md` D-029.

### Precompiled bytecode in `renpy.zip`

`tools/pack_renpy_zip.py` now writes an unchecked hash-based `.pyc` next to
every `.py` (165 of each). CPython 3.12's `zipimport` searches
`__init__.pyc` -> `__init__.py` -> `.pyc` -> `.py`, and for a hash-based pyc
with the "check source" bit clear `_unmarshal_code` never validates it
against the source, so the fixed 1980 zip timestamp is irrelevant and the
`.py` can stay as a readable fallback.

The bytecode must come from the Vita's exact minor version, so it is emitted
by the pinned host CPython 3.12.8 (`build-cpython/host-python`) through
`tools/emit_pyc312.py`; the packer hard-codes the 3.12 magic (`cb0d0d0a`) and
fails if pointed at another interpreter. `co_filename` is
`app0:/renpy.zip/<name>.py`, so tracebacks name the archive entry rather than
a build-host path, and `linecache` can still recover source lines because the
`.py` remains in the archive.

Verification, all on the host: every compiled entry is loaded back out of the
finished zip with `zipimporter.get_code()` under 3.12 (which runs the real
search and unmarshal path without executing the module); the archive is
byte-identical across runs; and a stripped zip containing only the `.pyc`
entries still loads, which is the property the design relies on. Device
result: pending (`docs/TEST_REPORT.md` §7aa).

## What this does not prove

- The `arm-linux-gnueabihf` triplet is not a Vita platform. newlib/POSIX
  behaviour may still differ at runtime.
- A successful compile/link is not a successful run. Both the CPython probe
  and the in-app interpreter have since PASSED on physical hardware
  (`docs/TEST_REPORT.md` §7l, §7t); this document's emulator section is kept
  as history.
- Memory footprint, startup time, Unicode behaviour and thread safety are
  unmeasured. The 6.5 MiB figure is the static image only; interpreter heap,
  stdlib residency and the game are additional.
- Cython modules required by Ren'Py (`renpy.lexer`, `renpy.parser`, etc.) have
  not all been cross-built. One representative module (`renpy.pydict`) has
  been generated, cross-compiled, linked and host-executed; the remaining 51
  engine modules (plus 3 auxiliary `.pyx` files) and their C sources, include
  paths and platform dependencies are still unverified.
- `wchar_t` is signed on newlib (`wchar_t is usable... no`). CPython uses its
  `Py_UCS4` fallback, but `PyUnicode_AsWideCharString` behaviour must be
  tested before the runtime depends on it.
