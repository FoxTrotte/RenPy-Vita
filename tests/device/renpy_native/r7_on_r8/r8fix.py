"""Experiment only (TEST_REPORT 7da): fixes to Ren'Py 8.5.3's Python 2 source
fixer (renpy/compat/fixes.py), as module functions (Ren'Py's backup pickles
module globals by reference)."""
import re
import sys
import token
import tokenize

OCTAL = re.compile(r"0[0-7]+[lL]?$")
EXCEPT = re.compile(r"^(\s*except\s+)(.+?)\s*,\s*([A-Za-z_]\w*)\s*:", re.M)
_orig = {}


def fix_octal_numbers(tokens):
    """Only real Python 2 octals (upstream also turned 0.0 into 0o.0)."""
    for t in tokens:
        if t.type == token.NUMBER and OCTAL.match(t.string):
            s = t.string.rstrip("lL")
            yield tokenize.TokenInfo(token.NUMBER, "0o" + s[1:], t.start, t.end, t.line)
        else:
            yield t


NONLOCAL = re.compile(r"\bnonlocal\b")


def fix_tokens(source):
    """`except X, e:` -> `except X as e:`; the name `nonlocal` (a keyword
    since Python 3) -> `nonlocal_`; then upstream's fixes."""
    source = EXCEPT.sub(lambda m: "%s%s as %s:" % (m.group(1), m.group(2), m.group(3)), source)
    source = NONLOCAL.sub("nonlocal_", source)
    return _orig["fix_tokens"](source)


def patch(mod):
    _orig["fix_tokens"] = mod.fix_tokens
    mod.fix_octal_numbers = fix_octal_numbers
    mod.fix_tokens = fix_tokens
    sys.stdout.write("probe: Ren'Py 8 Python 2 fixer patched (octal floats, except X, e)\n")


# --- Python 2 runtime names and semantics (experiment) -----------------------
import ast
import builtins
import collections
import collections.abc
import functools
import time


def _div(a, b):
    """Python 2's `/`: floor division when both are integers."""
    if isinstance(a, int) and isinstance(b, int):
        return a // b
    return a / b


def _cmp(a, b):
    return (a > b) - (a < b)


def install_builtins():
    builtins.file = open
    builtins.cmp = _cmp
    builtins.reduce = functools.reduce
    builtins.long = int
    builtins.unichr = chr
    builtins.raw_input = input
    builtins._renpyvita_div = _div
    builtins._renpyvita_cmp_to_key = functools.cmp_to_key
    sys.maxint = sys.maxsize
    import itertools, os, string, types
    for a, b in (("izip", zip), ("imap", map), ("ifilter", filter), ("ifilterfalse", itertools.filterfalse),
                 ("izip_longest", itertools.zip_longest)):
        if not hasattr(itertools, a):
            setattr(itertools, a, b)
    for a, b in (("letters", string.ascii_letters), ("lowercase", string.ascii_lowercase),
                 ("uppercase", string.ascii_uppercase)):
        if not hasattr(string, a):
            setattr(string, a, b)
    if not hasattr(os, "getcwdu"):
        os.getcwdu = os.getcwd
    for a, b in (("StringTypes", (str,)), ("StringType", str), ("UnicodeType", str), ("IntType", int),
                 ("LongType", int), ("FloatType", float), ("ListType", list), ("DictType", dict),
                 ("TupleType", tuple), ("BooleanType", bool), ("NoneType", type(None))):
        if not hasattr(types, a):
            setattr(types, a, b)
    if not hasattr(time, "clock"):
        time.clock = time.perf_counter
    for n in ("Iterable", "Iterator", "Mapping", "MutableMapping", "Sequence", "MutableSequence", "Callable",
              "Hashable", "Set", "MutableSet", "Container", "Sized"):
        if not hasattr(collections, n):
            setattr(collections, n, getattr(collections.abc, n))


ITER_METHODS = {"iteritems": "items", "itervalues": "values", "iterkeys": "keys"}


