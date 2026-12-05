"""Tests for read-only PE/ELF native-binary inventory."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from fixtures import make_elf, make_pe
from tools.asset_prep.native_bin import classify_native, scan_native_binaries


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class PeTests(unittest.TestCase):
    def test_x64_launcher(self) -> None:
        entry = classify_native("renpy.exe", make_pe(0x8664), 4096)
        assert entry is not None
        self.assertEqual(entry.format, "pe")
        self.assertEqual(entry.arch, "x86_64")
        self.assertEqual(entry.kind, "exe")
        self.assertEqual(entry.category, "launcher")
        self.assertTrue(entry.is_executable)
        self.assertFalse(entry.is_dll)
        self.assertFalse(entry.requires_vita_rebuild)
        self.assertIn("PE32+", entry.note)

    def test_x86_engine_dll(self) -> None:
        entry = classify_native(
            "lib/py3-windows-x86_64/engine.dll",
            make_pe(0x014C, dll=True, pe32plus=False),
            4096,
        )
        assert entry is not None
        self.assertEqual(entry.arch, "x86")
        self.assertEqual(entry.kind, "dll")
        self.assertEqual(entry.category, "engine_or_bundled_library")
        self.assertTrue(entry.is_dll)
        self.assertFalse(entry.requires_vita_rebuild)

    def test_game_supplied_pyd_needs_vita_rebuild(self) -> None:
        entry = classify_native(
            "game/plugin.pyd",
            make_pe(0x01C4, dll=True, pe32plus=False),
            4096,
        )
        assert entry is not None
        self.assertEqual(entry.arch, "arm")
        self.assertEqual(entry.kind, "pyd")
        self.assertEqual(entry.category, "game_specific")
        self.assertTrue(entry.requires_vita_rebuild)
        self.assertIn("requires a Vita rebuild", entry.note)

    def test_truncated_pe_is_not_classified(self) -> None:
        self.assertIsNone(classify_native("bad.exe", b"MZ", 2))


class ElfTests(unittest.TestCase):
    def test_arm_shared_object(self) -> None:
        entry = classify_native(
            "game/libplugin.so",
            make_elf(40, elf_class=1, e_type=3),
            4096,
        )
        assert entry is not None
        self.assertEqual(entry.format, "elf")
        self.assertEqual(entry.arch, "arm")
        self.assertEqual(entry.kind, "so")
        self.assertTrue(entry.is_dll)
        self.assertEqual(entry.category, "game_specific")
        self.assertTrue(entry.requires_vita_rebuild)

    def test_x86_64_shared_object(self) -> None:
        entry = classify_native(
            "lib/linux-x86_64/libengine.so",
            make_elf(62, elf_class=2, e_type=3),
            4096,
        )
        assert entry is not None
        self.assertEqual(entry.arch, "x86_64")
        self.assertEqual(entry.category, "engine_or_bundled_library")


class ScanTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_inventory_classifies_engine_and_game_code(self) -> None:
        _write(self.root / "renpy.exe", make_pe(0x8664))
        _write(self.root / "lib" / "engine.dll", make_pe(0x8664, dll=True))
        _write(self.root / "game" / "plugin.pyd", make_pe(0x01C4, dll=True, pe32plus=False))
        _write(self.root / "game" / "readme.txt", b"not native")

        report = scan_native_binaries(self.root)

        self.assertEqual(len(report.entries), 3)
        self.assertEqual(report.game_specific_count, 1)
        self.assertEqual(
            [entry.path for entry in report.entries],
            ["game/plugin.pyd", "lib/engine.dll", "renpy.exe"],
        )
        self.assertEqual(report.warnings, ())

    def test_unrecognised_native_file_is_a_warning(self) -> None:
        _write(self.root / "game" / "broken.dll", b"not a pe")
        report = scan_native_binaries(self.root)
        self.assertEqual(len(report.entries), 0)
        self.assertEqual(len(report.warnings), 1)
        self.assertIn("broken.dll", report.warnings[0])

    def test_symlinked_native_files_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as outside_tmp:
            outside = Path(outside_tmp) / "hidden.dll"
            _write(outside, make_pe(0x8664, dll=True))
            game = self.root / "game"
            game.mkdir()
            try:
                os.symlink(outside, game / "linked.dll")
            except OSError as exc:
                self.skipTest(f"symlinks unavailable: {exc}")

            report = scan_native_binaries(self.root)
            self.assertEqual(report.entries, ())


if __name__ == "__main__":
    unittest.main()
