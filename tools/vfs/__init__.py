"""Read-only virtual game filesystem (loose files plus .rpa archives)."""

from .provider import (
    DEFAULT_MAX_ARCHIVE_BYTES,
    DEFAULT_MAX_ARCHIVES,
    DEFAULT_MAX_ENTRY_BYTES,
    GameFilesystem,
    VfsEntry,
    VfsError,
    nfc_lower,
    normalize_logical_path,
)

__all__ = [
    "DEFAULT_MAX_ARCHIVE_BYTES",
    "DEFAULT_MAX_ARCHIVES",
    "DEFAULT_MAX_ENTRY_BYTES",
    "GameFilesystem",
    "VfsEntry",
    "VfsError",
    "nfc_lower",
    "normalize_logical_path",
]
