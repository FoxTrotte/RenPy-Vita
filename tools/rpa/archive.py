"""Read-only parsing of Ren'Py ``.rpa`` asset archives.

Ren'Py resolves game files from loose files and archives. Released games often
ship their assets inside ``.rpa`` archives, so the runtime needs a reader that
follows the upstream layout exactly.

Three formats exist, all defined by ``renpy/loader.py`` in the pinned tree:

``RPA-3.0``  (current)
    40-byte header ``b"RPA-3.0 "`` + 16 hex digits of index offset + a
    separator + 8 hex digits of key. The index at ``offset`` is a
    zlib-compressed pickle. Every ``(offset, length)`` pair in the index is
    XOR-obfuscated with ``key``.

``RPA-2.0``
    24-byte header ``b"RPA-2.0 "`` + 16 hex digits of index offset. Same
    zlib+pickle index, no obfuscation.

``RPA-1.0``
    The whole file is a single zlib-compressed pickle index. Ren'Py recognises
    it by the zlib magic ``\\x78\\x9c`` rather than a text header.

The index maps a logical game path to a list of segments::

    {"images/bg.png": [(offset, length)]}
    {"script.rpyc":    [(offset, length, b"prefix bytes")]}

A single segment with a prefix means "read ``length`` bytes at ``offset`` and
prepend ``prefix``". Multiple segments are concatenated in order.

The index is a pickle, so this module never calls ``pickle.load``. It uses
:func:`tools.rpyc.pickle_scan.reconstruct_pickle`, which walks opcodes and
rebuilds plain containers without importing or executing anything.

Archives are treated as untrusted input: all offsets and lengths are bounds
checked against the real file size, and logical paths are rejected if they
could escape a game root.
"""

from __future__ import annotations

import hashlib
import zlib
from dataclasses import dataclass
from typing import Any, Mapping

from tools.rpyc.container import RpycError
from tools.rpyc.pickle_scan import Opaque, PickleObject, reconstruct_pickle

RPA3_HEADER = b"RPA-3.0 "
RPA2_HEADER = b"RPA-2.0 "
RPA1_MAGIC = b"\x78\x9c"

RPA3_HEADER_SIZE = 40
RPA2_HEADER_SIZE = 24

DEFAULT_MAX_INDEX_BYTES = 128 * 1024 * 1024
DEFAULT_MAX_ENTRY_BYTES = 512 * 1024 * 1024


class RpaError(Exception):
    """Raised when a .rpa archive is malformed or exceeds a safety limit."""


@dataclass(frozen=True)
class RpaSegment:
    """One contiguous run of bytes belonging to a logical file."""

    offset: int
    length: int
    prefix: bytes = b""

    @property
    def total_length(self) -> int:
        return len(self.prefix) + self.length

    def to_dict(self) -> dict[str, Any]:
        return {
            "offset": self.offset,
            "length": self.length,
            "prefix_bytes": len(self.prefix),
        }


@dataclass(frozen=True)
class RpaArchive:
    format: str
    version: int
    size: int
    index_offset: int
    key: int | None
    segments: Mapping[str, tuple[RpaSegment, ...]]
    warnings: tuple[str, ...] = ()

    def __len__(self) -> int:
        return len(self.segments)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self.segments))

    def get(self, logical_path: str) -> tuple[RpaSegment, ...] | None:
        return self.segments.get(logical_path)

    def entry_size(self, logical_path: str) -> int:
        parts = self.segments.get(logical_path)
        if parts is None:
            raise KeyError(logical_path)
        return sum(part.total_length for part in parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "version": self.version,
            "size": self.size,
            "index_offset": self.index_offset,
            "key": self.key,
            "entries": len(self.segments),
            "total_bytes": sum(
                sum(part.total_length for part in parts)
                for parts in self.segments.values()
            ),
            "warnings": list(self.warnings),
        }


