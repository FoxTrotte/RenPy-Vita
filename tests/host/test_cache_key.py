"""Deterministic cache-key and manifest tests."""

from __future__ import annotations

import unittest

from tools.asset_prep.cache import (
    SCHEMA_VERSION,
    build_manifest,
    make_cache_key,
    manifest_entry,
)
from tools.asset_prep.image_meta import ImageInfo

DIGEST = "a" * 64


def sample_info() -> ImageInfo:
    return ImageInfo(
        format="png",
        width=64,
        height=32,
        bit_depth=8,
        has_alpha=True,
        is_animated=False,
        frame_count=1,
        decoded_rgba_bytes=64 * 32 * 4,
    )


class CacheKeyTests(unittest.TestCase):
    def test_key_is_deterministic(self) -> None:
        kwargs = dict(
            source_sha256=DIGEST,
            logical_path="images/hero.png",
            info=sample_info(),
            profile="compatibility",
        )
        self.assertEqual(make_cache_key(**kwargs), make_cache_key(**kwargs))

    def test_profile_changes_key(self) -> None:
        base = dict(source_sha256=DIGEST, logical_path="a.png", info=sample_info())
        self.assertNotEqual(
            make_cache_key(profile="compatibility", **base),
            make_cache_key(profile="storage-saver", **base),
        )

    def test_source_hash_changes_key(self) -> None:
        base = dict(logical_path="a.png", info=sample_info(), profile="compatibility")
        self.assertNotEqual(
            make_cache_key(source_sha256="a" * 64, **base),
            make_cache_key(source_sha256="b" * 64, **base),
        )

    def test_metadata_changes_key(self) -> None:
        base = dict(
            source_sha256=DIGEST,
            logical_path="a.png",
            profile="compatibility",
        )
        changed = ImageInfo(
            format="png",
            width=65,
            height=32,
            bit_depth=8,
            has_alpha=True,
            is_animated=False,
            frame_count=1,
            decoded_rgba_bytes=65 * 32 * 4,
        )
        self.assertNotEqual(
            make_cache_key(info=sample_info(), **base),
            make_cache_key(info=changed, **base),
        )

    def test_rejects_invalid_digest(self) -> None:
        with self.assertRaises(ValueError):
            make_cache_key(
                source_sha256="short",
                logical_path="a.png",
                info=sample_info(),
                profile="compatibility",
            )

    def test_rejects_path_traversal(self) -> None:
        for bad in ("../escape.png", "/absolute.png"):
            with self.assertRaises(ValueError):
                make_cache_key(
                    source_sha256=DIGEST,
                    logical_path=bad,
                    info=sample_info(),
                    profile="compatibility",
                )


class ManifestTests(unittest.TestCase):
    def test_entry_records_inventory_only_action(self) -> None:
        entry = manifest_entry(
            logical_path="images/hero.png",
            source_path="game/images/hero.png",
            source_size=1234,
            source_sha256=DIGEST,
            info=sample_info(),
            profile="compatibility",
        )
        self.assertEqual(entry["action"], "preserve")
        self.assertIn("no conversion", entry["reason"])
        self.assertEqual(entry["metadata"]["total_decoded_rgba_bytes"], 64 * 32 * 4)

    def test_manifest_is_sorted_and_totals(self) -> None:
        entries = [
            manifest_entry(
                logical_path="b.png",
                source_path="b.png",
                source_size=10,
                source_sha256=DIGEST,
                info=sample_info(),
                profile="compatibility",
            ),
            manifest_entry(
                logical_path="a.png",
                source_path="a.png",
                source_size=20,
                source_sha256=DIGEST,
                info=sample_info(),
                profile="compatibility",
            ),
        ]
        manifest = build_manifest(
            game_root="/game",
            scan_root="/game/game",
            profile="compatibility",
            entries=entries,
        )
        self.assertEqual(manifest["schema"], SCHEMA_VERSION)
        self.assertEqual(manifest["entry_count"], 2)
        self.assertEqual(manifest["total_source_bytes"], 30)
        self.assertEqual(
            [entry["logical_path"] for entry in manifest["entries"]],
            ["a.png", "b.png"],
        )


if __name__ == "__main__":
    unittest.main()
