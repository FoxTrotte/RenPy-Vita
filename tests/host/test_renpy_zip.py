"""Tests for tools/pack_renpy_zip.py.

The zip is what the console imports the upstream engine from, so the packer's
guarantees matter: only pure-Python files, the generated version module, and
byte-identical output across runs (otherwise every build looks changed).
"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.pack_renpy_zip import (
    DEFAULT_OVERLAY,
    EXPECTED_PYC_MAGIC,
    PINNED_COMMIT,
    PINNED_VERSION,
    PINNED_VERSION_NAME,
    PYC_WORKER,
    build_zip,
    emit_bytecode,
    module_name,
    verify_bytecode,
)

REAL_SOURCE = os.environ.get(
    "RENPYVITA_RENPY_SRC", str(Path(__file__).resolve().parents[3] / "build-cpython" / "renpy-src")
)
HOST_PY312 = os.environ.get(
    "RENPYVITA_PYTHON312",
    str(Path(__file__).resolve().parents[3] / "build-cpython" / "host-python" / "bin" / "python3.12"),
)
HAVE_PY312 = Path(HOST_PY312).is_file()

# Python sources in the shipped renpy.zip: 164 upstream modules, generated
# vc_version.py, the renpy/gl2/assimp.py and renpy/tfd.py overlays and 18
# modules from the uv.lock-pinned six/ecdsa wheels.
SHIPPED_SOURCES = 185

needs_py312 = unittest.skipUnless(
    HAVE_PY312, f"pinned host CPython 3.12 not present at {HOST_PY312}"
)


def make_tree(root: Path) -> None:
    (root / "renpy" / "compat").mkdir(parents=True)
    (root / "renpy" / "display").mkdir(parents=True)
    (root / "renpy" / "__pycache__").mkdir(parents=True)

    (root / "renpy" / "__init__.py").write_text("value = 1\n")
    (root / "renpy" / "ast.py").write_text("class Say: pass\n")
    (root / "renpy" / "compat" / "__init__.py").write_text("")
    (root / "renpy" / "compat" / "pickle.py").write_text("PROTOCOL = 5\n")
    (root / "renpy" / "display" / "core.py").write_text("x = 2\n")

    # Things that must never enter the zip.
    (root / "renpy" / "ast.pyx").write_text("# cython\n")
    (root / "renpy" / "ast.c").write_text("/* generated */\n")
    (root / "renpy" / "__pycache__" / "ast.cpython-312.pyc").write_bytes(b"\0")


class TestPackRenpyZip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "src"
        make_tree(self.source)

    def tearDown(self):
        self.tmp.cleanup()

    def test_contains_only_python_sources(self):
        out = self.root / "renpy.zip"
        build_zip(self.source, out)

        with zipfile.ZipFile(out) as archive:
            names = archive.namelist()

        self.assertEqual(
            names,
            [
                "renpy/__init__.py",
                "renpy/ast.py",
                "renpy/compat/__init__.py",
                "renpy/compat/pickle.py",
                "renpy/display/core.py",
                "renpy/vc_version.py",
            ],
        )
        self.assertFalse(any(n.endswith(".pyx") for n in names))
        self.assertFalse(any(n.endswith(".c") for n in names))
        self.assertFalse(any("__pycache__" in n for n in names))

    def test_generates_vc_version(self):
        out = self.root / "renpy.zip"
        build_zip(self.source, out)

        with zipfile.ZipFile(out) as archive:
            text = archive.read("renpy/vc_version.py").decode()

        namespace: dict[str, object] = {}
        exec(compile(text, "vc_version.py", "exec"), namespace)

        self.assertIs(namespace["official"], False)
        self.assertIs(namespace["nightly"], False)
        self.assertEqual(namespace["version_name"], PINNED_VERSION_NAME)
        self.assertEqual(namespace["version"], PINNED_VERSION)
        self.assertEqual(PINNED_VERSION, "8.5.3.26051504")
        self.assertEqual(len(PINNED_COMMIT), 40)

    def test_deterministic(self):
        first = self.root / "a.zip"
        second = self.root / "b.zip"
        build_zip(self.source, first)
        build_zip(self.source, second)

        self.assertEqual(first.read_bytes(), second.read_bytes())

        # Rebuilding over an existing file must not change it either.
        before = first.read_bytes()
        build_zip(self.source, first)
        self.assertEqual(first.read_bytes(), before)

    def test_entries_sorted_and_fixed_metadata(self):
        out = self.root / "renpy.zip"
        build_zip(self.source, out)

        with zipfile.ZipFile(out) as archive:
            infos = archive.infolist()

        self.assertEqual([i.filename for i in infos], sorted(i.filename for i in infos))
        for info in infos:
            self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
            self.assertEqual(info.external_attr >> 16, 0o644)
            self.assertEqual(info.create_system, 3)

    def test_missing_package_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            build_zip(self.root / "empty", self.root / "x.zip")

    def _overlay(self, rel, text="X = 1\n"):
        overlay = self.root / "overlay"
        path = overlay / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return overlay

    def test_overlay_adds_a_pyx_stand_in(self):
        (self.source / "renpy" / "native.pyx").write_text("# cython\n")
        overlay = self._overlay("renpy/native.py")
        out = self.root / "o.zip"
        sizes = build_zip(self.source, out, overlay=overlay)
        self.assertIn("renpy/native.py", sizes)

    def test_overlay_may_not_shadow_upstream_python(self):
        existing = next(p for p in (self.source / "renpy").rglob("*.py"))
        rel = existing.relative_to(self.source).as_posix()
        (existing.with_suffix(".pyx")).write_text("# cython\n")
        overlay = self._overlay(rel)
        with self.assertRaisesRegex(RuntimeError, "shadow"):
            build_zip(self.source, self.root / "s.zip", overlay=overlay)

    def test_overlay_without_upstream_pyx_is_refused(self):
        overlay = self._overlay("renpy/invented.py")
        with self.assertRaisesRegex(RuntimeError, "no upstream .pyx"):
            build_zip(self.source, self.root / "i.zip", overlay=overlay)

    def test_default_build_has_no_overlay_or_extras(self):
        out = self.root / "d.zip"
        sizes = build_zip(self.source, out)
        self.assertFalse([n for n in sizes if not n.startswith("renpy/")])


class TestBytecodeWorker(unittest.TestCase):
    """The 3.12 guard in tools/emit_pyc312.py, independent of the packer."""

    @needs_py312
    def test_archive_prefix_sets_co_filename(self):
        import marshal

        out = emit_bytecode([("json/x.py", b"A = 1\n")], HOST_PY312,
                            archive_prefix="app0:/python312.zip/")
        code = marshal.loads(out["json/x.pyc"][16:])
        self.assertEqual(code.co_filename, "app0:/python312.zip/json/x.py")

    @needs_py312
    def test_refuses_a_prefix_outside_app0(self):
        with self.assertRaises(RuntimeError):
            emit_bytecode([("x.py", b"A = 1\n")], HOST_PY312,
                          archive_prefix="/tmp/x.zip/")

    def test_refuses_a_non_312_interpreter(self):
        if sys.version_info[:2] == (3, 12):
            self.skipTest("this interpreter is 3.12; nothing to refuse")
        completed = subprocess.run(
            [sys.executable, str(PYC_WORKER)],
            input=struct.pack(">I", 0),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn(b"3.12", completed.stderr)

    def test_missing_interpreter_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "python3.12"
            with self.assertRaises(FileNotFoundError) as caught:
                emit_bytecode([("renpy/x.py", b"x = 1\n")], missing)
            self.assertIn("CPython 3.12", str(caught.exception))


@needs_py312
class TestBytecodeEntries(unittest.TestCase):
    """A built zip must contain usable 3.12 bytecode next to the source."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "src"
        make_tree(self.source)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, name="renpy.zip"):
        out = self.root / name
        build_zip(self.source, out, bytecode_python=HOST_PY312)
        return out

    def test_every_source_has_a_pyc(self):
        with zipfile.ZipFile(self.build()) as archive:
            names = archive.namelist()

        sources = [n for n in names if n.endswith(".py")]
        compiled = [n for n in names if n.endswith(".pyc")]
        self.assertEqual(len(sources), 6)
        self.assertEqual(compiled, [n + "c" for n in sources])
        # The generated version module is compiled too.
        self.assertIn("renpy/vc_version.pyc", compiled)

    def test_pyc_header_is_unchecked_hash_based(self):
        with zipfile.ZipFile(self.build()) as archive:
            payload = archive.read("renpy/ast.pyc")

        magic, flags = payload[:4], struct.unpack("<I", payload[4:8])[0]
        self.assertEqual(magic, EXPECTED_PYC_MAGIC)
        self.assertEqual(flags, 0b1, "must be hash-based and unchecked")
        self.assertGreater(len(payload), 16)

    def test_312_imports_the_pyc_and_not_the_source(self):
        out = self.build()
        script = (
            "import sys, zipimport\n"
            "print(zipimport.zipimporter(sys.argv[1]).get_filename('renpy'))\n"
            "print(zipimport.zipimporter(sys.argv[1] + '/renpy').get_filename('ast'))\n"
        )
        completed = subprocess.run(
            [HOST_PY312, "-c", script, str(out)],
            stdout=subprocess.PIPE,
            check=True,
            text=True,
        )
        lines = completed.stdout.split()
        self.assertTrue(lines[0].endswith("renpy/__init__.pyc"), lines)
        self.assertTrue(lines[1].endswith("renpy/ast.pyc"), lines)

    def test_hash_field_matches_the_source(self):
        out = self.build()
        script = (
            "import sys, zipimport, struct\n"
            "from importlib import _bootstrap_external as be\n"
            "z = zipimport.zipimporter(sys.argv[1])\n"
            "pyc = z.get_data('renpy/ast.pyc')\n"
            "src = z.get_data('renpy/ast.py')\n"
            "stored = pyc[8:16]\n"
            "print(stored == __import__('_imp').source_hash(be._RAW_MAGIC_NUMBER, src))\n"
        )
        completed = subprocess.run(
            [HOST_PY312, "-c", script, str(out)],
            stdout=subprocess.PIPE,
            check=True,
            text=True,
        )
        self.assertEqual(completed.stdout.strip(), "True")

    def test_pyc_loads_without_the_source_present(self):
        """The property the design relies on: no source check, no source needed."""

        full = self.build()
        stripped = self.root / "stripped.zip"
        with zipfile.ZipFile(full) as src, zipfile.ZipFile(
            stripped, "w", zipfile.ZIP_DEFLATED
        ) as dst:
            for info in src.infolist():
                if info.filename.endswith(".py"):
                    continue
                dst.writestr(info, src.read(info.filename))

        self.assertEqual(verify_bytecode(stripped, HOST_PY312, ["renpy/ast.py"]), 1)

    def test_verify_rejects_a_corrupt_pyc(self):
        good = self.build()
        broken = self.root / "broken.zip"
        with zipfile.ZipFile(good) as src, zipfile.ZipFile(
            broken, "w", zipfile.ZIP_DEFLATED
        ) as dst:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == "renpy/ast.pyc":
                    data = data[:12] + b"\xff" * (len(data) - 12)
                dst.writestr(info, data)

        with self.assertRaises(RuntimeError) as caught:
            verify_bytecode(broken, HOST_PY312, ["renpy/ast.py"])
        self.assertIn("renpy/ast", str(caught.exception))

    def test_deterministic_with_bytecode(self):
        first = self.build("a.zip")
        second = self.build("b.zip")
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_module_name_splits_package_and_leaf(self):
        self.assertEqual(module_name("renpy/__init__.py"), ("", "renpy"))
        self.assertEqual(module_name("renpy/ast.py"), ("renpy", "ast"))
        self.assertEqual(
            module_name("renpy/compat/pickle.py"), ("renpy/compat", "pickle")
        )
        self.assertEqual(
            module_name("renpy/compat/__init__.py"), ("renpy", "compat")
        )


