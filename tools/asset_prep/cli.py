"""Host-side, read-only Ren'Py asset inventory.

This is the Phase 3 prototype. It reports image metadata and writes a
deterministic manifest to a cache directory outside the game. It does not
convert, resize, recompress or modify any source asset.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from .cache import TOOL_VERSION, build_manifest, manifest_entry, write_manifest
from .archives import scan_archives
from .image_meta import IMAGE_EXTENSIONS, MAX_HEADER_BYTES, inspect_bytes, inspect_file
from .layout import detect_build_layout
from .native_bin import scan_native_binaries
from .scripts import scan_scripts
from tools.vfs import GameFilesystem, VfsError

PROFILES = ("compatibility", "balanced", "storage-saver")


def _choose_scan_root(game_root: Path, requested: str | None) -> Path:
    if requested:
        candidate = (game_root / requested).resolve()
    else:
        game_dir = game_root / "game"
        candidate = game_dir.resolve() if game_dir.is_dir() else game_root.resolve()

    root = game_root.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise SystemExit(f"scan root escapes game root: {candidate}") from exc
    return candidate


def _iter_images(scan_root: Path):
    for path in sorted(scan_root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        yield path


def _default_cache_dir(game_root: Path) -> Path:
    # Never default to a directory inside the game. This keeps the original
    # game folder/archive untouched and makes cache deletion explicit.
    #
    # Use a stable content-derived suffix, not Python's hash(): str hashes are
    # salted per process, so hash() would move the cache on every run and
    # defeat reuse.
    key = hashlib.sha256(str(game_root.resolve()).encode("utf-8")).hexdigest()[:8]
    return Path.home() / ".cache" / "renpy-vita" / f"{game_root.name}-{key}"


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="renpy-vita-asset-prep",
        description="Inventory Ren'Py images without modifying the game.",
    )
    parser.add_argument("game_root", type=Path, help="game root containing game/ (or an asset folder)")
    parser.add_argument(
        "--scan-subdir",
        help="subdirectory to scan relative to game_root (default: game/ when present, else game_root)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        help="cache directory outside the game (default: ~/.cache/renpy-vita/<game>)",
    )
    parser.add_argument(
        "--profile",
        choices=PROFILES,
        default="compatibility",
        help="conversion profile to record in the cache key (no conversion yet)",
    )
    parser.add_argument("--json", action="store_true", help="write the manifest JSON to stdout")
    parser.add_argument("--quiet", action="store_true", help="suppress the human-readable summary")
    parser.add_argument(
        "--require-windows-layout",
        action="store_true",
        help="error unless the folder looks like a Windows Ren'Py build",
    )
    parser.add_argument(
        "--inspect-scripts",
        action="store_true",
        help="parse .rpyc/.rpymc containers and report their script version (read-only)",
    )
    parser.add_argument(
        "--inspect-archives",
        action="store_true",
        help="parse .rpa archive indexes and report formats/entries (read-only)",
    )
    parser.add_argument(
        "--scan-archives",
        action="store_true",
        help="enumerate images through the virtual filesystem (loose files plus .rpa members)",
    )
    args = parser.parse_args(argv)

    game_root = args.game_root.resolve()
    if not game_root.is_dir():
        parser.error(f"game_root is not a directory: {game_root}")

    layout = detect_build_layout(game_root)
    if args.require_windows_layout and not layout.looks_like_windows_build:
        parser.error(
            "game_root does not look like a Windows Ren'Py build: "
            + "; ".join(layout.warnings)
        )
    native = scan_native_binaries(game_root)

    scan_root = _choose_scan_root(game_root, args.scan_subdir)
    if not scan_root.is_dir():
        parser.error(f"scan root is not a directory: {scan_root}")

    scripts = scan_scripts(scan_root) if args.inspect_scripts else None
    archives = scan_archives(scan_root) if args.inspect_archives else None

    cache_dir = (args.cache_dir or _default_cache_dir(game_root)).resolve()
    if _inside(cache_dir, game_root):
        parser.error(
            f"cache directory must be outside the original game folder: {cache_dir}"
        )

    entries = []
    failures = []
    virtual_fs = None

    if args.scan_archives:
        try:
            virtual_fs = GameFilesystem(scan_root)
        except VfsError as exc:
            parser.error(str(exc))

        for name in virtual_fs.list_files():
            if Path(name).suffix.lower() not in IMAGE_EXTENSIONS:
                continue

            entry = virtual_fs.resolve(name)
            if entry is None:
                continue

            try:
                data = virtual_fs.read(name, max_bytes=MAX_HEADER_BYTES)
            except (VfsError, FileNotFoundError) as exc:
                failures.append({"logical_path": name, "error": str(exc)})
                continue

            if entry.source == "archive":
                source_path = f"{entry.archive}:{name}"
            else:
                source_path = str((scan_root / name).relative_to(game_root))

            entries.append(
                manifest_entry(
                    logical_path=name,
                    source_path=source_path,
                    source_size=len(data),
                    source_sha256=hashlib.sha256(data).hexdigest(),
                    info=inspect_bytes(data),
                    profile=args.profile,
                )
            )
    else:
        for path in _iter_images(scan_root):
            logical_path = path.relative_to(scan_root).as_posix()

            # Game packages are untrusted input. Reject symlinks that resolve
            # outside the scan root so inventory cannot be tricked into reading
            # arbitrary host files.
            try:
                path.resolve(strict=True).relative_to(scan_root.resolve())
            except (OSError, ValueError):
                failures.append(
                    {
                        "logical_path": logical_path,
                        "error": "path resolves outside the scan root",
                    }
                )
                continue

            try:
                info, digest, size = inspect_file(path)
            except (OSError, ValueError) as exc:
                failures.append({"logical_path": logical_path, "error": str(exc)})
                continue
            entries.append(
                manifest_entry(
                    logical_path=logical_path,
                    source_path=str(path.relative_to(game_root)),
                    source_size=size,
                    source_sha256=digest,
                    info=info,
                    profile=args.profile,
                )
            )

    manifest = build_manifest(
        game_root=str(game_root),
        scan_root=str(scan_root),
        profile=args.profile,
        entries=entries,
    )
    manifest["failures"] = sorted(failures, key=lambda item: item["logical_path"])
    manifest["entry_count"] = len(entries)
    manifest["build_layout"] = layout.to_dict()
    manifest["native_binaries"] = native.to_dict()
    if scripts is not None:
        manifest["scripts"] = scripts.to_dict()
    if archives is not None:
        manifest["archives"] = archives.to_dict()
    if virtual_fs is not None:
        manifest["virtual_filesystem"] = virtual_fs.to_dict()

    manifest_path = cache_dir / "manifest.json"
    write_manifest(manifest_path, manifest)

    if args.json:
        json.dump(manifest, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")

    if not args.quiet:
        print(f"RenPy-Vita asset prep {TOOL_VERSION}")
        print(f"game root : {game_root}")
        print(f"scan root : {scan_root}")
        print(f"cache     : {cache_dir}")
        print(f"profile   : {args.profile}")
        print(
            "layout    : "
            + ("Windows Ren'Py build" if layout.looks_like_windows_build else "loose/non-Windows layout")
            + f" (game/={'yes' if layout.has_game_dir else 'no'}, "
            + f"renpy/={'yes' if layout.has_renpy_dir else 'no'}, "
            + f"lib/={'yes' if layout.has_lib_dir else 'no'})"
        )
        print(
            f"scripts   : {layout.rpyc_files} .rpyc, "
            f"{layout.rpy_files} .rpy, {layout.rpa_files} .rpa"
        )
        if native.entries:
            print(
                f"native    : {len(native.entries)} binary(ies), "
                f"{native.game_specific_count} game-specific"
            )
            for entry in native.entries:
                if entry.requires_vita_rebuild:
                    print(
                        f"  needs Vita rebuild: {entry.path} "
                        f"({entry.format}/{entry.arch})"
                    )
        else:
            print("native    : none detected")
        if scripts is not None:
            versions = (
                ", ".join(
                    f"{version} x{count}"
                    for version, count in sorted(scripts.versions.items())
                )
                or "unknown"
            )
            print(
                f"script chk: {len(scripts.entries)}/{scripts.scanned} parsed, "
                f"version(s) {versions}"
            )
            if scripts.keys:
                print(f"  script keys: {', '.join(scripts.keys)}")
            classes = scripts.renpy_classes
            if classes:
                top = sorted(classes.items(), key=lambda item: (-item[1], item[0]))[:12]
                print(
                    "  script classes: "
                    + ", ".join(
                        f"{name.rsplit('.', 1)[-1]} x{count}"
                        for name, count in top
                    )
                )
            if scripts.version_mismatch:
                print(
                    "  warning: scripts were compiled by more than one "
                    "Ren'Py version"
                )
            if scripts.truncated:
                print("  script scan truncated (raise the script limit to inspect more)")
            for failure in scripts.failures:
                print(f"  script error: {failure}")
        if archives is not None:
            formats = (
                ", ".join(
                    f"{name} x{count}"
                    for name, count in sorted(archives.formats.items())
                )
                or "none"
            )
            print(
                f"archive chk: {len(archives.entries)}/{archives.scanned} parsed, "
                f"{archives.total_entries} entries, format(s) {formats}"
            )
            if archives.truncated:
                print("  archive scan truncated (raise the archive limit to inspect more)")
            for entry in archives.entries:
                for warning in entry.warnings:
                    print(f"  archive warning: {entry.path}: {warning}")
            for failure in archives.failures:
                print(f"  archive error: {failure}")
        if virtual_fs is not None:
            summary = manifest["virtual_filesystem"]
            print(
                f"vfs       : {summary['files']} files "
                f"({summary['loose_files']} loose, "
                f"{summary['archive_files']} archived)"
            )
            for warning in virtual_fs.warnings:
                print(f"  vfs warning: {warning}")
        if layout.warnings:
            print("layout warnings: " + "; ".join(layout.warnings))
        for warning in native.warnings:
            print(f"warning   : {warning}")
        print()
        print(f"{'format':<8} {'size':>11} {'alpha':<5} {'anim':<5} {'decoded':>12}  path")
        for entry in manifest["entries"]:
            meta = entry["metadata"]
            decoded = meta["total_decoded_rgba_bytes"]
            print(
                f"{meta['format']:<8} "
                f"{meta['width']}x{meta['height']:<6} "
                f"{'yes' if meta['has_alpha'] else 'no':<5} "
                f"{'yes' if meta['is_animated'] else 'no':<5} "
                f"{decoded:>12}  {entry['logical_path']}"
            )
        print()
        print(
            f"{len(entries)} image(s), "
            f"{manifest['total_source_bytes']} source bytes, "
            f"{manifest['total_decoded_rgba_bytes']} estimated decoded RGBA bytes"
        )
        if failures:
            print(f"{len(failures)} failure(s); see {manifest_path}")
        print(f"manifest: {manifest_path}")
        print("No source files were modified and no conversion was performed.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
