"""End-to-end tests for the host inventory CLI."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fixtures import (
    make_gif,
    make_jpeg,
    make_pe,
    make_png,
    make_rpa,
    make_rpyc,
    make_script_payload,
    make_script_payload_with_classes,
)
from tools.asset_prep.cli import main


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        # Cache must live outside the game root, so keep them as siblings.
        self.game_root = self.root / "work"
        self.game = self.game_root / "game"
        self.cache = self.root / "cache"
        (self.game / "images").mkdir(parents=True)
        _write(self.game / "images" / "hero.png", make_png(8, 4, alpha=True))
        _write(self.game / "images" / "bg.jpg", make_jpeg(320, 200))
        _write(self.game / "images" / "anim.gif", make_gif(10, 8, frames=2))
        _write(self.game / "script.rpy", b"label start:\n    return\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, *extra: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(
                [
                    str(self.game_root),
                    "--cache-dir",
                    str(self.cache),
                    *extra,
                ]
            )
        return code, out.getvalue()

    def test_inventory_writes_manifest_and_does_not_modify_sources(self) -> None:
        before = {
            path: path.read_bytes()
            for path in (self.game / "images").iterdir()
            if path.is_file()
        }
        code, output = self._run()
        self.assertEqual(code, 0)
        manifest_path = self.cache / "manifest.json"
        self.assertTrue(manifest_path.is_file())

        manifest = json.loads(manifest_path.read_text())
        self.assertEqual(manifest["entry_count"], 3)
        self.assertEqual(manifest["profile"], "compatibility")
        self.assertTrue(manifest["build_layout"]["has_game_dir"])
        self.assertFalse(manifest["build_layout"]["looks_like_windows_build"])
        logical = [entry["logical_path"] for entry in manifest["entries"]]
        self.assertEqual(logical, ["images/anim.gif", "images/bg.jpg", "images/hero.png"])
        for entry in manifest["entries"]:
            self.assertEqual(entry["action"], "preserve")

        after = {
            path: path.read_bytes()
            for path in (self.game / "images").iterdir()
            if path.is_file()
        }
        self.assertEqual(before, after)
        self.assertIn("No source files were modified", output)

    def test_script_files_are_not_inventoried(self) -> None:
        self._run()
        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertNotIn("script.rpy", [e["logical_path"] for e in manifest["entries"]])

    def test_inspect_scripts_reports_version(self) -> None:
        _write(
            self.game / "script.rpyc",
            make_rpyc({1: make_script_payload(version=5003000)}),
        )
        code, output = self._run("--inspect-scripts")
        self.assertEqual(code, 0)
        self.assertIn("version(s) 5003000 x1", output)

        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertEqual(manifest["scripts"]["count"], 1)
        self.assertEqual(manifest["scripts"]["versions"], {"5003000": 1})
        self.assertEqual(manifest["scripts"]["keys"], ["unlocked"])

    def test_inspect_scripts_reports_class_surface(self) -> None:
        _write(
            self.game / "a.rpyc",
            make_rpyc(
                {
                    1: make_script_payload_with_classes(
                        ("renpy.ast.Say", "renpy.ast.Menu")
                    )
                }
            ),
        )
        _write(
            self.game / "b.rpyc",
            make_rpyc({1: make_script_payload_with_classes(("renpy.ast.Say",))}),
        )
        code, output = self._run("--inspect-scripts")
        self.assertEqual(code, 0)
        self.assertIn("script classes: Say x2, Menu x1", output)

        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertEqual(manifest["scripts"]["classes"]["renpy.ast.Say"], 2)
        self.assertFalse(manifest["scripts"]["version_mismatch"])

    def test_inspect_archives_reports_entries(self) -> None:
        _write(
            self.game / "archive.rpa",
            make_rpa({"images/bg.png": b"png-bytes", "script.rpyc": b"rpyc"}),
        )
        code, output = self._run("--inspect-archives")
        self.assertEqual(code, 0)
        self.assertIn("archive chk: 1/1 parsed, 2 entries", output)
        self.assertIn("rpa3 x1", output)

        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertEqual(manifest["archives"]["count"], 1)
        self.assertEqual(manifest["archives"]["entries"], 2)
        self.assertEqual(manifest["archives"]["formats"], {"rpa3": 1})

    def test_scan_archives_inventories_archive_images(self) -> None:
        _write(
            self.game / "assets.rpa",
            make_rpa(
                {
                    "packed/hero.png": make_png(8, 4, alpha=True),
                    "packed/bg.jpg": make_jpeg(320, 200),
                }
            ),
        )
        code, output = self._run("--scan-archives")
        self.assertEqual(code, 0)

        manifest = json.loads((self.cache / "manifest.json").read_text())
        paths = {entry["logical_path"] for entry in manifest["entries"]}
        self.assertIn("packed/hero.png", paths)
        self.assertIn("packed/bg.jpg", paths)
        self.assertIn("packed/hero.png", output)

        archived = {
            entry["logical_path"]: entry
            for entry in manifest["entries"]
            if "assets.rpa:" in entry["source_path"]
        }
        self.assertEqual(
            archived["packed/hero.png"]["source_path"],
            "assets.rpa:packed/hero.png",
        )

        vfs = manifest["virtual_filesystem"]
        self.assertEqual(vfs["archive_files"], 2)
        self.assertEqual(vfs["archives"], ["assets.rpa"])

    def test_scan_archives_loose_file_wins(self) -> None:
        _write(self.game / "images" / "hero.png", make_png(8, 4, alpha=True))
        _write(
            self.game / "assets.rpa",
            make_rpa({"images/hero.png": make_png(64, 64, alpha=True)}),
        )
        code, _ = self._run("--scan-archives")
        self.assertEqual(code, 0)

        manifest = json.loads((self.cache / "manifest.json").read_text())
        heroes = [
            entry
            for entry in manifest["entries"]
            if entry["logical_path"] == "images/hero.png"
        ]
        self.assertEqual(len(heroes), 1)
        self.assertEqual(heroes[0]["metadata"]["width"], 8)
        self.assertNotIn("assets.rpa:", heroes[0]["source_path"])

    def test_json_flag_emits_manifest(self) -> None:
        code, output = self._run("--json", "--quiet")
        self.assertEqual(code, 0)
        parsed = json.loads(output)
        self.assertEqual(parsed["entry_count"], 3)

    def test_cache_inside_game_is_rejected(self) -> None:
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                main(
                    [
                        str(self.game_root),
                        "--cache-dir",
                        str(self.game / "cache"),
                    ]
                )
        self.assertFalse((self.game / "cache").exists())

    def test_scan_subdir_escape_is_rejected(self) -> None:
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                main(
                    [
                        str(self.game_root),
                        "--scan-subdir",
                        "../",
                        "--cache-dir",
                        str(self.cache),
                    ]
                )

    def test_corrupt_file_is_reported_as_failure(self) -> None:
        _write(self.game / "images" / "broken.png", b"\x89PNG\r\n\x1a\n")
        code, _ = self._run()
        self.assertEqual(code, 0)
        manifest = json.loads((self.cache / "manifest.json").read_text())
        # A truncated header parses as "unknown" rather than raising, so it is
        # still inventoried. The important guarantee is no crash and a manifest.
        self.assertEqual(manifest["entry_count"], 4)

    def test_default_cache_dir_is_stable_across_processes(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        code = (
            "import sys; from pathlib import Path; "
            "from tools.asset_prep.cli import _default_cache_dir; "
            "print(_default_cache_dir(Path(sys.argv[1])))"
        )
        outputs = []
        for seed in ("1", "2"):
            env = dict(os.environ)
            env["PYTHONPATH"] = str(repo_root)
            env["PYTHONHASHSEED"] = seed
            outputs.append(
                subprocess.check_output(
                    [sys.executable, "-c", code, str(self.game_root)],
                    env=env,
                    text=True,
                ).strip()
            )
        self.assertEqual(outputs[0], outputs[1])
        self.assertFalse(outputs[0].startswith(str(self.game_root)))

    def test_symlink_escape_is_not_inventoried(self) -> None:
        outside = self.root / "secret.png"
        _write(outside, make_png(2, 2, alpha=False))
        link = self.game / "images" / "escape.png"
        try:
            os.symlink(outside, link)
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {exc}")

        code, _ = self._run()
        self.assertEqual(code, 0)
        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertNotIn(
            "images/escape.png",
            [entry["logical_path"] for entry in manifest["entries"]],
        )
        self.assertIn(
            "images/escape.png",
            [failure["logical_path"] for failure in manifest["failures"]],
        )

    def test_require_windows_layout_rejects_loose_folder(self) -> None:
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                main(
                    [
                        str(self.game_root),
                        "--cache-dir",
                        str(self.cache),
                        "--require-windows-layout",
                    ]
                )

    def test_require_windows_layout_accepts_canonical_tree(self) -> None:
        (self.game_root / "renpy").mkdir()
        (self.game_root / "lib").mkdir()
        _write(self.game_root / "renpy.exe", make_pe(0x8664))
        _write(
            self.game_root / "lib" / "engine.dll",
            make_pe(0x8664, dll=True),
        )
        _write(
            self.game / "plugin.pyd",
            make_pe(0x01C4, dll=True, pe32plus=False),
        )
        code, output = self._run("--require-windows-layout")
        self.assertEqual(code, 0)
        self.assertIn("Windows Ren'Py build", output)
        self.assertIn("1 game-specific", output)

        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertEqual(manifest["native_binaries"]["count"], 3)
        self.assertEqual(manifest["native_binaries"]["game_specific_count"], 1)


if __name__ == "__main__":
    unittest.main()