@unittest.skipUnless(
    Path(REAL_SOURCE, "renpy", "__init__.py").is_file(),
    "pinned Ren'Py source tree not present",
)
class TestPackedRealTree(unittest.TestCase):
    """Checks against the actual pinned tree when it is available."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.zip_path = Path(cls.tmp.name) / "renpy.zip"
        build_zip(REAL_SOURCE, cls.zip_path)
        cls.names = set(zipfile.ZipFile(cls.zip_path).namelist())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_import_chain_is_present(self):
        # The exact files the device import chain touches.
        for name in (
            "renpy/__init__.py",
            "renpy/object.py",
            "renpy/parameter.py",
            "renpy/ast.py",
            "renpy/compat/pickle.py",
            "renpy/vc_version.py",
        ):
            self.assertIn(name, self.names)

    def test_no_compiled_sources(self):
        self.assertFalse(
            [n for n in self.names if n.endswith((".pyx", ".c", ".so"))]
        )
        self.assertFalse([n for n in self.names if "__pycache__" in n])

    def test_size_is_reasonable(self):
        # Guard against accidentally packing data files or the whole repo.
        size = self.zip_path.stat().st_size
        self.assertGreater(size, 100_000)
        self.assertLess(size, 8 * 1024 * 1024)


@unittest.skipUnless(
    Path(REAL_SOURCE, "renpy", "__init__.py").is_file() and HAVE_PY312,
    "pinned Ren'Py source tree or host CPython 3.12 not present",
)
class TestPackedRealTreeBytecode(unittest.TestCase):
    """The archive that ships in the VPK: every module compiled, all verified."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.zip_path = Path(cls.tmp.name) / "renpy.zip"
        # Exactly what tools/pack_renpy_zip.py ships: upstream tree, the
        # Vita overlay, the uv.lock-pinned wheels and the stdlib stand-ins.
        cls.sizes = build_zip(
            REAL_SOURCE,
            cls.zip_path,
            bytecode_python=HOST_PY312,
            overlay=DEFAULT_OVERLAY,
            extras=True,
        )
        cls.names = set(cls.sizes)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_module_has_bytecode(self):
        sources = {n for n in self.names if n.endswith(".py")}
        compiled = {n for n in self.names if n.endswith(".pyc")}
        self.assertEqual(compiled, {n + "c" for n in sources})
        self.assertEqual(len(sources), SHIPPED_SOURCES)
        self.assertEqual(len(compiled), SHIPPED_SOURCES)

    def test_ships_startup_dependencies(self):
        for name in ("six.py", "ecdsa/keys.py",
                     "renpy/gl2/assimp.py", "renpy/tfd.py", "renpy/vc_version.py"):
            self.assertIn(name, self.names)
        self.assertFalse([n for n in self.names if "/test_" in n],
                         "wheel unit tests must not ship")

    def test_312_loads_every_compiled_entry(self):
        # get_code() runs zipimport's real search and unmarshal path without
        # executing the modules (which need the Vita-only Cython submodules).
        checked = verify_bytecode(
            self.zip_path, HOST_PY312, sorted(n for n in self.names if n.endswith(".py"))
        )
        self.assertEqual(checked, SHIPPED_SOURCES)

    def test_archive_size_is_acceptable_for_the_vpk(self):
        size = self.zip_path.stat().st_size
        self.assertLess(size, 4 * 1024 * 1024, "pyc zip should stay a few MiB")


if __name__ == "__main__":
    unittest.main()
