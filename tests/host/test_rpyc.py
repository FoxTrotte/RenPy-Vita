"""Tests for the read-only Ren'Py .rpyc container and pickle inspector."""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path

from fixtures import (
    RPYC2_HEADER,
    RPYC_DATA_OFFSET,
    make_legacy_rpyc,
    make_rpyc,
    make_script_payload,
    make_system_call_payload,
)
from tools.rpyc import (
    KNOWN_RPYC_MAGICS,
    RpycError,
    inspect_file,
    inspect_rpyc,
    parse_container,
    read_slot,
    source_digest,
    verify_source_digest,
)


class ContainerTests(unittest.TestCase):
    def test_parse_rpyc2_slots_and_offsets(self) -> None:
        slot1 = make_script_payload(version=1)
        slot2 = make_script_payload(version=2)
        data = make_rpyc({1: slot1, 2: slot2})

        container = parse_container(data)

        self.assertEqual(container.format, "rpyc2")
        self.assertEqual(container.slot_numbers, (1, 2))
        self.assertEqual(container.digest, b"\x00" * 16)
        self.assertEqual(container.warnings, ())

        first = container.get_slot(1)
        second = container.get_slot(2)
        assert first is not None and second is not None
        self.assertEqual(first.offset, RPYC_DATA_OFFSET)
        self.assertEqual(second.offset, first.offset + first.length)
        self.assertEqual(second.offset + second.length, len(data) - 16)

    def test_read_slot_round_trips_payload(self) -> None:
        slot1 = make_script_payload(version=1)
        slot2 = make_script_payload(version=2)
        data = make_rpyc({1: slot1, 2: slot2})

        read1 = read_slot(data, 1)
        read2 = read_slot(data, 2)
        assert read1 is not None and read2 is not None
        self.assertEqual(read1.payload, slot1)
        self.assertEqual(read2.payload, slot2)
        self.assertEqual(read1.trailing, b"")

    def test_absent_slot_returns_none(self) -> None:
        data = make_rpyc({1: make_script_payload()})
        self.assertIsNone(read_slot(data, 2))

    def test_truncated_header_is_rejected(self) -> None:
        with self.assertRaises(RpycError):
            parse_container(b"RENPY")

    def test_empty_slot_table_is_rejected(self) -> None:
        data = RPYC2_HEADER + b"\x00" * 36 + b"\x00" * 16
        with self.assertRaises(RpycError):
            parse_container(data)

    def test_duplicate_slot_is_rejected(self) -> None:
        table = bytearray(36)
        struct.pack_into("III", table, 0, 1, RPYC_DATA_OFFSET, 1)
        struct.pack_into("III", table, 12, 1, RPYC_DATA_OFFSET + 1, 1)
        data = RPYC2_HEADER + bytes(table) + b"xx" + b"\x00" * 16
        with self.assertRaises(RpycError):
            parse_container(data)

    def test_slot_outside_file_is_rejected(self) -> None:
        table = bytearray(36)
        struct.pack_into("III", table, 0, 1, RPYC_DATA_OFFSET, 9999)
        data = RPYC2_HEADER + bytes(table) + b"xx" + b"\x00" * 16
        with self.assertRaises(RpycError):
            parse_container(data)

    def test_slot_inside_header_is_rejected(self) -> None:
        table = bytearray(36)
        struct.pack_into("III", table, 0, 1, 0, 4)
        data = RPYC2_HEADER + bytes(table) + b"xxxx" + b"\x00" * 16
        with self.assertRaises(RpycError):
            parse_container(data)

    def test_corrupt_zlib_stream_is_rejected(self) -> None:
        table = bytearray(36)
        struct.pack_into("III", table, 0, 1, RPYC_DATA_OFFSET, 4)
        data = RPYC2_HEADER + bytes(table) + b"xxxx" + b"\x00" * 16
        with self.assertRaises(RpycError):
            inspect_rpyc(data)

    def test_decompression_bomb_is_bounded(self) -> None:
        data = make_rpyc({1: b"\x00" * (2 * 1024 * 1024)})
        with self.assertRaises(RpycError):
            inspect_rpyc(data, max_bytes=1024)


