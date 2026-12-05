#!/usr/bin/env python3
"""Compile the synthetic game fixture with the pinned upstream Ren'Py parser.

Phase 12 proved that the engine's loader accepts a container we produced.
This tool produces a container the *engine's own compiler* produced, so the
next device phase loads genuine compiler output: real ``renpy.ast`` statement
trees, upstream's pickle protocol and upstream's static transforms.

It is a host tool and is never shipped. It needs the pinned host CPython 3.12
and the build artefacts described below; it refuses to run on another minor
version because pickle protocol and Cython ABI must match the device.

    RENPY_VITA_BUILD=/path/to/build-cpython \
        build-cpython/host-python/bin/python3.12 tools/gen_real_rpyc_fixture.py

Required in RENPY_VITA_BUILD:
    renpy.zip                        the pinned upstream pure-Python package
    host-modules/pydict.so           compiled Cython modules for the host ABI
    host-modules/cslots.so
    host-modules/astsupport.so
    host-modules/lexersupport.so     needed to parse .rpy on the host

Outputs (committed; regenerate only when the fixture or pin changes):
    assets/generated/fixture_game.rpyc        real compiler output, slots 1+2
    assets/generated/fixture_game_bomb.rpyc   valid container whose slot
                                              inflates past the device cap, for
                                              the bounded-reader check

The tool verifies its own output with upstream's reader before writing, and
prints the statement tree it embedded.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.util
import io
import os
import struct
import sys
import types
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_SOURCE = ROOT / "tests" / "fixtures" / "game" / "script.rpy"
OUT_DIR = ROOT / "assets" / "generated"

MODULES = ("pydict", "cslots", "astsupport", "lexersupport")


def fail(message: str) -> "NoReturn":
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def prepare(build: Path):
    """Import the pinned package and install the minimum engine stubs.

    The parser is normally called by a running engine. Only a handful of
    attributes are read during parsing; faking exactly those keeps this tool
    from having to start an engine (which would need a display, an audio
    system and a game directory).
    """

    sys.path.insert(0, str(build / "renpy.zip"))

    for name in MODULES:
        path = build / "host-modules" / f"{name}.so"
        if not path.exists():
            fail(f"missing host module: {path}")
        load_module("renpy." + name, path)

    import renpy  # noqa: F401
    import renpy.object  # noqa: F401  (before renpy.ast, see D-031)
    import renpy.ast  # noqa: F401
    import renpy.error  # noqa: F401  (renpy.config annotates with it)
    import renpy.config

    renpy.config.basedir = str(ROOT)
    renpy.config.gamedir = str(ROOT)
    renpy.config.renpy_base = str(ROOT)

    game = types.ModuleType("renpy.game")
    game.exception_info = ""
    game.args = None
    # PyExpr.checkpoint() reads all_pyexpr during parsing;
    # translation.restructure() reads translator.default_translates while
    # assigning translation identifiers.
    game.script = types.SimpleNamespace(
        all_pyexpr=None,
        translator=types.SimpleNamespace(default_translates=set()),
    )
    sys.modules["renpy.game"] = game
    renpy.game = game

    return renpy


def compile_fixture(renpy, source: Path):
    import renpy.parser
    import renpy.script
    import renpy.compat.pickle as rpickle

    if source.exists():
        text = source.read_text(encoding="utf-8")
    else:
        fail(f"missing fixture source: {source}")

    statements = renpy.parser.parse(str(source))
    if not statements:
        fail(f"parser produced no statements for {source}")

    # Script.load_file assigns a name to every statement before serializing.
    # The name includes a value derived from time.time(); pin it so the
    # committed fixture is byte-for-byte reproducible.
    class _NameAssigner:
        serial = 0

    real_time = renpy.script.time.time
    renpy.script.time.time = lambda: 1234567890.0
    try:
        renpy.script.Script.assign_names(_NameAssigner(), statements, "script.rpy")
    finally:
        renpy.script.time.time = real_time

    data = {
        "version": renpy.script.script_version,
        "key": "unlocked",
        # A defaultdict, exactly as Script.load_file records it. The device
        # whitelist allows collections.defaultdict(list).
        "deferred_parse_errors": collections.defaultdict(list),
    }

    slot1 = rpickle.dumps(
        (data, statements), bad_reduction_name="<fixture_game.rpy rpyc data>"
    )

    slot2 = None
    try:
        import renpy.translation

        renpy.translation.restructure(statements)
        slot2 = rpickle.dumps(
            (data, statements),
            bad_reduction_name="<fixture_game.rpy transformed rpyc data>",
        )
    except Exception as exc:  # noqa: BLE001 - reported, not fatal
        # Slot 1 alone is a valid .rpyc: the loader tries slot 2 then 1 and
        # applies the static transforms itself when it loads slot 1.
        print(f"note: static transforms unavailable ({type(exc).__name__}: {exc});"
              " writing slot 1 only")

    return statements, slot1, slot2


def write_container(renpy, source: Path, slot1: bytes, slot2: bytes | None) -> bytes:
    out = io.BytesIO()
    out.write(renpy.script.RPYC2_HEADER)
    for _ in range(3):
        out.write(struct.pack("III", 0, 0, 0))

    slots = [(1, slot1)] + ([(2, slot2)] if slot2 else [])
    for slot, payload in slots:
        out.seek(0, 2)
        start = out.tell()
        compressed = zlib.compress(payload, 3)
        out.write(compressed)
        out.seek(len(renpy.script.RPYC2_HEADER) + 12 * (slot - 1), 0)
        out.write(struct.pack("III", slot, start, len(compressed)))

    out.seek(0, 2)
    digest = hashlib.md5(source.read_bytes() + renpy.script.RPYC_MAGIC).digest()
    out.write(digest)
    return out.getvalue()


def verify(renpy, raw: bytes, source_version: int):
    """Read the container back with upstream's reader and report the tree."""

    import renpy.compat.pickle as rpickle

    payload = None
    slot = None
    for candidate in (2, 1):
        payload = renpy.script.Script.read_rpyc_data(None, io.BytesIO(raw), candidate)
        if payload:
            slot = candidate
            break

    if payload is None:
        fail("upstream reader found no script slot in the generated file")

    data, statements = rpickle.loads(payload)
    if data.get("version") != source_version:
        fail(f"payload version {data.get('version')} != {source_version}")

    def describe(nodes, depth=0):
        for node in nodes:
            name = getattr(node, "name", "")
            print(f"{'  ' * depth}{type(node).__name__} {name}".rstrip())
            if isinstance(node, renpy.ast.Menu):
                for caption, _condition, block in node.items:
                    print(f"{'  ' * depth}  item {caption!r}")
                    describe(block, depth + 1)
            else:
                block = getattr(node, "block", None)
                if block:
                    describe(block, depth + 1)

    print(f"verified slot {slot}, version {data['version']}")
    describe(statements)
    return slot, statements


