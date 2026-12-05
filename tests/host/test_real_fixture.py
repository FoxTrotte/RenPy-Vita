"""Checks for the committed fixture compiled by the real upstream parser.

``assets/generated/fixture_game.rpyc`` is produced by
``tools/gen_real_rpyc_fixture.py`` from ``tests/fixtures/game/script.rpy``.
These tests run without the build artefacts or a C compiler: they check the
container against the reference Python reader, so a regenerated fixture that
loses a slot, drifts from its source or stops matching the documented format
fails before it is packaged.

The device-side structural check of the unpickled tree lives in
``test_renpy_script.py`` and needs the pinned ``renpy.zip``.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from tools.rpyc.container import (
    RpycError,
    decompress_slot,
    parse_container,
    read_slot,
    verify_source_digest,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
GAME = ROOT / "assets" / "generated" / "fixture_game.rpyc"
BOMB = ROOT / "assets" / "generated" / "fixture_game_bomb.rpyc"
SOURCE = ROOT / "tests" / "fixtures" / "game" / "script.rpy"


class TestRealCompilerFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = GAME.read_bytes()
        cls.container = parse_container(cls.data)

    def test_container_is_rpyc2_with_both_slots(self):
        self.assertEqual(self.container.format, "rpyc2")
        self.assertEqual(self.container.slot_numbers, (1, 2))
        self.assertEqual(self.container.warnings, ())

    def test_digest_matches_the_fixture_source(self):
        # Ren'Py stores md5(source .rpy + RPYC_MAGIC); a stale generated file
        # would not match the source that is checked in beside it.
        self.assertIsNotNone(self.container.digest)
        self.assertTrue(verify_source_digest(self.container, SOURCE.read_bytes()))

    def test_slot1_is_the_raw_tree(self):
        payload = read_slot(self.data, 1).payload

        self.assertIn(b"Hello from the fixture.", payload)
        self.assertNotIn(b"TranslateSay", payload)

    def test_slot2_is_the_transformed_tree(self):
        payload = read_slot(self.data, 2).payload

        self.assertIn(b"Hello from the fixture.", payload)
        # Upstream's static transforms wrap dialogue in TranslateSay, which is
        # why the device expects different node types per slot.
        self.assertIn(b"TranslateSay", payload)

    def test_slots_are_pickles_not_executables(self):
        for slot in (1, 2):
            with self.subTest(slot=slot):
                payload = read_slot(self.data, slot).payload
                self.assertEqual(payload[:2], b"\x80\x05")


class TestBombFixture(unittest.TestCase):
    def test_bomb_is_a_valid_container(self):
        container = parse_container(BOMB.read_bytes())
        self.assertEqual(container.format, "rpyc2")
        self.assertEqual(container.slot_numbers, (1,))

    def test_bomb_exceeds_the_device_cap(self):
        data = BOMB.read_bytes()
        entry = parse_container(data).get_slot(1)
        with self.assertRaises(RpycError):
            decompress_slot(data, entry, max_bytes=1 << 20)


if __name__ == "__main__":
    unittest.main()
