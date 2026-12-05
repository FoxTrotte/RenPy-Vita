"""Read-only Ren'Py archive (.rpa) support.

See :mod:`tools.rpa.archive` for the format and safety rules.
"""

from .archive import (
    RPA1_MAGIC,
    RPA2_HEADER,
    RPA3_HEADER,
    RpaArchive,
    RpaError,
    RpaSegment,
    detect_format,
    entry_sha256,
    is_safe_logical_path,
    parse_archive,
    read_entry,
)

__all__ = [
    "RPA1_MAGIC",
    "RPA2_HEADER",
    "RPA3_HEADER",
    "RpaArchive",
    "RpaError",
    "RpaSegment",
    "detect_format",
    "entry_sha256",
    "is_safe_logical_path",
    "parse_archive",
    "read_entry",
]
