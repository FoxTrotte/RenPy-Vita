"""Tests for runtime/python/renpy_check.py, the device's whitelisted unpickler.

The device reads this file as data and executes it in a private namespace
(runtime/python/pyhost.c). Testing the same source here means the security
behaviour is verified before it ever reaches hardware.

The real ``renpy`` package is not importable on the host test machine, so a
stand-in package with ``Say``/``Menu`` classes is installed for the duration
of each test. That is enough: what matters is that the unpickler resolves
only names the allowlist permits and refuses everything else.
"""

from __future__ import annotations

import importlib.util
import os
import pickle
import sys
import tempfile
import types
import unittest
from pathlib import Path

from fixtures import make_script_payload_with_classes, make_system_call_payload

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CHECK_SCRIPT = ROOT / "runtime" / "python" / "renpy_check.py"


def load_check_module():
    spec = importlib.util.spec_from_file_location(
        "renpy_check_under_test", CHECK_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_fake_ast():
    """A minimal renpy.ast with picklable Say/Menu classes."""

    package = types.ModuleType("renpy")
    package.__path__ = []
    module = types.ModuleType("renpy.ast")

    class Say:
        pass

    class Menu:
        pass

    for cls in (Say, Menu):
        cls.__module__ = "renpy.ast"
        cls.__qualname__ = cls.__name__

    module.Say = Say
    module.Menu = Menu
    package.ast = module
    return package, module


class TestRestrictedUnpickler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.check = load_check_module()

    def setUp(self):
        self._saved = {
            name: sys.modules.get(name) for name in ("renpy", "renpy.ast", "renpyevil")
        }
        self.tmp = tempfile.TemporaryDirectory()
        self.install_fake()

    def tearDown(self):
        for name, module in self._saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        self.tmp.cleanup()

    def install_fake(self):
        """Install the stand-in renpy package.

        Must run *after* building a fixture: fixtures.make_script_payload_*
        temporarily inserts and then removes its own stub ``renpy`` modules,
        so installing first would be undone.
        """

        package, module = make_fake_ast()
        sys.modules["renpy"] = package
        sys.modules["renpy.ast"] = module

        evil = types.ModuleType("renpyevil")

        class Payload:
            pass

        Payload.__module__ = "renpyevil"
        Payload.__qualname__ = "Payload"
        evil.Payload = Payload
        sys.modules["renpyevil"] = evil

    def payload(self, classes=("renpy.ast.Say", "renpy.ast.Menu"), *, version=5003000):
        data = make_script_payload_with_classes(classes, version=version)
        self.install_fake()
        return data

    def hostile(self):
        return make_system_call_payload(str(Path(self.tmp.name) / "pwned"))

    # -- the fixture path -------------------------------------------------

    def test_valid_payload_loads_engine_classes(self):
        result = self.check.run(self.payload(), self.hostile())

        self.assertTrue(result["ast_ok"], result)
        self.assertEqual(result["ast_version"], 5003000)
        self.assertEqual(result["ast_types"], "Say,Menu")
        self.assertEqual(result["error"], "")
        self.assertTrue(result["hostile_rejected"])

    def test_hostile_payload_is_refused_without_side_effect(self):
        target = Path(self.tmp.name) / "pwned"
        result = self.check.run(self.payload(), self.hostile())

        self.assertTrue(result["hostile_rejected"])
        self.assertFalse(target.exists(), "blocked pickle must not run os.system")

    def test_version_mismatch_is_reported_not_raised(self):
        result = self.check.run(self.payload(version=5002999), self.hostile())

        self.assertFalse(result["ast_ok"])
        self.assertEqual(result["ast_version"], 5002999)
        self.assertEqual(result["error"], "")

    def test_unknown_engine_name_sets_error(self):
        result = self.check.run(self.payload(("renpy.ast.DoesNotExist",)), self.hostile())

        self.assertFalse(result["ast_ok"])
        self.assertIn("AttributeError", result["error"])

    # -- allowlist boundaries ---------------------------------------------

    def test_renpy_prefix_is_allowed(self):
        self.assertIs(self.check._load(pickle.dumps(sys.modules["renpy.ast"].Say)),
                      sys.modules["renpy.ast"].Say)

    def test_inert_builtin_constructors_are_allowed(self):
        self.assertIs(self.check._load(pickle.dumps(list)), list)
        self.assertIs(self.check._load(pickle.dumps(dict)), dict)

    def test_dangerous_builtins_are_blocked(self):
        for name in (eval, exec, compile, open, __import__, getattr, setattr):
            with self.subTest(name=name):
                with self.assertRaises(pickle.UnpicklingError):
                    self.check._load(pickle.dumps(name))

    def test_os_system_is_blocked(self):
        with self.assertRaises(pickle.UnpicklingError):
            self.check._load(pickle.dumps(os.system))

    def test_prefix_spoof_is_blocked(self):
        # "renpyevil" must not match the "renpy" prefix rule.
        with self.assertRaises(pickle.UnpicklingError):
            self.check._load(pickle.dumps(sys.modules["renpyevil"].Payload))

    def test_blocked_global_names_the_offender(self):
        # os.system is posix.system underneath, so accept either spelling;
        # the point is that the message names the blocked target.
        with self.assertRaises(pickle.UnpicklingError) as caught:
            self.check._load(pickle.dumps(os.system))
        message = str(caught.exception)
        self.assertIn("blocked global", message)
        self.assertIn("system", message)

    def test_third_party_module_is_blocked(self):
        with self.assertRaises(pickle.UnpicklingError):
            self.check._load(pickle.dumps(unittest.TestCase))


class TestScriptLoaderSourceGuards(unittest.TestCase):
    """Guards for the phase-12 loader in renpy_check.py.

    These are properties that a device run would catch only after a full
    rebuild/install cycle, and that a well-meaning refactor could silently
    undo.
    """

    @classmethod
    def setUpClass(cls):
        cls.source = CHECK_SCRIPT.read_text()

    def test_object_is_imported_before_ast(self):
        # renpy/parameter.py subclasses renpy.object.Object at module level and
        # renpy/ast.py imports parameter, so ast-first fails with
        # "module 'renpy' has no attribute 'object'" (TEST_REPORT 7z).
        body = self.source[self.source.index("def run_script"):]
        self.assertLess(body.index("import renpy.object"),
                        body.index("import renpy.ast"))

    def test_script_slot_uses_upstream_reader(self):
        body = self.source[self.source.index("def _read_script_slot"):]
        self.assertIn("renpy.script.Script.read_rpyc_data(None", body)

    def test_script_payload_uses_upstream_unpickler_plus_whitelist(self):
        body = self.source[self.source.index("def _load_script"):]
        self.assertIn("from renpy.compat.pickle import Unpickler", body)
        self.assertIn("if not _is_allowed(module, name):", body)

    def test_no_unrestricted_loads_on_script_data(self):
        # pickle.loads / upstream loads() would resolve any global.
        body = self.source[self.source.index("def run_script"):]
        for forbidden in ("pickle.loads", "pickle.load(", "renpy.compat.pickle.loads"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)


if __name__ == "__main__":
    unittest.main()


REAL_SHADERS = Path(
    os.environ.get("RENPYVITA_RENPY_SRC", str(Path(__file__).resolve().parents[3] / "build-cpython" / "renpy-src")),
    "renpy", "common", "_shaders.rpym",
)


class TestShaderModuleSource(unittest.TestCase):
    """Phase 15 runs the `init python:` block of upstream _shaders.rpym."""

    def setUp(self):
        self.check = load_check_module()

    def test_synthetic_block_uses_first_statement_indent(self):
        text = (
            "﻿# header\n"
            "init python:\n"
            "\n"
            "    x = '''\n"
            "   shallower line inside a string\n"
            "    '''\n"
            "    y = 2\n"
            "\n"
            "init python hide:\n"
            "    z = 3\n"
        )
        ns = {}
        exec(compile(self.check._shader_module_source(text), "t", "exec"), ns)
        self.assertEqual(ns["y"], 2)
        self.assertNotIn("z", ns)

    @unittest.skipUnless(REAL_SHADERS.is_file(), "pinned Ren'Py source not present")
    def test_real_shaders_register_every_part(self):
        code = self.check._shader_module_source(REAL_SHADERS.read_text("utf-8"))
        registered = []
        fake_renpy = types.SimpleNamespace(
            register_shader=lambda name, **kw: registered.append(name))
        exec(compile(code, "_shaders.rpym", "exec"), {"renpy": fake_renpy})
        self.assertEqual(len(registered), 11)
        for parts in self.check.GL_BRIDGE_SHADER_SETS:
            for part in parts:
                self.assertIn(part, registered)
