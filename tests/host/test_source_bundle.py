"""Host tests for tools/make_source_bundle.py's VITABUILD reader (D-075)."""

import importlib.util
import os
import unittest

_TOOL = os.path.join(os.path.dirname(__file__), "..", "..", "tools",
                     "make_source_bundle.py")
_spec = importlib.util.spec_from_file_location("make_source_bundle", _TOOL)
msb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(msb)


class ParseVitabuildTest(unittest.TestCase):
    def test_variables_and_arrays(self):
        meta = msb.parse_vitabuild(
            'pkgname=zlib\npkgver=1.3.2\npkgrel=2\n'
            'source=("https://example.org/v$pkgver/$pkgname-${pkgver}.tar.xz" "zlib-no-pic.diff")\n'
            "sha256sums=('aa' 'bb')\n"
            'build() {\n  make\n}\n')
        self.assertEqual((meta["pkgname"], meta["pkgver"], meta["pkgrel"]),
                         ("zlib", "1.3.2", "2"))
        self.assertEqual(meta["source"], [
            "https://example.org/v1.3.2/zlib-1.3.2.tar.xz", "zlib-no-pic.diff"])
        self.assertEqual(meta["sha256sums"], ["aa", "bb"])

    def test_multiline_arrays(self):
        meta = msb.parse_vitabuild(
            'pkgname=sdl2_image\npkgver=2.8.12\npkgrel=1\n'
            'source=(\n    "https://example.org/SDL2_image-${pkgver}.tar.gz"\n'
            '    "pkg-config-fix.patch"\n)\n'
            'sha256sums=(\n    "11"\n    "22"\n)\n')
        self.assertEqual(len(meta["source"]), 2)
        self.assertEqual(meta["sha256sums"], ["11", "22"])

    def test_unknown_variable_is_refused(self):
        with self.assertRaises(ValueError):
            msb.parse_vitabuild('pkgname=a\npkgver=1\npkgrel=1\n'
                                'source=("https://example.org/$_commit.tar.gz")\n')


if __name__ == "__main__":
    unittest.main()
