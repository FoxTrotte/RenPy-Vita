"""Tests for the read-only .rpa archive reader."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from fixtures import make_rpa, make_rpa_with_index
from tools.rpa.archive import (
    RpaError,
    detect_format,
    entry_sha256,
    is_safe_logical_path,
    parse_archive,
    read_entry,
)


def _files() -> dict[str, bytes]:
    return {
        "images/bg.png": b"\x89PNG\r\n\x1a\n" + b"background" * 20,
        "images/hero.png": b"hero-sprite-data",
        "script.rpyc": b"RENPY RPC2" + b"\x00" * 30,
        "audio/theme.ogg": b"OggS" + bytes(range(64)),
    }


class RpaFormatTests(unittest.TestCase):
    def test_detect_format(self) -> None:
        self.assertEqual(detect_format(make_rpa({}, version=3)), ("rpa3", 3))
        self.assertEqual(detect_format(make_rpa({}, version=2)), ("rpa2", 2))
        self.assertEqual(detect_format(make_rpa({}, version=1)), ("rpa1", 1))

    def test_unknown_header_is_rejected(self) -> None:
        with self.assertRaises(RpaError):
            detect_format(b"NOT-AN-RPA" + b"\x00" * 40)

    def test_short_file_is_rejected(self) -> None:
        with self.assertRaises(RpaError):
            parse_archive(b"RPA-3.0 " + b"0" * 4)

    def test_non_hex_offset_is_rejected(self) -> None:
        data = b"RPA-3.0 " + b"z" * 16 + b" " + b"0" * 8 + b"\n"
        data += b"\x00" * (40 - len(data))
        with self.assertRaises(RpaError):
            parse_archive(data)

    def test_index_offset_outside_file_is_rejected(self) -> None:
        data = b"RPA-3.0 " + b"%016x" % 0xFFFF + b" " + b"%08x" % 0
        data += b"\n" + b"\x00" * (40 - len(data))
        with self.assertRaises(RpaError):
            parse_archive(data)

    def test_corrupt_index_zlib_is_rejected(self) -> None:
        data = b"RPA-3.0 " + b"%016x" % 40 + b" " + b"%08x" % 0
        data += b"\n" + b"\x00" * (40 - len(data))
        with self.assertRaises(RpaError):
            parse_archive(data + b"not zlib")

    def test_truncated_index_zlib_is_rejected(self) -> None:
        blob = zlib.compress(b"x" * 1000, 6)
        data = b"RPA-3.0 " + b"%016x" % 40 + b" " + b"%08x" % 0
        data += b"\n" + b"\x00" * (40 - len(data))
        with self.assertRaises(RpaError):
            parse_archive(data + blob[: len(blob) // 2])

    def test_index_size_limit_is_enforced(self) -> None:
        blob = zlib.compress(b"x" * 1_000_000, 9)
        data = b"RPA-3.0 " + b"%016x" % 40 + b" " + b"%08x" % 0
        data += b"\n" + b"\x00" * (40 - len(data))
        with self.assertRaises(RpaError):
            parse_archive(data + blob, max_index_bytes=1024)

    def test_index_must_be_a_dict(self) -> None:
        data = make_rpa_with_index(["not", "a", "dict"])
        with self.assertRaises(RpaError):
            parse_archive(data)

    def test_non_string_key_is_rejected(self) -> None:
        data = make_rpa_with_index({42: [(0, 0)]})
        with self.assertRaises(RpaError):
            parse_archive(data)

    def test_bad_segment_arity_is_rejected(self) -> None:
        data = make_rpa_with_index({"a": [(1, 2, b"", "extra")]})
        with self.assertRaises(RpaError):
            parse_archive(data)

    def test_non_integer_bounds_are_rejected(self) -> None:
        data = make_rpa_with_index({"a": [("1", "2")]})
        with self.assertRaises(RpaError):
            parse_archive(data)

    def test_out_of_bounds_segment_is_rejected(self) -> None:
        data = make_rpa_with_index({"a": [(10**9, 10)]})
        with self.assertRaises(RpaError):
            parse_archive(data)


class RpaReadTests(unittest.TestCase):
    def test_round_trip_v3(self) -> None:
        files = _files()
        data = make_rpa(files, version=3, key=0x1234ABCD)
        archive = parse_archive(data)

        self.assertEqual(archive.version, 3)
        self.assertEqual(archive.key, 0x1234ABCD)
        self.assertEqual(len(archive), len(files))
        for name, payload in files.items():
            self.assertEqual(read_entry(data, archive, name), payload)

    def test_round_trip_v2(self) -> None:
        files = _files()
        data = make_rpa(files, version=2)
        archive = parse_archive(data)

        self.assertEqual(archive.version, 2)
        self.assertIsNone(archive.key)
        for name, payload in files.items():
            self.assertEqual(read_entry(data, archive, name), payload)

    def test_round_trip_v1(self) -> None:
        files = _files()
        data = make_rpa(files, version=1)
        archive = parse_archive(data)

        self.assertEqual(archive.version, 1)
        for name, payload in files.items():
            self.assertEqual(read_entry(data, archive, name), payload)

    def test_prefix_segment_is_prepended(self) -> None:
        files = {"script.rpyc": b"compiled-bytes"}
        data = make_rpa(files, version=3, prefix={"script.rpyc": b"# prefix\n"})
        archive = parse_archive(data)

        self.assertEqual(
            read_entry(data, archive, "script.rpyc"),
            b"# prefix\n" + b"compiled-bytes",
        )
        self.assertEqual(
            archive.entry_size("script.rpyc"),
            len(b"# prefix\n") + len(b"compiled-bytes"),
        )

    def test_multi_segment_entry_is_concatenated(self) -> None:
        # Build an index by hand: one logical file stored in two runs.
        # Offsets are absolute, so they start after the 24-byte v2 header.
        body = b"hello" + b"-gap-" + b"world"
        index = {"greeting.txt": [(24, 5), (24 + 10, 5)]}
        data = make_rpa_with_index(index, version=2, body=body)
        archive = parse_archive(data)

        self.assertEqual(read_entry(data, archive, "greeting.txt"), b"helloworld")
        self.assertEqual(archive.entry_size("greeting.txt"), 10)

    def test_missing_entry_raises_key_error(self) -> None:
        archive = parse_archive(make_rpa({"a.txt": b"x"}))
        with self.assertRaises(KeyError):
            read_entry(b"", archive, "missing.txt")

    def test_entry_size_limit_is_enforced(self) -> None:
        data = make_rpa({"big.bin": b"x" * 4096})
        archive = parse_archive(data)
        with self.assertRaises(RpaError):
            read_entry(data, archive, "big.bin", max_bytes=1024)

    def test_entry_sha256_matches_bytes(self) -> None:
        import hashlib

        data = make_rpa({"a.txt": b"hello"})
        archive = parse_archive(data)
        self.assertEqual(
            entry_sha256(data, archive, "a.txt"),
            hashlib.sha256(b"hello").hexdigest(),
        )

    def test_empty_archive_is_valid(self) -> None:
        archive = parse_archive(make_rpa({}))
        self.assertEqual(len(archive), 0)
        self.assertEqual(archive.names(), ())

    def test_to_dict_reports_totals(self) -> None:
        files = _files()
        archive = parse_archive(make_rpa(files))
        document = archive.to_dict()
        self.assertEqual(document["entries"], len(files))
        self.assertEqual(
            document["total_bytes"], sum(len(value) for value in files.values())
        )
        self.assertEqual(json.dumps(document) and True, True)


class RpaPathSafetyTests(unittest.TestCase):
    def test_safe_paths(self) -> None:
        for name in ("a.png", "images/bg.png", "game/script.rpyc", "a.b/c.d"):
            self.assertTrue(is_safe_logical_path(name), name)

    def test_unsafe_paths(self) -> None:
        for name in (
            "",
            "/etc/passwd",
            "\\windows\\system32",
            "../escape",
            "a/../../escape",
            "a/./b",
            "a//b",
            "C:/windows",
            "a\x00b",
        ):
            self.assertFalse(is_safe_logical_path(name), name)

    def test_unsafe_entries_are_skipped_with_a_warning(self) -> None:
        index = {
            "good.txt": [(0, 4)],
            "../../evil.txt": [(0, 4)],
        }
        data = make_rpa_with_index(index, version=2, body=b"data")
        archive = parse_archive(data)

        self.assertEqual(archive.names(), ("good.txt",))
        self.assertTrue(any("evil.txt" in w for w in archive.warnings))


class RpaCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.path = self.root / "game.rpa"
        self.path.write_bytes(make_rpa(_files(), key=0xCAFEBABE))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONPATH"] = os.getcwd()
        return subprocess.run(
            [sys.executable, "-m", "tools.rpa", str(self.path), *args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_summary(self) -> None:
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("format  : rpa3 (version 3)", result.stdout)
        self.assertIn("entries : 4", result.stdout)

    def test_list(self) -> None:
        result = self._run("--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("images/bg.png", result.stdout)
        self.assertIn("script.rpyc", result.stdout)

    def test_show_does_not_write_a_file(self) -> None:
        before = set(self.root.iterdir())
        result = self._run("--show", "script.rpyc")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sha256 :", result.stdout)
        self.assertEqual(set(self.root.iterdir()), before)

    def test_json_list(self) -> None:
        result = self._run("--json", "--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads(result.stdout)
        self.assertEqual(document["format"], "rpa3")
        self.assertEqual(len(document["files"]), 4)

    def test_missing_entry_returns_error(self) -> None:
        result = self._run("--show", "nope.txt")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no entry named", result.stderr)

    def test_missing_file_returns_error(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = os.getcwd()
        result = subprocess.run(
            [sys.executable, "-m", "tools.rpa", str(self.root / "nope.rpa")],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(result.returncode, 2)

    def test_corrupt_archive_returns_error(self) -> None:
        self.path.write_bytes(b"RPA-3.0 " + b"z" * 32)
        result = self._run()
        self.assertEqual(result.returncode, 1)
        self.assertIn("error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
