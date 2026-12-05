"""Tests for tools/stage_engine_data.py (compiled-script completeness)."""

import tempfile
import unittest
from pathlib import Path

from tools.stage_engine_data import check_compiled, compiled_name


class TestCompiledNames(unittest.TestCase):
    def test_names(self):
        self.assertEqual(compiled_name(Path("a/00x.rpy")).name, "00x.rpyc")
        self.assertEqual(compiled_name(Path("a/_shaders.rpym")).name, "_shaders.rpymc")
        self.assertEqual(compiled_name(Path("a/00db_ren.py")).name, "00db.rpyc")
        self.assertIsNone(compiled_name(Path("a/font.ttf")))

    def test_missing_compiled_files_are_reported(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "sub").mkdir()
            for name in ("a.rpy", "a.rpyc", "m.rpym", "sub/b_ren.py", "x.ttf"):
                (root / name).write_text("x")
            self.assertEqual(check_compiled(root), ["m.rpym", "sub/b_ren.py"])
            (root / "m.rpymc").write_text("x")
            (root / "sub" / "b.rpyc").write_text("x")
            self.assertEqual(check_compiled(root), [])


if __name__ == "__main__":
    unittest.main()
