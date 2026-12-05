"""Command-line inspection of the virtual game filesystem."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from .provider import GameFilesystem, VfsError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.vfs",
        description="Resolve a Ren'Py game directory plus its .rpa archives read-only.",
    )
    parser.add_argument("game_root", type=Path, help="game directory (usually game/)")
    parser.add_argument("--list", action="store_true", help="list every logical file")
    parser.add_argument(
        "--read",
        metavar="LOGICAL_PATH",
        help="print size and SHA-256 of one file without writing it",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument(
        "--no-archives",
        action="store_true",
        help="ignore .rpa/.rpi archives and index loose files only",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    try:
        fs = GameFilesystem(
            args.game_root, include_archives=not args.no_archives
        )
    except VfsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.read is not None:
        try:
            payload = fs.read(args.read)
        except FileNotFoundError:
            print(f"error: no file named {args.read!r}", file=sys.stderr)
            return 1
        except VfsError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        entry = fs.resolve(args.read)
        digest = hashlib.sha256(payload).hexdigest()
        if args.json:
            print(
                json.dumps(
                    {
                        "path": entry.logical_path if entry else args.read,
                        "source": entry.source if entry else "unknown",
                        "archive": entry.archive if entry else None,
                        "bytes": len(payload),
                        "sha256": digest,
                    },
                    indent=2,
                )
            )
        else:
            print(f"path   : {entry.logical_path if entry else args.read}")
            print(f"source : {entry.source if entry else 'unknown'}"
                  + (f" ({entry.archive})" if entry and entry.archive else ""))
            print(f"bytes  : {len(payload)}")
            print(f"sha256 : {digest}")
        return 0

    files = fs.list_files()

    if args.json:
        document = fs.to_dict()
        if args.list:
            document["entries"] = [
                fs.resolve(name).to_dict() for name in files
            ]
        print(json.dumps(document, indent=2))
        return 0

    print(f"root    : {fs.root}")
    print(f"files   : {len(files)}")
    print(f"archives: {', '.join(fs.archive_names()) or 'none'}")
    for warning in fs.warnings:
        print(f"warning : {warning}")

    if args.list:
        for name in files:
            entry = fs.resolve(name)
            marker = "loose" if entry.source == "loose" else entry.archive
            print(f"  {entry.size:>10}  [{marker}] {name}")

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
