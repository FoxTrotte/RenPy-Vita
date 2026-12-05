"""Deterministic cache-key and manifest helpers for asset preparation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .image_meta import ImageInfo, info_canonical_json

TOOL_VERSION = "0.1.0"
SCHEMA_VERSION = 1


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_cache_key(
    *,
    source_sha256: str,
    logical_path: str,
    info: ImageInfo,
    profile: str,
    tool_version: str = TOOL_VERSION,
) -> str:
    """Return a stable key for a source asset and all conversion settings.

    The key deliberately includes the source content hash, the logical Ren'Py
    path, parsed metadata, the target profile and the converter version. A
    filename-only key is never sufficient.
    """

    if not source_sha256 or len(source_sha256) != 64:
        raise ValueError("source_sha256 must be a 64-character SHA-256 hex digest")
    if not logical_path or logical_path.startswith("/") or ".." in Path(logical_path).parts:
        raise ValueError(f"unsafe logical path: {logical_path!r}")

    material = "\0".join(
        [
            "renpy-vita-asset-cache",
            str(SCHEMA_VERSION),
            tool_version,
            profile,
            source_sha256,
            logical_path,
            info_canonical_json(info),
        ]
    ).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def manifest_entry(
    *,
    logical_path: str,
    source_path: str,
    source_size: int,
    source_sha256: str,
    info: ImageInfo,
    profile: str,
) -> dict[str, Any]:
    return {
        "logical_path": logical_path,
        "source_path": source_path,
        "source_size": source_size,
        "source_sha256": source_sha256,
        "metadata": {
            "format": info.format,
            "width": info.width,
            "height": info.height,
            "bit_depth": info.bit_depth,
            "has_alpha": info.has_alpha,
            "is_animated": info.is_animated,
            "frame_count": info.frame_count,
            "decoded_rgba_bytes": info.decoded_rgba_bytes,
            "total_decoded_rgba_bytes": info.total_decoded_rgba_bytes,
            "notes": info.notes,
        },
        "cache_key": make_cache_key(
            source_sha256=source_sha256,
            logical_path=logical_path,
            info=info,
            profile=profile,
        ),
        "profile": profile,
        "action": "preserve",
        "reason": "inventory-only; no conversion performed",
    }


def build_manifest(
    *,
    game_root: str,
    scan_root: str,
    profile: str,
    entries: list[dict[str, Any]],
) -> dict[str, Any]:
    entries = sorted(entries, key=lambda item: item["logical_path"])
    return {
        "schema": SCHEMA_VERSION,
        "tool_version": TOOL_VERSION,
        "game_root": game_root,
        "scan_root": scan_root,
        "profile": profile,
        "entry_count": len(entries),
        "total_source_bytes": sum(item["source_size"] for item in entries),
        "total_decoded_rgba_bytes": sum(
            item["metadata"]["total_decoded_rgba_bytes"] for item in entries
        ),
        "entries": entries,
    }


def write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(manifest, indent=2, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")
