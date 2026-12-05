"""Regression guards for the embedded-interpreter configuration.

These are *source-level* checks plus a demonstration of the platform trap that
caused the first phase-11 device run to fail (docs/TEST_REPORT.md 7y). They do
not run the Vita binary; they exist so the fix cannot be silently undone.

The trap
    ``site.py`` ends with ``if not sys.flags.no_site: main()``, and ``main()``
    calls ``removeduppaths()``, which makes every ``sys.path`` entry absolute
    through ``os.path.abspath()``. ``posixpath.isabs("app0:/renpy.zip")`` is
    False, so the entry becomes ``"/app0:/renpy.zip"`` - a path the Vita cannot
    open. ``encodings`` is imported before ``site.main()`` runs, so interpreter
    initialisation still succeeds and the damage only shows up at the first
    real import.
"""

from __future__ import annotations

import codecs
import os
import posixpath
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PYHOST_C = ROOT / "runtime" / "python" / "pyhost.c"

DEVICE_PATHS = ("app0:/python312.zip", "app0:/renpy.zip")


class TestDevicePathsAreNotPosixAbsolute(unittest.TestCase):
    """The property that makes site.main() destructive on the device."""

    def test_device_paths_are_not_absolute(self):
        for path in DEVICE_PATHS:
            with self.subTest(path=path):
                self.assertFalse(posixpath.isabs(path))

    def test_abspath_rewrites_device_paths(self):
        previous = os.getcwd()
        try:
            os.chdir("/")
            for path in DEVICE_PATHS:
                with self.subTest(path=path):
                    rewritten = posixpath.abspath(path)
                    self.assertNotEqual(rewritten, path)
                    self.assertEqual(rewritten, "/" + path)
        finally:
            os.chdir(previous)

    def test_site_makepath_rewrites_device_paths(self):
        """Reproduce site.makepath() on our entries.

        site.makepath() is ``abspath(join(*paths))`` with OSError swallowed,
        so this is the exact transformation the device applied.
        """

        def makepath(*paths):
            joined = os.path.join(*paths)
            try:
                return os.path.abspath(joined)
            except OSError:
                return joined

        previous = os.getcwd()
        try:
            os.chdir("/")
            for path in DEVICE_PATHS:
                with self.subTest(path=path):
                    self.assertEqual(makepath(path), "/" + path)
        finally:
            os.chdir(previous)


class TestPyhostConfiguration(unittest.TestCase):
    """Source guards for runtime/python/pyhost.c."""

    @classmethod
    def setUpClass(cls):
        cls.source = PYHOST_C.read_text()

    def test_site_import_is_disabled(self):
        # -S is what stops site.main() from rewriting sys.path.
        self.assertIn("config.site_import = 0;", self.source)

    def test_sys_path_is_reasserted_after_initialisation(self):
        init = self.source.index("Py_InitializeFromConfig")
        reassert = self.source.index("pyhost_apply_sys_path(search_paths")
        self.assertLess(init, reassert, "sys.path must be re-asserted after init")

    def test_importer_cache_is_cleared(self):
        # A stale importer for another spelling of the path would hide a fix.
        self.assertIn('PySys_GetObject("path_importer_cache")', self.source)
        self.assertIn("PyDict_Clear(cache)", self.source)

    def test_error_logger_does_not_import_traceback(self):
        # The first failing run lost its traceback because importing
        # `traceback` was failing for the same reason as the error itself.
        self.assertNotIn('PyImport_ImportModule("traceback")', self.source)
        self.assertIn("pyhost_log_traceback", self.source)

    def test_environment_is_logged(self):
        # sys.path, no_site, cwd, stat and zipimporter results.
        for marker in ("sys.path=", "no_site=", "cwd=", "zipimporter %s entries="):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.source)

    def test_bytecode_use_is_observable(self):
        # A .pyc that zipimport ignores would still "work", just slowly. The
        # only proof is __file__, so it has to be in the log.
        self.assertIn("renpy.__file__=%s", self.source)
        self.assertIn("imported renpy.pydict in %.2f s", self.source)

    def test_phase_12_uses_upstream_script_loader(self):
        # Phase 12 must call the Python entry point, not re-parse containers
        # in C: the whole point is upstream's own loader accepting the file.
        self.assertIn("pyhost_script_selftest(", self.source)
        self.assertIn('PyDict_GetItemString(globals, "run_script")', self.source)
        self.assertIn("renpy_check.run_script", self.source)

    def test_check_script_is_never_imported(self):
        # app0:/renpy_check.py is data executed in __main__. Putting it on
        # sys.path (or importing it) would let game code import it.
        self.assertNotIn('PyImport_ImportModule("renpy_check")', self.source)
        self.assertIn("PyRun_String(script, Py_file_input", self.source)


class TestEmbeddedEnvironmentScript(unittest.TestCase):
    """The diagnostic snippet is C string literals; compile it on the host.

    A syntax error in that snippet would cost a full device run to discover.
    """

    @classmethod
    def setUpClass(cls):
        source = PYHOST_C.read_text()
        start = source.index("static const char k_script[] =")
        end = source.index(";", source.index("zipimporter %s entries=", start))
        block = source[start:end]
        parts = re.findall(r'"((?:[^"\\]|\\.)*)"', block)
        cls.code = "".join(
            codecs.decode(part, "unicode_escape") for part in parts
        )

    def test_snippet_compiles(self):
        compile(self.code, "<pyhost environment script>", "exec")

    def test_snippet_produces_diagnostics(self):
        namespace: dict[str, object] = {}
        exec(compile(self.code, "<pyhost environment script>", "exec"), namespace)

        diag = namespace["_diag"]
        self.assertIsInstance(diag, list)
        self.assertTrue(any(line.startswith("sys.path=") for line in diag))
        self.assertTrue(any(line.startswith("sys.flags.no_site=") for line in diag))
        self.assertTrue(any("zipimporter" in line for line in diag))


if __name__ == "__main__":
    unittest.main()
