"""Tests for the read-only virtual game filesystem."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fixtures import make_rpa
from tools.vfs.provider import (
    GameFilesystem,
    VfsError,
    normalize_logical_path,
)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class NormalizeTests(unittest.TestCase):
    def test_collapses_repeated_slashes(self) -> None:
        self.assertEqual(normalize_logical_path("a//b///c"), "a/b/c")

    def test_strips_leading_slashes(self) -> None:
        self.assertEqual(normalize_logical_path("///a/b"), "a/b")

    def test_leaves_plain_paths_alone(self) -> None:
        self.assertEqual(normalize_logical_path("images/bg.png"), "images/bg.png")


class GameFilesystemTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_lists_loose_files(self) -> None:
        _write(self.root / "images" / "bg.png", b"png")
        _write(self.root / "script.rpyc", b"rpyc")
        fs = GameFilesystem(self.root)

        self.assertEqual(fs.list_files(), ("images/bg.png", "script.rpyc"))
        self.assertEqual(len(fs), 2)
        self.assertTrue(fs.loadable("images/bg.png"))
        self.assertFalse(fs.loadable("images/missing.png"))

    def test_reads_loose_file(self) -> None:
        _write(self.root / "a.txt", b"hello")
        fs = GameFilesystem(self.root)
        self.assertEqual(fs.read("a.txt"), b"hello")

    def test_missing_file_raises(self) -> None:
        fs = GameFilesystem(self.root)
        with self.assertRaises(FileNotFoundError):
            fs.read("nope.txt")

    def test_case_insensitive_loose_lookup(self) -> None:
        _write(self.root / "images" / "Bg.PNG", b"png")
        fs = GameFilesystem(self.root)

        self.assertTrue(fs.loadable("IMAGES/bg.png"))
        self.assertEqual(fs.read("Images/BG.PNG"), b"png")
        entry = fs.resolve("IMAGES/BG.PNG")
        self.assertEqual(entry.logical_path, "images/Bg.PNG")
        self.assertEqual(entry.source, "loose")

    def test_nfc_normalisation(self) -> None:
        # "é" as e + combining acute vs precomposed.
        decomposed = "cafe\u0301.txt"
        composed = "caf\u00e9.txt"
        _write(self.root / composed, b"x")
        fs = GameFilesystem(self.root)

        self.assertTrue(fs.loadable(decomposed))
        self.assertEqual(fs.read(decomposed), b"x")

    def test_path_normalisation_on_lookup(self) -> None:
        _write(self.root / "images" / "bg.png", b"png")
        fs = GameFilesystem(self.root)
        self.assertEqual(fs.read("//images///bg.png"), b"png")

    def test_archive_members_are_listed(self) -> None:
        _write(
            self.root / "archive.rpa",
            make_rpa({"images/hero.png": b"hero", "audio/theme.ogg": b"ogg"}),
        )
        fs = GameFilesystem(self.root)

        self.assertEqual(
            fs.list_files(), ("audio/theme.ogg", "images/hero.png")
        )
        self.assertEqual(fs.read("images/hero.png"), b"hero")
        entry = fs.resolve("images/hero.png")
        self.assertEqual(entry.source, "archive")
        self.assertEqual(entry.archive, "archive.rpa")
        self.assertEqual(fs.archive_names(), ("archive.rpa",))

    def test_archive_file_is_not_listed_as_a_game_file(self) -> None:
        _write(self.root / "archive.rpa", make_rpa({"a.txt": b"a"}))
        fs = GameFilesystem(self.root)
        self.assertNotIn("archive.rpa", fs.list_files())

    def test_loose_file_wins_over_archive(self) -> None:
        _write(self.root / "same.txt", b"loose")
        _write(self.root / "archive.rpa", make_rpa({"same.txt": b"archive"}))
        fs = GameFilesystem(self.root)

        self.assertEqual(fs.read("same.txt"), b"loose")
        self.assertEqual(fs.resolve("same.txt").source, "loose")

    def test_force_archives_prefers_archive(self) -> None:
        _write(self.root / "same.txt", b"loose")
        _write(self.root / "archive.rpa", make_rpa({"same.txt": b"archive"}))
        fs = GameFilesystem(self.root, force_archives=True)

        self.assertEqual(fs.read("same.txt"), b"archive")
        self.assertEqual(fs.resolve("same.txt").source, "archive")

    def test_archives_are_searched_in_descending_order(self) -> None:
        # Upstream sorts arc_files in reverse, so "b.rpa" is searched first.
        _write(self.root / "a.rpa", make_rpa({"dup.txt": b"from-a"}))
        _write(self.root / "b.rpa", make_rpa({"dup.txt": b"from-b"}))
        fs = GameFilesystem(self.root)

        self.assertEqual(fs.archive_names(), ("b.rpa", "a.rpa"))
        self.assertEqual(fs.read("dup.txt"), b"from-b")

    def test_no_archives_flag(self) -> None:
        _write(self.root / "archive.rpa", make_rpa({"a.txt": b"a"}))
        fs = GameFilesystem(self.root, include_archives=False)

        self.assertEqual(fs.list_files(), ())
        self.assertFalse(fs.loadable("a.txt"))
        self.assertEqual(fs.archive_names(), ())

    def test_saves_and_cache_are_excluded(self) -> None:
        _write(self.root / "saves" / "1.save", b"s")
        _write(self.root / "cache" / "x.bin", b"c")
        _write(self.root / "keep.txt", b"k")
        fs = GameFilesystem(self.root)

        self.assertEqual(fs.list_files(), ("keep.txt",))

    def test_hidden_files_and_directories_are_skipped(self) -> None:
        _write(self.root / ".hidden", b"h")
        _write(self.root / ".dir" / "x.txt", b"x")
        _write(self.root / "visible.txt", b"v")
        fs = GameFilesystem(self.root)

        self.assertEqual(fs.list_files(), ("visible.txt",))

    def test_traversal_is_rejected(self) -> None:
        _write(self.root / "a.txt", b"a")
        fs = GameFilesystem(self.root)

        for name in ("../a.txt", "..", "/etc/passwd", "a/../../b"):
            self.assertFalse(fs.loadable(name), name)
            with self.assertRaises(FileNotFoundError):
                fs.read(name)

    def test_symlinked_file_is_skipped(self) -> None:
        outside = self.root.parent / "outside-secret.txt"
        outside.write_bytes(b"secret")
        try:
            (self.root / "link.txt").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not supported here")

        fs = GameFilesystem(self.root)
        self.assertEqual(fs.list_files(), ())
        self.assertFalse(fs.loadable("link.txt"))

    def test_corrupt_archive_is_reported_not_fatal(self) -> None:
        _write(self.root / "broken.rpa", b"RPA-3.0 " + b"z" * 32)
        _write(self.root / "ok.txt", b"ok")
        fs = GameFilesystem(self.root)

        self.assertEqual(fs.list_files(), ("ok.txt",))
        self.assertTrue(any("broken.rpa" in w for w in fs.warnings))

    def test_size_limit_on_read(self) -> None:
        _write(self.root / "big.bin", b"x" * 4096)
        fs = GameFilesystem(self.root)
        with self.assertRaises(VfsError):
            fs.read("big.bin", max_bytes=1024)

    def test_archive_size_limit(self) -> None:
        _write(self.root / "a.rpa", make_rpa({"a.txt": b"a"}))
        fs = GameFilesystem(self.root, max_archive_bytes=8)
        self.assertEqual(fs.list_files(), ())
        self.assertTrue(any("archive limit" in w or "exceeds" in w for w in fs.warnings))

    def test_to_dict_is_json_ready(self) -> None:
        _write(self.root / "a.txt", b"a")
        _write(self.root / "b.rpa", make_rpa({"c.txt": b"c"}))
        document = GameFilesystem(self.root).to_dict()

        json.dumps(document)
        self.assertEqual(document["files"], 2)
        self.assertEqual(document["loose_files"], 1)
        self.assertEqual(document["archive_files"], 1)

    def test_root_must_exist(self) -> None:
        with self.assertRaises(VfsError):
            GameFilesystem(self.root / "missing")


class VfsCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write(self.root / "images" / "bg.png", b"png-bytes")
        _write(self.root / "archive.rpa", make_rpa({"script.rpyc": b"rpyc"}))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONPATH"] = os.getcwd()
        return subprocess.run(
            [sys.executable, "-m", "tools.vfs", str(self.root), *args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_summary(self) -> None:
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("files   : 2", result.stdout)
        self.assertIn("archives: archive.rpa", result.stdout)

    def test_list_shows_source(self) -> None:
        result = self._run("--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[loose] images/bg.png", result.stdout)
        self.assertIn("[archive.rpa] script.rpyc", result.stdout)

    def test_read_archive_member(self) -> None:
        result = self._run("--read", "script.rpyc")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("source : archive (archive.rpa)", result.stdout)
        self.assertIn("sha256 :", result.stdout)

    def test_read_missing_returns_error(self) -> None:
        result = self._run("--read", "nope.txt")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no file named", result.stderr)

    def test_json(self) -> None:
        result = self._run("--json", "--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads(result.stdout)
        self.assertEqual(document["files"], 2)
        self.assertEqual(len(document["entries"]), 2)

    def test_no_archives(self) -> None:
        result = self._run("--no-archives", "--json")
        document = json.loads(result.stdout)
        self.assertEqual(document["files"], 1)
        self.assertEqual(document["archives"], [])


if __name__ == "__main__":
    unittest.main()
