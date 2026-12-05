"""Tests for tests/device/make_stdlib_zip.py.

The Vita probes bundle a pure-Python stdlib zip. These tests pin the
exclusion rules so a future edit cannot accidentally ship test suites,
shared objects or host config data on the device.
"""

import importlib.util
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "device" / "make_stdlib_zip.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("make_stdlib_zip", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StdlibZipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_tool()

    def make_tree(self, root):
        files = {
            "encodings/__init__.py": b"",
            "encodings/utf_8.py": b"",
            "collections/__init__.py": b"",
            "os.py": b"",
            "site.py": b"",
            "test/test_os.py": b"",
            "tkinter/__init__.py": b"",
            "idlelib/idle.py": b"",
            "lib2to3/fix.py": b"",
            "ensurepip/__init__.py": b"",
            "venv/__init__.py": b"",
            "site-packages/thing.py": b"",
            "lib-dynload/_struct.cpython-312.so": b"",
            "__pycache__/os.cpython-312.pyc": b"",
            "config-3.12-x86_64-linux-gnu/Makefile": b"",
            "_sysconfigdata__linux_x86_64-linux-gnu.py": b"",
            "subdir/__pycache__/x.pyc": b"",
            "subdir/mod.py": b"",
        }
        for rel, data in files.items():
            full = os.path.join(root, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(data)
        return files

    def test_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "lib")
            os.makedirs(src)
            self.make_tree(src)

            out = os.path.join(tmp, "out.zip")
            rc = self.tool.main([src, out])
            self.assertEqual(rc, 0)

            with zipfile.ZipFile(out) as z:
                names = set(z.namelist())

        for keep in (
            "encodings/__init__.py",
            "encodings/utf_8.py",
            "collections/__init__.py",
            "os.py",
            "site.py",
            "subdir/mod.py",
            "_sysconfigdata__linux_x86_64-linux-gnu.py",
        ):
            self.assertIn(keep, names)

        for dropped in (
            "test/test_os.py",
            "tkinter/__init__.py",
            "idlelib/idle.py",
            "lib2to3/fix.py",
            "ensurepip/__init__.py",
            "venv/__init__.py",
            "site-packages/thing.py",
            "lib-dynload/_struct.cpython-312.so",
            "__pycache__/os.cpython-312.pyc",
            "config-3.12-x86_64-linux-gnu/Makefile",
            "subdir/__pycache__/x.pyc",
        ):
            self.assertNotIn(dropped, names)

    def test_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "lib")
            os.makedirs(src)
            self.make_tree(src)

            a = os.path.join(tmp, "a.zip")
            b = os.path.join(tmp, "b.zip")
            self.tool.main([src, a])
            self.tool.main([src, b])

            with open(a, "rb") as fa, open(b, "rb") as fb:
                self.assertEqual(fa.read(), fb.read())


if __name__ == "__main__":
    unittest.main()
