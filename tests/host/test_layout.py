"""Tests for Windows Ren'Py build-layout detection."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from tools.asset_prep.layout import detect_build_layout


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class LayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_canonical_windows_layout(self) -> None:
        _write(self.root / "game" / "script.rpyc")
        _write(self.root / "game" / "archive.rpa")
        _write(self.root / "game" / "source.rpy")
        _write(self.root / "renpy" / "vc_version.py")
        (self.root / "lib").mkdir()
        _write(self.root / "renpy.exe")

        layout = detect_build_layout(self.root)

        self.assertTrue(layout.looks_like_windows_build)
        self.assertTrue(layout.has_game_dir)
        self.assertTrue(layout.has_renpy_dir)
        self.assertTrue(layout.has_lib_dir)
        self.assertEqual(layout.launcher_files, ("renpy.exe",))
        self.assertEqual(layout.rpyc_files, 1)
        self.assertEqual(layout.rpy_files, 1)
        self.assertEqual(layout.rpa_files, 1)
        self.assertEqual(layout.warnings, ())

    def test_loose_asset_folder_is_not_a_windows_build(self) -> None:
        _write(self.root / "images" / "hero.png")
        layout = detect_build_layout(self.root)
        self.assertFalse(layout.looks_like_windows_build)
        self.assertFalse(layout.has_game_dir)
        self.assertIn("missing game/ directory", layout.warnings)

    def test_game_dir_without_engine_or_launcher_is_incomplete(self) -> None:
        _write(self.root / "game" / "script.rpyc")
        layout = detect_build_layout(self.root)
        self.assertFalse(layout.looks_like_windows_build)
        self.assertTrue(layout.has_game_dir)
        self.assertIn("missing renpy/ directory; engine version may be unavailable", layout.warnings)
        self.assertIn("no .exe launcher found", layout.warnings)

    def test_symlinked_files_and_directories_are_not_counted(self) -> None:
        _write(self.root / "game" / "real.rpyc")
        outside = self.root / "outside"
        _write(outside / "hidden.rpyc")
        try:
            os.symlink(outside / "hidden.rpyc", self.root / "game" / "linked.rpyc")
            os.symlink(outside, self.root / "game" / "linked_dir")
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {exc}")

        layout = detect_build_layout(self.root)
        self.assertEqual(layout.rpyc_files, 1)


if __name__ == "__main__":
    unittest.main()
