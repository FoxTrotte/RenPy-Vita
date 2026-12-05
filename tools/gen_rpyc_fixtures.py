#!/usr/bin/env python3
"""Generate the synthetic .rpyc fixtures packaged into the VPK.

Fixtures are synthetic and never contain game data. They are built with the
same helper the host test suite uses for the Python reader
(``tests/host/fixtures.py``), so the on-device phase-10 reader is checked
against the documented format rather than against its own writer.

Outputs (committed, regenerated only when the generator changes):
  assets/generated/fixture_script.rpyc         valid RPYC2, slots 1+2
  assets/generated/fixture_script_corrupt.rpyc same container, slot-2
                                               zlib stream corrupted
  assets/generated/fixture_script_ast.rpyc     valid RPYC2 whose payload
                                               references renpy.ast.Say and
                                               renpy.ast.Menu, for the
                                               restricted-unpickler phase
  assets/generated/fixture_script_hostile.rpyc valid RPYC2 whose payload
                                               would call os.system(); the
                                               restricted unpickler must
                                               refuse it

The corrupt file lets the device phase prove the rejection path works. The
AST file is only ever loaded through a find_class whitelist that admits
renpy.* names, so a hostile payload cannot reach os/subprocess/etc. The
hostile file proves that whitelist actually fires on the device.
"""

from __future__ import annotations

import hashlib
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "host"))

import fixtures  # noqa: E402  (local test helper)


def corrupt_slot_two(data: bytes) -> bytes:
    """Flip one byte inside slot 2's compressed body, keeping the container
    table valid so the failure surfaces at decompression, not at parse."""
    assert data[:10] == b"RENPY RPC2"
    # Slot 2 record starts at offset 10 + 12: fields are (slot, start, length).
    slot2_start = struct.unpack_from("I", data, 10 + 12 + 4)[0]
    body = bytearray(data)
    body[slot2_start] ^= 0xFF
    return bytes(body)


def main() -> None:
    out_dir = ROOT / "assets" / "generated"
    out_dir.mkdir(exist_ok=True)

    payload = fixtures.make_script_payload()
    digest = hashlib.md5(b"renpy-vita-fixture").digest()

    valid = fixtures.make_rpyc({1: payload, 2: payload}, digest=digest)
    corrupt = corrupt_slot_two(valid)

    ast_payload = fixtures.make_script_payload_with_classes(
        ("renpy.ast.Say", "renpy.ast.Menu")
    )
    ast_container = fixtures.make_rpyc({1: ast_payload, 2: ast_payload},
                                       digest=digest)

    # A payload that would run "touch <target>" if it were ever unpickled
    # without a class whitelist. The device phase requires it to be refused.
    hostile_payload = fixtures.make_system_call_payload("renpy-vita-should-not-exist")
    hostile_container = fixtures.make_rpyc({1: hostile_payload, 2: hostile_payload},
                                           digest=digest)

    (out_dir / "fixture_script.rpyc").write_bytes(valid)
    (out_dir / "fixture_script_corrupt.rpyc").write_bytes(corrupt)
    (out_dir / "fixture_script_ast.rpyc").write_bytes(ast_container)
    (out_dir / "fixture_script_hostile.rpyc").write_bytes(hostile_container)

    print(f"wrote {out_dir / 'fixture_script.rpyc'}: {len(valid)} bytes")
    print(f"wrote {out_dir / 'fixture_script_corrupt.rpyc'}: {len(corrupt)} bytes")
    print(f"wrote {out_dir / 'fixture_script_ast.rpyc'}: {len(ast_container)} bytes")
    print(f"wrote {out_dir / 'fixture_script_hostile.rpyc'}: {len(hostile_container)} bytes")


if __name__ == "__main__":
    main()