def _decompress(data: bytes, *, max_bytes: int, what: str) -> bytes:
    decompressor = zlib.decompressobj()

    try:
        payload = decompressor.decompress(data, max_bytes + 1)
    except zlib.error as exc:
        raise RpaError(f"{what} is not a valid zlib stream: {exc}") from exc

    if len(payload) > max_bytes:
        raise RpaError(f"{what} decompresses to more than {max_bytes} bytes")
    if not decompressor.eof:
        if decompressor.unconsumed_tail:
            raise RpaError(f"{what} decompresses to more than {max_bytes} bytes")
        raise RpaError(f"{what} is a truncated zlib stream")

    return payload


def detect_format(data: bytes) -> tuple[str, int]:
    """Return ``(format, version)`` or raise :class:`RpaError`."""

    if data.startswith(RPA3_HEADER):
        return "rpa3", 3
    if data.startswith(RPA2_HEADER):
        return "rpa2", 2
    if data.startswith(RPA1_MAGIC):
        return "rpa1", 1

    head = data[:8]
    raise RpaError(
        f"unrecognised archive header {head!r} "
        f"(expected {RPA3_HEADER!r}, {RPA2_HEADER!r} or zlib magic)"
    )


def _parse_header(data: bytes, fmt: str) -> tuple[int, int | None]:
    if fmt == "rpa3":
        if len(data) < RPA3_HEADER_SIZE:
            raise RpaError("file is too short for an RPA-3.0 header")
        raw_offset = data[8:24]
        raw_key = data[25:33]
        if data[24:25] != b" ":
            raise RpaError("RPA-3.0 header is missing the space after the offset")
        try:
            index_offset = int(raw_offset, 16)
            key = int(raw_key, 16)
        except ValueError:
            raise RpaError(
                f"RPA-3.0 header has non-hex fields "
                f"(offset={raw_offset!r}, key={raw_key!r})"
            ) from None
        return index_offset, key

    if fmt == "rpa2":
        if len(data) < RPA2_HEADER_SIZE:
            raise RpaError("file is too short for an RPA-2.0 header")
        raw_offset = data[8:24]
        try:
            index_offset = int(raw_offset, 16)
        except ValueError:
            raise RpaError(
                f"RPA-2.0 header has a non-hex offset ({raw_offset!r})"
            ) from None
        return index_offset, None

    return 0, None


def is_safe_logical_path(name: str) -> bool:
    """Reject names that could escape a game root when joined to a directory."""

    if not name or "\x00" in name:
        return False
    if name.startswith(("/", "\\")):
        return False
    if len(name) >= 2 and name[1] == ":":
        return False
    if "\\" in name:
        return False

    for part in name.split("/"):
        if part in ("", ".", ".."):
            return False

    return True


def _coerce_segment(value: Any, key: int | None, name: str) -> RpaSegment:
    if isinstance(value, (Opaque, PickleObject)):
        raise RpaError(f"archive index entry {name!r} is not plain data")

    if not isinstance(value, (tuple, list)):
        raise RpaError(f"archive index entry {name!r} is not a tuple")

    if len(value) == 2:
        raw_offset, raw_length = value
        prefix = b""
    elif len(value) == 3:
        raw_offset, raw_length, raw_prefix = value
        if raw_prefix is None:
            prefix = b""
        elif isinstance(raw_prefix, (bytes, bytearray)):
            prefix = bytes(raw_prefix)
        elif isinstance(raw_prefix, str):
            prefix = raw_prefix.encode("latin-1")
        else:
            raise RpaError(f"archive index entry {name!r} has a non-bytes prefix")
    else:
        raise RpaError(
            f"archive index entry {name!r} has {len(value)} fields, expected 2 or 3"
        )

    if not isinstance(raw_offset, int) or not isinstance(raw_length, int):
        raise RpaError(f"archive index entry {name!r} has non-integer bounds")
    if isinstance(raw_offset, bool) or isinstance(raw_length, bool):
        raise RpaError(f"archive index entry {name!r} has boolean bounds")

    offset = raw_offset
    length = raw_length
    if key is not None:
        offset ^= key
        length ^= key

    if offset < 0 or length < 0:
        raise RpaError(f"archive index entry {name!r} has negative bounds")

    return RpaSegment(offset=offset, length=length, prefix=prefix)


