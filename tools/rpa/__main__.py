"""Command-line inspection of Ren'Py ``.rpa`` archives."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .archive import RpaError, entry_sha256, parse_archive, read_entry


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.rpa",
        description="Inspect a Ren'Py .rpa archive without extracting or executing it.",
    )
    parser.add_argument("archive", type=Path, help="path to the .rpa file")
    parser.add_argument(
        "--list",
        action="store_true",
        help="list every logical path with its size",
    )
    parser.add_argument(
        "--show",
        metavar="LOGICAL_PATH",
        help="print size and SHA-256 of one entry without writing it",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON",
    )
    parser.add_argument(
        "--max-entry-bytes",
        type=int,
        default=None,
        help="refuse entries larger than this when reading one",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    try:
        data = args.archive.read_bytes()
    except OSError as exc:
        print(f"error: cannot read {args.archive}: {exc}", file=sys.stderr)
        return 2

    try:
        archive = parse_archive(data)
    except RpaError as exc:
        print(f"error: {args.archive}: {exc}", file=sys.stderr)
        return 1

    if args.show is not None:
        try:
            payload = read_entry(
                data,
                archive,
                args.show,
                max_bytes=args.max_entry_bytes
                if args.max_entry_bytes is not None
                else 512 * 1024 * 1024,
            )
        except KeyError:
            print(f"error: no entry named {args.show!r}", file=sys.stderr)
            return 1
        except RpaError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        digest = entry_sha256(data, archive, args.show)
        if args.json:
            print(
                json.dumps(
                    {
                        "path": args.show,
                        "bytes": len(payload),
                        "sha256": digest,
                    },
                    indent=2,
                )
            )
        else:
            print(f"path   : {args.show}")
            print(f"bytes  : {len(payload)}")
            print(f"sha256 : {digest}")
        return 0

    if args.json:
        document = archive.to_dict()
        if args.list:
            document["files"] = [
                {
                    "path": name,
                    "bytes": archive.entry_size(name),
                    "segments": [
                        segment.to_dict() for segment in archive.segments[name]
                    ],
                }
                for name in archive.names()
            ]
        print(json.dumps(document, indent=2))
        return 0

    print(f"file    : {args.archive}")
    print(f"format  : {archive.format} (version {archive.version})")
    print(f"size    : {archive.size}")
    print(f"index   : {archive.index_offset}")
    print(f"key     : {archive.key if archive.key is not None else '-'}")
    print(f"entries : {len(archive)}")
    print(
        "bytes   : "
        + str(sum(archive.entry_size(name) for name in archive.names()))
    )

    for warning in archive.warnings:
        print(f"warning : {warning}")

    if args.list:
        for name in archive.names():
            parts = archive.segments[name]
            extra = f" ({len(parts)} segments)" if len(parts) > 1 else ""
            print(f"  {archive.entry_size(name):>10}  {name}{extra}")

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
