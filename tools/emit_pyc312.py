#!/usr/bin/env python3
"""Compile source files to CPython 3.12 bytecode for ``renpy.zip``.

This is not a user-facing tool: ``tools/pack_renpy_zip.py`` starts it with the
pinned host CPython 3.12.8 interpreter, because the Vita runs CPython 3.12.8
and bytecode is not portable across minor versions. The packer itself runs
under whatever ``python3`` the build host has (3.14 here), so it cannot emit
3.12 bytecode in-process.

Protocol (binary, both directions; no JSON, no temp files, no filename
quoting issues)::

    request  := count:u32be { name:u32be-len name source:u64be-len source }*
    response := magic:4 count:u32be { name:u32be-len name pyc:u64be-len pyc }*

``name`` is the archive name (``renpy/ast.py``); the emitted ``.pyc`` belongs
at ``renpy/ast.pyc``. Source is passed as *bytes* so ``compile()`` honours the
file's own encoding cookie.

Why unchecked hash-based pyc (flags ``0b1``)
    CPython 3.12's ``zipimport`` searches ``__init__.pyc`` -> ``__init__.py``
    -> ``.pyc`` -> ``.py``. For a hash-based pyc with the "check source" bit
    clear, ``_unmarshal_code`` never compares it against the source, whether
    or not the ``.py`` is present in the archive. That makes the entry immune
    to the fixed 1980 zip timestamp and to any future change in how the
    archive is assembled. The 8-byte hash field is still written (it is a pure
    function of the source bytes) so the file stays a well-formed pyc that
    other tools can read.

The ``co_filename`` of every code object is ``app0:/renpy.zip/<name>`` - the
path the module will have on the device, not the build-host path. Tracebacks
therefore name the archive entry, and ``linecache`` can still recover source
lines because the ``.py`` stays in the archive.
"""

from __future__ import annotations

import sys

# Refuse any interpreter but CPython 3.12 *before* touching importlib internals:
# 3.14, for example, no longer exposes ``_bootstrap_external._RAW_MAGIC_NUMBER``,
# so an attribute error would mask the real problem with exit code 1.
if sys.version_info[:2] != (3, 12):
    sys.stderr.write(
        "emit_pyc312: needs CPython 3.12 (the Vita runs 3.12.8); "
        f"this is {sys.version.split()[0]}\n"
    )
    raise SystemExit(2)

import _imp
import marshal
import struct
from importlib import _bootstrap_external

# CPython 3.12 bytecode format, read from the running interpreter rather than
# hardcoded; main() refuses to run under any other version.
MAGIC = _bootstrap_external.MAGIC_NUMBER
RAW_MAGIC = _bootstrap_external._RAW_MAGIC_NUMBER

# bit 0: hash-based; bit 1 (checked against source) deliberately clear.
FLAGS = 0b1
PREAMBLE = len(MAGIC) + 4 + 8  # magic, flags, source hash


def _read_exact(stream, count: int) -> bytes:
    data = stream.read(count)
    if len(data) != count:
        raise EOFError(f"short read: wanted {count} bytes, got {len(data)}")
    return data


def _read_u32(stream) -> int:
    return struct.unpack(">I", _read_exact(stream, 4))[0]


def _read_u64(stream) -> int:
    return struct.unpack(">Q", _read_exact(stream, 8))[0]


def _write_u32(stream, value: int) -> None:
    stream.write(struct.pack(">I", value))


def _write_u64(stream, value: int) -> None:
    stream.write(struct.pack(">Q", value))


DEFAULT_PREFIX = "app0:/renpy.zip/"


def compile_entry(name: str, source: bytes, prefix: str = DEFAULT_PREFIX) -> bytes:
    """Return a complete unchecked hash-based pyc for one source file.

    ``prefix`` is the device path of the archive the entry ships in, so
    tracebacks name the real location (``app0:/python312.zip/`` for the
    stdlib, ``app0:/renpy.zip/`` for the engine).
    """

    if not name.endswith(".py"):
        raise ValueError(f"not a .py archive name: {name!r}")

    filename = prefix + name
    code = compile(source, filename, "exec", dont_inherit=True, optimize=0)

    source_hash = _imp.source_hash(RAW_MAGIC, source)
    payload = MAGIC + FLAGS.to_bytes(4, "little") + source_hash + marshal.dumps(code)

    # Verify the two things zipimport will do with it: unmarshal the code and
    # use its co_filename. A silent mismatch here would only show up on the
    # device as a confusing traceback path.
    check = marshal.loads(payload[PREAMBLE:])
    if not isinstance(check, type(code)):
        raise ValueError(f"{name}: unmarshalled object is not a code object")
    if check.co_filename != filename:
        raise ValueError(
            f"{name}: co_filename {check.co_filename!r} != {filename!r}"
        )
    return payload


def main() -> int:
    stdin = sys.stdin.buffer
    prefix = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PREFIX
    if not prefix.startswith("app0:/") or not prefix.endswith(".zip/"):
        raise SystemExit(f"archive prefix must look like app0:/<name>.zip/, got {prefix!r}")
    stdout = sys.stdout.buffer

    count = _read_u32(stdin)
    results: list[tuple[str, bytes]] = []
    for _ in range(count):
        name_len = _read_u32(stdin)
        name = _read_exact(stdin, name_len).decode("utf-8")
        source = _read_exact(stdin, _read_u64(stdin))
        results.append((name, compile_entry(name, source, prefix)))

    stdout.write(MAGIC)
    _write_u32(stdout, len(results))
    for name, payload in results:
        encoded = name.encode("utf-8")
        _write_u32(stdout, len(encoded))
        stdout.write(encoded)
        _write_u64(stdout, len(payload))
        stdout.write(payload)
    stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
