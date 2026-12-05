"""Tests for the non-executing pickle object-graph reconstruction.

These tests build real pickles with ``pickle.dumps`` and then rebuild them with
``reconstruct_pickle``. The classes involved raise from ``__init__`` and
``__setstate__``, so any execution would fail loudly.
"""

from __future__ import annotations

import contextlib
import io
import pickle
import sys
import tempfile
import types
import unittest
from pathlib import Path

from fixtures import make_rpyc
from tools.rpyc import (
    PickleObject,
    format_tree,
    reconstruct_pickle,
    scan_pickle,
)
from tools.rpyc.__main__ import main as rpyc_main


def _factory(value: str) -> dict:
    return {"value": value}


class Reduced:
    def __reduce__(self):
        return (_factory, ("payload",))


def _fake_renpy_ast():
    """Register a throwaway ``renpy.ast`` module for pickling classes."""

    package = types.ModuleType("renpy")
    package.__path__ = []
    module = types.ModuleType("renpy.ast")
    package.ast = module

    class Say:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("Say.__init__ must never run")

        def __setstate__(self, state):
            raise RuntimeError("Say.__setstate__ must never run")

    class Mapping(dict):
        pass

    Say.__module__ = "renpy.ast"
    Say.__qualname__ = "Say"
    Mapping.__module__ = "renpy.ast"
    Mapping.__qualname__ = "Mapping"
    module.Say = Say
    module.Mapping = Mapping

    sys.modules["renpy"] = package
    sys.modules["renpy.ast"] = module
    return module


class ReconstructTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = _fake_renpy_ast()

    def tearDown(self) -> None:
        sys.modules.pop("renpy.ast", None)
        sys.modules.pop("renpy", None)

    def _say(self, **fields):
        node = object.__new__(self.module.Say)
        node.__dict__.update(fields)
        return node

    def test_newobj_and_build_are_reconstructed(self) -> None:
        node = self._say(what="Hello", who="narrator")
        plain = reconstruct_pickle(pickle.dumps(({}, [node]), protocol=5))

        data, statements = plain.value
        self.assertEqual(data, {})
        rebuilt = statements[0]

        self.assertIsInstance(rebuilt, PickleObject)
        self.assertEqual(rebuilt.qualified_name, "renpy.ast.Say")
        self.assertEqual(
            rebuilt.state,
            {"what": "Hello", "who": "narrator"},
        )
        self.assertIn("renpy.ast.Say", plain.globals)

    def test_reduce_is_reconstructed_without_calling_it(self) -> None:
        plain = reconstruct_pickle(pickle.dumps(Reduced(), protocol=5))

        self.assertIsInstance(plain.value, PickleObject)
        self.assertEqual(plain.value.name, "_factory")
        self.assertEqual(plain.value.args, ("payload",))

    def test_init_and_setstate_are_never_called(self) -> None:
        # Both methods raise. Reaching this assertion at all proves neither ran.
        node = self._say(what="Safe")
        rebuilt = reconstruct_pickle(pickle.dumps(node, protocol=5)).value

        self.assertEqual(rebuilt.state["what"], "Safe")

    def test_cycles_are_preserved(self) -> None:
        node = self._say(what="Loop")
        node.self = node
        rebuilt = reconstruct_pickle(pickle.dumps(node, protocol=5)).value

        self.assertIsInstance(rebuilt, PickleObject)
        self.assertIs(rebuilt.state["self"], rebuilt)

    def test_self_referential_list_terminates(self) -> None:
        values: list = []
        values.append(values)

        rebuilt = reconstruct_pickle(pickle.dumps(values, protocol=5)).value

        self.assertIs(rebuilt[0], rebuilt)

    def test_mapping_items_are_kept(self) -> None:
        mapping = self.module.Mapping()
        mapping["alpha"] = 1
        mapping["beta"] = 2

        rebuilt = reconstruct_pickle(pickle.dumps(mapping, protocol=5)).value

        self.assertIsInstance(rebuilt, PickleObject)
        self.assertEqual(
            sorted(rebuilt.dictitems),
            [("alpha", 1), ("beta", 2)],
        )

    def test_protocol_two_objects_reconstruct(self) -> None:
        node = self._say(what="Older")
        rebuilt = reconstruct_pickle(pickle.dumps(node, protocol=2)).value

        self.assertEqual(rebuilt.qualified_name, "renpy.ast.Say")
        self.assertEqual(rebuilt.state["what"], "Older")

    def test_scan_pickle_still_reads_script_metadata(self) -> None:
        data = {"version": 5003000, "key": "unlocked"}
        node = self._say(what="Hi")

        info = scan_pickle(pickle.dumps((data, [node]), protocol=5))

        self.assertTrue(info.is_script_tuple)
        self.assertEqual(info.version, 5003000)
        self.assertEqual(info.key, "unlocked")
        self.assertIn("renpy.ast.Say", info.globals)


class TreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = _fake_renpy_ast()

    def tearDown(self) -> None:
        sys.modules.pop("renpy.ast", None)
        sys.modules.pop("renpy", None)

    def test_tree_shows_class_and_scalar_fields(self) -> None:
        node = object.__new__(self.module.Say)
        node.what = "Hello"
        node.who = "narrator"
        rebuilt = reconstruct_pickle(pickle.dumps([node], protocol=5)).value

        lines = format_tree(rebuilt)

        self.assertEqual(lines[0], "[1]")
        self.assertTrue(any(line.strip() == "renpy.ast.Say" for line in lines), lines)
        self.assertTrue(any("what='Hello'" in line for line in lines), lines)

    def test_tree_detects_cycles(self) -> None:
        values: list = []
        values.append(values)
        rebuilt = reconstruct_pickle(pickle.dumps(values, protocol=5)).value

        lines = format_tree(rebuilt)

        self.assertTrue(any("<cycle>" in line for line in lines), lines)

    def test_tree_respects_depth_limit(self) -> None:
        nested: list = []
        current = nested
        for _ in range(10):
            child: list = []
            current.append(child)
            current = child

        rebuilt = reconstruct_pickle(pickle.dumps(nested, protocol=5)).value
        lines = format_tree(rebuilt, max_depth=2)

        self.assertTrue(any("..." in line for line in lines), lines)


class TreeCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = _fake_renpy_ast()
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "script.rpyc"

        node = object.__new__(self.module.Say)
        node.what = "Hello"
        data = {"version": 5003000, "key": "unlocked"}
        payload = pickle.dumps((data, [node]), protocol=5)
        self.path.write_bytes(make_rpyc({1: payload}))

    def tearDown(self) -> None:
        self._tmp.cleanup()
        sys.modules.pop("renpy.ast", None)
        sys.modules.pop("renpy", None)

    def test_tree_flag_prints_object_graph(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rpyc_main([str(self.path), "--tree"])

        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("tree:", text)
        self.assertIn("renpy.ast.Say", text)
        self.assertIn("what='Hello'", text)

    def test_tree_and_json_are_mutually_exclusive(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            rpyc_main([str(self.path), "--tree", "--json"])

        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