def parse_archive(
    data: bytes,
    *,
    max_index_bytes: int = DEFAULT_MAX_INDEX_BYTES,
) -> RpaArchive:
    """Parse an archive header and index. No entry data is read."""

    fmt, version = detect_format(data)
    index_offset, key = _parse_header(data, fmt)

    if index_offset < 0 or index_offset >= len(data):
        raise RpaError(
            f"index offset {index_offset} is outside the file ({len(data)} bytes)"
        )

    index_blob = data[index_offset:]
    payload = _decompress(index_blob, max_bytes=max_index_bytes, what="archive index")

    try:
        plain = reconstruct_pickle(payload)
    except RpycError as exc:
        raise RpaError(f"archive index pickle: {exc}") from exc

    index = plain.value
    if not isinstance(index, dict):
        raise RpaError(
            f"archive index is a {type(index).__name__}, expected a dict"
        )

    warnings: list[str] = []
    segments: dict[str, tuple[RpaSegment, ...]] = {}

    for raw_name, raw_parts in index.items():
        if isinstance(raw_name, bytes):
            name = raw_name.decode("latin-1")
        elif isinstance(raw_name, str):
            name = raw_name
        else:
            raise RpaError(
                f"archive index has a non-string key of type "
                f"{type(raw_name).__name__}"
            )

        if not is_safe_logical_path(name):
            warnings.append(f"skipped unsafe logical path {name!r}")
            continue

        if isinstance(raw_parts, (tuple, list)) and raw_parts and all(
            isinstance(item, (tuple, list)) for item in raw_parts
        ):
            parts = [
                _coerce_segment(item, key, name) for item in raw_parts
            ]
        else:
            # A single (offset, length[, prefix]) stored without the outer list.
            parts = [_coerce_segment(raw_parts, key, name)]

        for part in parts:
            if part.offset + part.length > len(data):
                raise RpaError(
                    f"archive entry {name!r} range "
                    f"{part.offset}+{part.length} exceeds file size {len(data)}"
                )
            if part.offset < index_offset and part.offset + part.length > index_offset:
                warnings.append(
                    f"archive entry {name!r} overlaps the index at {index_offset}"
                )

        segments[name] = tuple(parts)

    return RpaArchive(
        format=fmt,
        version=version,
        size=len(data),
        index_offset=index_offset,
        key=key,
        segments=segments,
        warnings=tuple(warnings),
    )


def read_entry(
    data: bytes,
    archive: RpaArchive,
    logical_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_ENTRY_BYTES,
) -> bytes:
    """Return the bytes of one logical file, with all bounds re-checked."""

    parts = archive.segments.get(logical_path)
    if parts is None:
        raise KeyError(logical_path)

    total = sum(part.total_length for part in parts)
    if total > max_bytes:
        raise RpaError(
            f"archive entry {logical_path!r} is {total} bytes, "
            f"over the {max_bytes}-byte limit"
        )

    chunks: list[bytes] = []
    for part in parts:
        if part.offset + part.length > len(data):
            raise RpaError(
                f"archive entry {logical_path!r} range is outside the file"
            )
        if part.prefix:
            chunks.append(part.prefix)
        chunks.append(data[part.offset : part.offset + part.length])

    result = b"".join(chunks)
    if len(result) != total:
        raise RpaError(f"archive entry {logical_path!r} has an inconsistent length")
    return result


def entry_sha256(
    data: bytes,
    archive: RpaArchive,
    logical_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_ENTRY_BYTES,
) -> str:
    return hashlib.sha256(
        read_entry(data, archive, logical_path, max_bytes=max_bytes)
    ).hexdigest()
