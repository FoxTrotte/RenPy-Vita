"""Tests for the bounded .rpa inventory used by the host CLI."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import make_rpa
from tools.asset_prep.archives import scan_archives


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class ScanArchivesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_reports_format_and_entries(self) -> None:
        _write(
            self.root / "game" / "archive.rpa",
            make_rpa({"a.png": b"aaaa", "b.png": b"bbbbbb"}),
        )
        report = scan_archives(self.root)

        self.assertEqual(len(report.entries), 1)
        self.assertEqual(report.scanned, 1)
        self.assertFalse(report.truncated)
        entry = report.entries[0]
        self.assertEqual(entry.path, "game/archive.rpa")
        self.assertEqual(entry.format, "rpa3")
        self.assertEqual(entry.version, 3)
        self.assertEqual(entry.entries, 2)
        self.assertEqual(entry.data_bytes, 10)
        self.assertEqual(report.total_entries, 2)
        self.assertEqual(report.formats, {"rpa3": 1})

    def test_multiple_formats(self) -> None:
        _write(self.root / "v2.rpa", make_rpa({"a": b"a"}, version=2))
        _write(self.root / "v1.rpi", make_rpa({"b": b"b"}, version=1))
        report = scan_archives(self.root)

        self.assertEqual(report.formats, {"rpa1": 1, "rpa2": 1})

    def test_corrupt_archive_is_reported_as_failure(self) -> None:
        _write(self.root / "broken.rpa", b"RPA-3.0 " + b"z" * 32)
        report = scan_archives(self.root)

        self.assertEqual(report.entries, ())
        self.assertEqual(report.scanned, 1)
        self.assertEqual(len(report.failures), 1)
        self.assertIn("broken.rpa", report.failures[0])

    def test_oversized_archive_is_rejected(self) -> None:
        _write(self.root / "big.rpa", make_rpa({"a": b"a" * 4096}))
        report = scan_archives(self.root, max_bytes=64)

        self.assertEqual(report.entries, ())
        self.assertIn("exceeds", report.failures[0])

    def test_limit_truncates(self) -> None:
        for index in range(5):
            _write(
                self.root / f"a{index}.rpa",
                make_rpa({f"{index}.txt": b"x"}),
            )
        report = scan_archives(self.root, limit=2)

        self.assertEqual(len(report.entries), 2)
        self.assertEqual(report.scanned, 2)
        self.assertTrue(report.truncated)

    def test_symlink_is_skipped(self) -> None:
        target = self.root / "outside.rpa"
        _write(target, make_rpa({"a": b"a"}))
        (self.root / "scan").mkdir()
        link = self.root / "scan" / "link.rpa"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not supported here")

        report = scan_archives(self.root / "scan")
        self.assertEqual(report.entries, ())
        self.assertEqual(report.scanned, 0)

    def test_to_dict_is_json_ready(self) -> None:
        import json

        _write(self.root / "a.rpa", make_rpa({"x": b"x"}))
        document = scan_archives(self.root).to_dict()

        json.dumps(document)
        self.assertEqual(document["count"], 1)
        self.assertEqual(document["archives"][0]["path"], "a.rpa")

    def test_empty_directory(self) -> None:
        report = scan_archives(self.root)
        self.assertEqual(report.entries, ())
        self.assertEqual(report.formats, {})
        self.assertEqual(report.total_entries, 0)


if __name__ == "__main__":
    unittest.main()
