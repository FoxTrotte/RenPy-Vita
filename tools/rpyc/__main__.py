"""Inspect one or more .rpyc files from the command line.

Example:
    python3 -m tools.rpyc path/to/game/game/script.rpyc

The output is structural only; the embedded pickle is never executed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import RpycError, format_tree, inspect_file, read_script_slot, reconstruct_pickle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.rpyc",
        description="Read-only Ren'Py .rpyc container and pickle inspector.",
    )
    parser.add_argument("paths", nargs="+", type=Path, help=".rpyc files or directories")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument(
        "--tree",
        action="store_true",
        help="print the reconstructed object graph (never executed)",
    )
    parser.add_argument(
        "--tree-depth",
        type=int,
        default=6,
        help="maximum tree depth for --tree (default: 6)",
    )
    args = parser.parse_args(argv)

    if args.tree and args.json:
        parser.error("--tree and --json are mutually exclusive")

    files: list[Path] = []
    for path in args.paths:
        if path.is_dir():
            files.extend(sorted(path.rglob("*.rpyc")))
        else:
            files.append(path)

    status = 0
    reports = []
    for path in files:
        try:
            info = inspect_file(path)
        except (OSError, RpycError) as exc:
            status = 1
            reports.append({"path": str(path), "error": str(exc)})
            continue
        reports.append({"path": str(path), **info.to_dict()})

    if args.json:
        json.dump(reports, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return status

    for report in reports:
        if "error" in report:
            print(f"{report['path']}: ERROR {report['error']}")
            continue
        container = report["container"]
        pickle = report["pickle"]
        print(f"{report['path']}")
        print(
            f"  format={container['format']} size={container['size']} "
            f"slots={[slot['slot'] for slot in container['slots']]} "
            f"digest={container['digest']}"
        )
        print(
            f"  slot={report['slot']} payload={report['payload_bytes']} "
            f"protocol={pickle['protocol']} opcodes={pickle['opcode_count']}"
        )
        print(
            f"  script_tuple={pickle['is_script_tuple']} "
            f"version={pickle['version']} key={pickle['key']!r}"
        )
        print(f"  data_keys={pickle['data_keys']}")
        print(f"  globals={pickle['globals']}")
        if args.tree:
            try:
                read = read_script_slot(path.read_bytes())
                plain = reconstruct_pickle(read.payload)
            except (OSError, RpycError) as exc:
                print(f"  tree: ERROR {exc}")
            else:
                print("  tree:")
                for line in format_tree(plain.value, max_depth=args.tree_depth):
                    print(f"    {line}")
        for warning in container["warnings"]:
            print(f"  warning: {warning}")

    return status


if __name__ == "__main__":
    raise SystemExit(main())