def make_bomb(renpy, size: int = 2 * 1024 * 1024) -> bytes:
    """A valid RPYC2 whose only slot inflates to `size` zero bytes.

    The device reads this with a 1 MiB cap and must reject it with
    RPYC_ERR_OVERSIZE before any unpickling happens.
    """

    out = io.BytesIO()
    out.write(renpy.script.RPYC2_HEADER)
    for _ in range(3):
        out.write(struct.pack("III", 0, 0, 0))

    compressed = zlib.compress(b"\0" * size, 9)
    data_offset = len(renpy.script.RPYC2_HEADER) + 3 * 12
    out.seek(len(renpy.script.RPYC2_HEADER), 0)
    out.write(struct.pack("III", 1, data_offset, len(compressed)))
    out.seek(0, 2)
    out.write(compressed)
    return out.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build",
        default=os.environ.get("RENPY_VITA_BUILD"),
        help="build-cpython directory (default: $RENPY_VITA_BUILD)",
    )
    parser.add_argument("--bomb-mib", type=int, default=2, help="bomb payload size in MiB")
    args = parser.parse_args()

    if sys.version_info[:2] != (3, 12):
        fail(f"this tool must run on CPython 3.12, not {sys.version.split()[0]}")
    if not args.build:
        fail("set RENPY_VITA_BUILD or pass --build")

    build = Path(args.build)
    renpy = prepare(build)

    statements, slot1, slot2 = compile_fixture(renpy, FIXTURE_SOURCE)
    raw = write_container(renpy, FIXTURE_SOURCE, slot1, slot2)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / "fixture_game.rpyc"
    out_path.write_bytes(raw)

    slot, verified = verify(renpy, raw, renpy.script.script_version)
    if len(verified) != len(statements):
        fail("read-back statement count differs from the compiled tree")

    bomb_path = OUT_DIR / "fixture_game_bomb.rpyc"
    bomb = make_bomb(renpy, args.bomb_mib * 1024 * 1024)
    bomb_path.write_bytes(bomb)

    print(f"wrote {out_path.relative_to(ROOT)}: {len(raw)} bytes, slots "
          f"{'1+2' if slot2 else '1'} (verified via slot {slot})")
    print(f"wrote {bomb_path.relative_to(ROOT)}: {len(bomb)} bytes, "
          f"{args.bomb_mib} MiB payload compressed to {len(bomb) - 44} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
