"""The screen expression cache (runtime/python/vita_launcher.py, SCREEN
EXPRESSION CACHE, TEST_REPORT 7dc) on stand-ins for py2analysis.ccache,
sl2.slast.compile_expr and renpy.python's flags: a pass records parses and
code, the next takes them from game/cache/renpyvita-screens.bin; code is
reused only for the tree the cache handed out; a damaged file is parsed
again. (Summertime Saga on the twin: 13,139 parses, RENPY_VITA_SCREEN_CACHE_
VERIFY=1 recomputed every hit, 0 differences.)

    PYTHONPATH=. python3 -m unittest tests.host.test_screen_expression_cache
"""

import ast
import os
import pickle
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


class PyExpr(str):
    def __new__(cls, s, filename, linenumber):
        self = str.__new__(cls, s)
        self.filename, self.linenumber, self.py = filename, linenumber, 3
        return self


class TestScreenExpressionCache(unittest.TestCase):

    def setUp(self):
        ns = {"__name__": "vita_launcher_screen_cache_test", "live": lambda msg: None}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        ns["live"] = self.lines.append if hasattr(self, "lines") else (lambda msg: None)
        self.ns = ns
        self.parses = []
        self.compiles = []
        test = self

        class CCache(object):
            def ast_eval_literal(self, expr):
                test.parses.append(str(expr))
                tree = ast.parse(str(expr), mode="eval").body
                return (tree, isinstance(tree, ast.Constant))

        def compile_expr(loc, node):
            test.compiles.append(loc)
            return compile(ast.Expression(body=node), loc[0], "eval")

        self.gamedir = tempfile.mkdtemp()
        self.renpy = types.SimpleNamespace(
            version_only="7.8.7",
            script=types.SimpleNamespace(MAGIC=b"m"),
            py2analysis=types.SimpleNamespace(ccache=CCache()),
            sl2=types.SimpleNamespace(slast=types.SimpleNamespace(compile_expr=compile_expr)),
            compat=types.SimpleNamespace(pickle=types.SimpleNamespace(dumps=lambda o: pickle.dumps(o, 2),
                                                                      loads=pickle.loads)),
            config=types.SimpleNamespace(gamedir=self.gamedir),
            python=types.SimpleNamespace(new_compile_flags=0, file_compiler_flags={}),
            ast=types.SimpleNamespace(PyExpr=PyExpr))
        self.saved = sys.modules.get("renpy")
        sys.modules["renpy"] = self.renpy

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("renpy", None)
        else:
            sys.modules["renpy"] = self.saved

    def a_pass(self, exprs):
        """A preparation pass: each expression parsed, its tree compiled."""
        r = self.renpy
        out = []

        def prepare():
            for e in exprs:
                tree, literal = r.py2analysis.ccache.ast_eval_literal(e)
                code = r.sl2.slast.compile_expr((e.filename, e.linenumber), tree)
                out.append((ast.dump(tree, include_attributes=True), literal, eval(code, {"x": 2})))
            # A tree made here, not by the parse: compiled as usual.
            r.sl2.slast.compile_expr(("other.rpy", 1), ast.parse("1", mode="eval").body)
            return "done"

        self.assertEqual(self.ns["_screen_cache_run"](prepare), "done")
        return out

    def exprs(self):
        return [PyExpr("x + 1", "screens.rpy", 10), PyExpr("'a'", "screens.rpy", 11),
                PyExpr("x + 1", "other.rpy", 3)]

    def test_the_second_pass_parses_and_compiles_nothing(self):
        first = self.a_pass(self.exprs())
        self.assertEqual(len(self.parses), 3)
        self.assertTrue(os.path.exists(os.path.join(self.gamedir, "cache", "renpyvita-screens.bin")))
        self.parses[:] = []
        self.compiles[:] = []
        second = self.a_pass(self.exprs())
        self.assertEqual(second, first)
        self.assertEqual(self.parses, [])
        self.assertEqual(self.compiles, [("other.rpy", 1)])  # only the tree the pass made itself

    def test_other_flags_or_lines_are_other_entries(self):
        self.a_pass(self.exprs())
        self.parses[:] = []
        self.renpy.python.file_compiler_flags["screens.rpy"] = 8192
        self.a_pass([PyExpr("x + 1", "screens.rpy", 10), PyExpr("x + 1", "screens.rpy", 12)])
        self.assertEqual(self.parses, ["x + 1", "x + 1"])

    def test_a_pass_that_parses_nothing_leaves_the_file(self):
        self.a_pass(self.exprs())
        path = os.path.join(self.gamedir, "cache", "renpyvita-screens.bin")
        before = open(path, "rb").read()
        os.utime(path, (1, 1))
        self.a_pass(self.exprs()[:2])
        self.assertEqual(os.stat(path).st_mtime, 1)
        self.assertEqual(open(path, "rb").read(), before)

    def test_a_pass_that_parses_keeps_what_it_used_and_drops_the_rest(self):
        exprs = self.exprs()
        self.a_pass(exprs)
        new = PyExpr("x * 3", "screens.rpy", 20)
        self.parses[:] = []
        self.a_pass([exprs[0], new])  # exprs[1] and [2] unused
        self.assertEqual(self.parses, ["x * 3"])
        self.parses[:] = []
        self.a_pass([exprs[0], new])
        self.assertEqual(self.parses, [])
        self.a_pass(exprs[1:])
        self.assertEqual(self.parses, ["'a'", "x + 1"])  # dropped by the rewrite

    def test_a_damaged_file_is_parsed_again(self):
        first = self.a_pass(self.exprs())
        path = os.path.join(self.gamedir, "cache", "renpyvita-screens.bin")
        with open(path, "r+b") as f:
            f.seek(40)
            f.write(b"\xff" * 16)
        self.parses[:] = []
        self.assertEqual(self.a_pass(self.exprs()), first)
        self.assertEqual(len(self.parses), 3)


if __name__ == "__main__":
    unittest.main()
