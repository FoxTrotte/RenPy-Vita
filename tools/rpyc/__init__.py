"""Ren'Py compiled-script (``.rpyc``) inspection.

The public entry points are :func:`inspect_rpyc` and :func:`inspect_file`.
Both are read-only and never execute the embedded pickle.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .container import (
    DATA_OFFSET,
    DEFAULT_MAX_PAYLOAD_BYTES,
    KNOWN_RPYC_MAGICS,
    MD5_SIZE,
    RPYC2_HEADER,
    RpycContainer,
    RpycError,
    RpycRead,
    RpycSlot,
    parse_container,
    read_script_slot,
    read_slot,
    source_digest,
    verify_source_digest,
)
from .pickle_scan import (
    Opaque,
    PickleInfo,
    PickleObject,
    PlainPickle,
    format_tree,
    reconstruct_pickle,
    scan_pickle,
)

__all__ = [
    "DATA_OFFSET",
    "KNOWN_RPYC_MAGICS",
    "MD5_SIZE",
    "RPYC2_HEADER",
    "Opaque",
    "PickleInfo",
    "PickleObject",
    "PlainPickle",
    "RpycContainer",
    "RpycError",
    "RpycInfo",
    "RpycSlot",
    "format_tree",
    "inspect_file",
    "inspect_rpyc",
    "parse_container",
    "read_script_slot",
    "read_slot",
    "reconstruct_pickle",
    "scan_pickle",
    "source_digest",
    "verify_source_digest",
]


@dataclass(frozen=True)
class RpycInfo:
    container: RpycContainer
    slot: int
    payload_bytes: int
    trailing_bytes: int
    pickle: PickleInfo

    def to_dict(self) -> dict[str, Any]:
        return {
            "container": self.container.to_dict(),
            "slot": self.slot,
            "payload_bytes": self.payload_bytes,
            "trailing_bytes": self.trailing_bytes,
            "pickle": self.pickle.to_dict(),
        }


def _with_legacy_digest(read: RpycRead) -> RpycRead:
    if read.container.format != "legacy-v1" or read.container.digest is not None:
        return read
    if len(read.trailing) != MD5_SIZE:
        return read
    container = dataclasses.replace(read.container, digest=read.trailing)
    return RpycRead(
        container=container,
        slot=read.slot,
        payload=read.payload,
        trailing=b"",
    )


def inspect_rpyc(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
) -> RpycInfo:
    """Validate a ``.rpyc`` container and statically inspect its script slot."""

    read = _with_legacy_digest(read_script_slot(data, max_bytes=max_bytes))
    info = scan_pickle(read.payload)
    return RpycInfo(
        container=read.container,
        slot=read.slot,
        payload_bytes=len(read.payload),
        trailing_bytes=len(read.trailing),
        pickle=info,
    )


def inspect_file(path: str | Path, *, max_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES) -> RpycInfo:
    """Inspect a ``.rpyc`` file from disk."""

    return inspect_rpyc(Path(path).read_bytes(), max_bytes=max_bytes)
