"""Tests for the bounded compiled-script inventory."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from fixtures import (
    make_rpyc,
    make_script_payload,
    make_script_payload_with_classes,
)
from tools.asset_prep.scripts import scan_scripts


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class ScanScriptsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_reports_versions_and_keys(self) -> None:
        _write(self.root / "a.rpyc", make_rpyc({1: make_script_payload(version=1)}))
        _write(
            self.root / "sub" / "b.rpymc",
            make_rpyc({1: make_script_payload(version=2, key="locked")}),
        )
        _write(self.root / "notes.txt", b"ignored")

        report = scan_scripts(self.root)

        self.assertEqual(len(report.entries), 2)
        self.assertEqual(report.scanned, 2)
        self.assertFalse(report.truncated)
        self.assertEqual(report.versions, {1: 1, 2: 1})
        self.assertEqual(report.keys, ("locked", "unlocked"))
        self.assertEqual(report.failures, ())
        self.assertEqual(
            [entry.path for entry in report.entries], ["a.rpyc", "sub/b.rpymc"]
        )

    def test_corrupt_script_is_a_failure(self) -> None:
        _write(self.root / "good.rpyc", make_rpyc({1: make_script_payload()}))
        _write(self.root / "bad.rpyc", b"RENPY RPC2" + b"\x00" * 40)

        report = scan_scripts(self.root)

        self.assertEqual(len(report.entries), 1)
        self.assertEqual(len(report.failures), 1)
        self.assertIn("bad.rpyc", report.failures[0])

    def test_limit_truncates_scan(self) -> None:
        for index in range(3):
            _write(
                self.root / f"{index}.rpyc",
                make_rpyc({1: make_script_payload(version=index)}),
            )

        report = scan_scripts(self.root, limit=2)

        self.assertEqual(report.scanned, 2)
        self.assertEqual(len(report.entries), 2)
        self.assertTrue(report.truncated)

    def test_symlinked_scripts_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as outside_tmp:
            outside = Path(outside_tmp) / "outside.rpyc"
            _write(outside, make_rpyc({1: make_script_payload()}))
            try:
                os.symlink(outside, self.root / "linked.rpyc")
            except OSError as exc:
                self.skipTest(f"symlinks unavailable: {exc}")

            report = scan_scripts(self.root)
            self.assertEqual(report.entries, ())

    def test_class_surface_is_aggregated(self) -> None:
        _write(
            self.root / "a.rpyc",
            make_rpyc(
                {
                    1: make_script_payload_with_classes(
                        ("renpy.ast.Say", "renpy.ast.Menu")
                    )
                }
            ),
        )
        _write(
            self.root / "b.rpyc",
            make_rpyc({1: make_script_payload_with_classes(("renpy.ast.Say",))}),
        )

        report = scan_scripts(self.root)

        self.assertEqual(report.classes["renpy.ast.Say"], 2)
        self.assertEqual(report.classes["renpy.ast.Menu"], 1)
        self.assertEqual(
            report.renpy_classes,
            {"renpy.ast.Say": 2, "renpy.ast.Menu": 1},
        )
        self.assertFalse(report.version_mismatch)

        document = report.to_dict()
        self.assertEqual(document["classes"]["renpy.ast.Say"], 2)
        self.assertFalse(document["version_mismatch"])

    def test_version_mismatch_is_detected(self) -> None:
        _write(self.root / "a.rpyc", make_rpyc({1: make_script_payload(version=1)}))
        _write(self.root / "b.rpyc", make_rpyc({1: make_script_payload(version=2)}))

        report = scan_scripts(self.root)

        self.assertTrue(report.version_mismatch)
        self.assertTrue(report.to_dict()["version_mismatch"])

    def test_plain_payload_has_no_classes(self) -> None:
        _write(self.root / "a.rpyc", make_rpyc({1: make_script_payload()}))
        report = scan_scripts(self.root)

        self.assertEqual(report.classes, {})
        self.assertEqual(report.renpy_classes, {})


if __name__ == "__main__":
    unittest.main()