class PayloadTests(unittest.TestCase):
    def test_version_and_key_are_read(self) -> None:
        data = make_rpyc({1: make_script_payload(version=5003000, key="unlocked")})
        info = inspect_rpyc(data)

        self.assertTrue(info.pickle.is_script_tuple)
        self.assertEqual(info.pickle.version, 5003000)
        self.assertEqual(info.pickle.key, "unlocked")
        self.assertIn("version", info.pickle.data_keys)
        self.assertIn("key", info.pickle.data_keys)

    def test_slot_2_is_preferred(self) -> None:
        data = make_rpyc(
            {
                1: make_script_payload(version=1),
                2: make_script_payload(version=2),
            }
        )
        info = inspect_rpyc(data)
        self.assertEqual(info.slot, 2)
        self.assertEqual(info.pickle.version, 2)

    def test_slot_1_is_used_when_slot_2_is_absent(self) -> None:
        data = make_rpyc({1: make_script_payload(version=7)})
        info = inspect_rpyc(data)
        self.assertEqual(info.slot, 1)
        self.assertEqual(info.pickle.version, 7)

    def test_legacy_v1_container(self) -> None:
        payload = make_script_payload(version=4242, key="legacy")
        data = make_legacy_rpyc(payload, digest=b"\x11" * 16)

        info = inspect_rpyc(data)

        self.assertEqual(info.container.format, "legacy-v1")
        self.assertEqual(info.container.digest, b"\x11" * 16)
        self.assertEqual(info.slot, 1)
        self.assertEqual(info.pickle.version, 4242)
        self.assertEqual(info.pickle.key, "legacy")

    def test_pickle_is_not_executed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "executed"
            payload = make_system_call_payload(str(target))
            info = inspect_rpyc(make_rpyc({1: payload}))

            self.assertFalse(target.exists(), "pickle payload was executed")
            self.assertIn("os.system", info.pickle.globals)

    def test_renpy_class_references_are_collected(self) -> None:
        import datetime
        import pickle

        data = {
            "version": 1,
            "key": "unlocked",
            "when": datetime.date(2020, 1, 1),
        }
        payload = pickle.dumps((data, []), protocol=5)
        info = inspect_rpyc(make_rpyc({1: payload}))
        self.assertIn("datetime.date", info.pickle.globals)


class DigestTests(unittest.TestCase):
    def test_source_digest_matches_container(self) -> None:
        source = b"label start:\n    return\n"
        magic = KNOWN_RPYC_MAGICS["8.5"]
        data = make_rpyc(
            {1: make_script_payload()},
            digest=source_digest(source, magic),
        )

        container = parse_container(data)

        self.assertIs(verify_source_digest(container, source, magic=magic), True)
        self.assertIs(verify_source_digest(container, b"other", magic=magic), False)

    def test_container_without_digest_returns_none(self) -> None:
        container = parse_container(make_legacy_rpyc(make_script_payload()))
        self.assertIsNone(container.digest)
        self.assertIsNone(verify_source_digest(container, b"source"))


class RealFixtureTests(unittest.TestCase):
    """Optional validation against a real upstream-produced .rpyc file.

    Set ``RENPY_RPYC_FIXTURE`` to the path of a legally obtained .rpyc file
    (for example one shipped in the official Ren'Py SDK).
    """

    def test_real_rpyc(self) -> None:
        path = os.environ.get("RENPY_RPYC_FIXTURE")
        if not path:
            self.skipTest("RENPY_RPYC_FIXTURE is not set")
        info = inspect_file(path)
        self.assertEqual(info.container.format, "rpyc2")
        self.assertTrue(info.pickle.is_script_tuple)
        self.assertIsInstance(info.pickle.version, int)
        self.assertIsNotNone(info.pickle.key)


if __name__ == "__main__":
    unittest.main()
