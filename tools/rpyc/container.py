"""Read-only parsing of Ren'Py compiled script files (``.rpyc``).

Ren'Py 8.x writes the "RPYC2" container described by
``renpy/script.py:write_rpyc_header`` / ``read_rpyc_data``:

    offset 0    b"RENPY RPC2"                       (10 bytes)
    offset 10   three slot records, struct "III"     (36 bytes)
                (slot, start, length)
    offset 46   zlib-compressed pickle payloads
    end - 16    MD5 of the source .rpy plus RPYC_MAGIC

Slot 1 holds the script data before static transforms, slot 2 after. A
slot record with slot number 0 terminates the table. Very old files use a
"legacy" layout where the whole file is a single zlib stream.

This module only reads the container. It never imports, unpickles or executes
game data; see :mod:`tools.rpyc.pickle_scan`.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

RPYC2_HEADER = b"RENPY RPC2"
SLOT_TABLE_ENTRIES = 3
SLOT_RECORD_SIZE = 12
SLOT_TABLE_OFFSET = len(RPYC2_HEADER)
DATA_OFFSET = SLOT_TABLE_OFFSET + SLOT_TABLE_ENTRIES * SLOT_RECORD_SIZE
MD5_SIZE = hashlib.md5().digest_size

#: RPYC_MAGIC values used to hash a source .rpy for digest comparison.
#: Ren'Py changes this whenever the compiled format changes.
KNOWN_RPYC_MAGICS = {
    "8.5": b"_2025-07-06",
}

DEFAULT_MAX_SLOT_BYTES = 64 * 1024 * 1024
DEFAULT_MAX_PAYLOAD_BYTES = 64 * 1024 * 1024


class RpycError(Exception):
    """Raised when a .rpyc file is malformed or exceeds a safety limit."""


@dataclass(frozen=True)
class RpycSlot:
    slot: int
    offset: int
    length: int

    def to_dict(self) -> dict[str, Any]:
        return {"slot": self.slot, "offset": self.offset, "length": self.length}


@dataclass(frozen=True)
class RpycContainer:
    format: str
    size: int
    slots: tuple[RpycSlot, ...]
    digest: bytes | None
    warnings: tuple[str, ...] = ()

    @property
    def slot_numbers(self) -> tuple[int, ...]:
        return tuple(slot.slot for slot in self.slots)

    def get_slot(self, slot: int) -> RpycSlot | None:
        for entry in self.slots:
            if entry.slot == slot:
                return entry
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "size": self.size,
            "slots": [slot.to_dict() for slot in self.slots],
            "digest": self.digest.hex() if self.digest is not None else None,
            "warnings": list(self.warnings),
        }


def parse_container(data: bytes) -> RpycContainer:
    """Parse the outer container without decompressing any payload."""

    if len(data) < len(RPYC2_HEADER):
        raise RpycError(
            f"file is too short for a .rpyc header ({len(data)} bytes)"
        )

    if data[: len(RPYC2_HEADER)] != RPYC2_HEADER:
        # Legacy layout: the whole file is one zlib stream for slot 1.
        return RpycContainer(
            format="legacy-v1",
            size=len(data),
            slots=(RpycSlot(1, 0, len(data)),),
            digest=None,
            warnings=(),
        )

    warnings: list[str] = []
    slots: list[RpycSlot] = []
    seen: set[int] = set()

    for index in range(SLOT_TABLE_ENTRIES):
        pos = SLOT_TABLE_OFFSET + index * SLOT_RECORD_SIZE
        slot, start, length = struct.unpack_from("III", data, pos)

        if slot == 0:
            break

        if slot in seen:
            raise RpycError(f"duplicate slot {slot} in slot table")
        if slot > SLOT_TABLE_ENTRIES:
            raise RpycError(f"slot number {slot} is out of range")
        if length == 0:
            raise RpycError(f"slot {slot} has zero length")
        if start < DATA_OFFSET:
            raise RpycError(
                f"slot {slot} starts at {start}, inside the header "
                f"(data begins at {DATA_OFFSET})"
            )
        if start + length > len(data):
            raise RpycError(
                f"slot {slot} range {start}+{length} exceeds file size {len(data)}"
            )

        seen.add(slot)
        slots.append(RpycSlot(slot, start, length))

    if not slots:
        raise RpycError("slot table is empty")

    # Ren'Py always appends the source digest. Treat the final 16 bytes as the
    # digest, but warn if a slot claims to cover it.
    digest: bytes | None = None
    if len(data) >= MD5_SIZE:
        digest = data[-MD5_SIZE:]
        digest_start = len(data) - MD5_SIZE
        for entry in slots:
            if entry.offset + entry.length > digest_start:
                warnings.append(
                    f"slot {entry.slot} overlaps the trailing {MD5_SIZE}-byte digest"
                )
                digest = None
                break

    ordered = tuple(sorted(slots, key=lambda entry: entry.slot))
    _check_overlaps(ordered, warnings)

    return RpycContainer(
        format="rpyc2",
        size=len(data),
        slots=ordered,
        digest=digest,
        warnings=tuple(warnings),
    )


def _check_overlaps(slots: tuple[RpycSlot, ...], warnings: list[str]) -> None:
    by_offset = sorted(slots, key=lambda entry: entry.offset)
    for previous, current in zip(by_offset, by_offset[1:]):
        if previous.offset + previous.length > current.offset:
            warnings.append(
                f"slot {previous.slot} and slot {current.slot} overlap"
            )


def decompress_slot(
    data: bytes,
    entry: RpycSlot,
    *,
    max_bytes: int = DEFAULT_MAX_SLOT_BYTES,
) -> tuple[bytes, bytes]:
    """Decompress one slot.

    Returns ``(payload, unused_trailing_bytes)``. ``max_bytes`` bounds the
    decompressed size so a crafted file cannot exhaust host memory.
    """

    if entry.offset + entry.length > len(data):
        raise RpycError(
            f"slot {entry.slot} range exceeds file size ({len(data)} bytes)"
        )

    blob = data[entry.offset : entry.offset + entry.length]
    decompressor = zlib.decompressobj()

    try:
        payload = decompressor.decompress(blob, max_bytes + 1)
    except zlib.error as exc:
        raise RpycError(f"slot {entry.slot} is not a valid zlib stream: {exc}") from exc

    if len(payload) > max_bytes:
        raise RpycError(
            f"slot {entry.slot} decompresses to more than {max_bytes} bytes"
        )
    if not decompressor.eof:
        if decompressor.unconsumed_tail:
            raise RpycError(
                f"slot {entry.slot} decompresses to more than {max_bytes} bytes"
            )
        raise RpycError(f"slot {entry.slot} is a truncated zlib stream")

    return payload, decompressor.unused_data


@dataclass(frozen=True)
class RpycRead:
    """A decompressed slot plus the container it came from."""

    container: RpycContainer
    slot: int
    payload: bytes
    trailing: bytes = field(default=b"", repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "container": self.container.to_dict(),
            "slot": self.slot,
            "payload_bytes": len(self.payload),
            "trailing_bytes": len(self.trailing),
        }


def read_slot(
    data: bytes,
    slot: int,
    *,
    max_bytes: int = DEFAULT_MAX_SLOT_BYTES,
) -> RpycRead | None:
    """Read and decompress ``slot``, or return ``None`` when absent."""

    container = parse_container(data)
    entry = container.get_slot(slot)
    if entry is None:
        return None

    payload, trailing = decompress_slot(data, entry, max_bytes=max_bytes)
    return RpycRead(container=container, slot=slot, payload=payload, trailing=trailing)


def read_script_slot(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_SLOT_BYTES,
) -> RpycRead:
    """Read the slot Ren'Py prefers: slot 2, then slot 1."""

    container = parse_container(data)
    for slot in (2, 1):
        entry = container.get_slot(slot)
        if entry is None:
            continue
        payload, trailing = decompress_slot(data, entry, max_bytes=max_bytes)
        return RpycRead(container=container, slot=slot, payload=payload, trailing=trailing)

    raise RpycError(
        "no script slot found (expected slot 2 or slot 1, "
        f"have {list(container.slot_numbers)})"
    )


def source_digest(source: bytes, magic: bytes) -> bytes:
    """Compute the digest Ren'Py stores after a compiled script."""

    return hashlib.md5(source + magic).digest()


def verify_source_digest(
    container: RpycContainer,
    source: bytes,
    *,
    magic: bytes | None = None,
) -> bool | None:
    """Compare a container's digest with a source file.

    Returns ``True``/``False``, or ``None`` when the container has no digest.
    """

    if container.digest is None:
        return None
    if magic is None:
        magic = KNOWN_RPYC_MAGICS["8.5"]
    return source_digest(source, magic) == container.digest