class Py2Transformer(ast.NodeTransformer):
    """Python 2 semantics for code from Ren'Py 7 .rpyc files (py == 2)."""

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Div):
            return ast.copy_location(ast.Call(ast.Name("_renpyvita_div", ast.Load()), [node.left, node.right], []), node)
        return node

    def visit_AugAssign(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Div) and isinstance(node.target, (ast.Name, ast.Attribute, ast.Subscript)):
            load = ast.parse(ast.unparse(node.target), mode="eval").body
            call = ast.Call(ast.Name("_renpyvita_div", ast.Load()), [load, node.value], [])
            return ast.copy_location(ast.Assign([node.target], call), node)
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in ITER_METHODS:
            f.attr = ITER_METHODS[f.attr]
        elif (isinstance(f, ast.Attribute) and f.attr in ("keys", "values", "items") and not node.args
              and not node.keywords) or (isinstance(f, ast.Name) and f.id in ("map", "filter", "zip")):
            # Python 2 returned lists: code changes the dict while looping
            # over them, indexes them, or reads them twice.
            return ast.copy_location(ast.Call(ast.Name("list", ast.Load()), [node], []), node)
        if (isinstance(f, ast.Attribute) and f.attr == "sort") or (isinstance(f, ast.Name) and f.id == "sorted"):
            for kw in node.keywords:
                if kw.arg == "cmp":
                    kw.arg = "key"
                    kw.value = ast.Call(ast.Name("_renpyvita_cmp_to_key", ast.Load()), [kw.value], [])
        return node

    def visit_Subscript(self, node):
        self.generic_visit(node)
        v = node.value
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr in ("keys", "values", "items") \
                and not v.args:
            node.value = ast.copy_location(ast.Call(ast.Name("list", ast.Load()), [v], []), v)
        return node

    def visit_ClassDef(self, node):
        self.generic_visit(node)
        names = set(s.name for s in node.body if isinstance(s, ast.FunctionDef))
        for old, new in (("__nonzero__", "__bool__"), ("__div__", "__truediv__")):
            if old in names and new not in names:
                node.body.append(ast.Assign([ast.Name(new, ast.Store())], ast.Name(old, ast.Load()), lineno=0))
        # Python 2 kept the identity hash of a class that defines __eq__;
        # Python 3 sets __hash__ to None (TypeError: unhashable type).
        assigned = set(t.id for s in node.body if isinstance(s, ast.Assign) for t in s.targets
                       if isinstance(t, ast.Name))
        if "__eq__" in names and "__hash__" not in names and "__hash__" not in assigned:
            node.body.append(ast.Assign([ast.Name("__hash__", ast.Store())],
                                        ast.Attribute(ast.Name("object", ast.Load()), "__hash__", ast.Load()),
                                        lineno=0))
        return node


_py2 = []


class Py2WrapNode(object):
    def __init__(self, orig):
        self.orig = orig

    def visit(self, tree):
        if _py2 and _py2[-1]:
            tree = Py2Transformer().visit(tree)
            ast.fix_missing_locations(tree)
        return self.orig.visit(tree)


def patch_python(mod):
    orig = mod.py_compile

    def py_compile(source, mode, *args, **kwargs):
        py = kwargs.get("py")
        if py is None and len(args) >= 5:
            py = args[4]
        if py is None:
            py = getattr(source, "py", 3)
        _py2.append(py == 2)
        try:
            return orig(source, mode, *args, **kwargs)
        finally:
            _py2.pop()
    py_compile.__module__ = __name__
    py_compile.__qualname__ = "py_compile_wrapped"
    globals()["py_compile_wrapped"] = py_compile
    mod.py_compile = py_compile
    mod.wrap_node = Py2WrapNode(mod.wrap_node)
    sys.stdout.write("probe: Python 2 semantics for Ren'Py 7 code (division, iteritems, cmp sorts, keys()[i], __nonzero__)\n")
