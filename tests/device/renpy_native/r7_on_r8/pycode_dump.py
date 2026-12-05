"""Lists the Python blocks of a Ren'Py 7 game's .rpyc files (from scripts.rpa),
with a permissive unpickler; then compiles each as Ren'Py 8.5.3 would
(renpy.compat.fixes fallbacks) and reports the ones that still fail."""
import os, sys, zlib, pickle, io, ast, collections
sys.path.insert(0, __import__("os").environ.get("RENPYVITA_RENPY_SRC", str(__import__("pathlib").Path(__file__).resolve().parents[5] / "build-cpython" / "renpy-src")))
rpa = sys.argv[1]
want = sys.argv[2] if len(sys.argv) > 2 else None

class Any(object):
    def __new__(cls, *a, **k):
        o = object.__new__(cls)
        o._args = a
        return o
    def __init__(self, *a, **k): self._args = a
    def __setstate__(self, st):
        if isinstance(st, tuple) and len(st) == 2 and (st[0] is None or isinstance(st[0], dict)) and isinstance(st[1], dict):
            d = dict(st[0] or {}); d.update(st[1]); st = d
        if isinstance(st, dict): self.__dict__.update(st)
        else: self._state = st
    def __call__(self, *a, **k): return Any(*a)

def make(mod, name):
    return type(name, (Any,), {"_mod": mod})

class U(pickle.Unpickler):
    cache = {}
    def find_class(self, mod, name):
        if mod in ("__builtin__", "builtins") and name in ("set", "frozenset", "object", "list", "dict", "tuple"):
            return getattr(__builtins__, name) if not isinstance(__builtins__, dict) else __builtins__[name]
        if mod == "collections" and name == "OrderedDict":
            return collections.OrderedDict
        k = (mod, name)
        if name == "RevertableDict": return type(name, (dict,), {})
        if name == "RevertableList": return type(name, (list,), {})
        if name == "RevertableSet": return type(name, (set,), {"__setstate__": lambda self, st: self.update(st[0] if isinstance(st, tuple) else st)})
        if k not in self.cache:
            self.cache[k] = make(mod, name)
        return self.cache[k]

f = open(rpa, "rb")
header = f.readline().split()
offset, key = int(header[1], 16), int(header[2], 16)
f.seek(offset)
index = pickle.loads(zlib.decompress(f.read()), encoding="bytes")
def read(name):
    (off, ln, *rest) = index[name][0]
    off ^= key; ln ^= key
    f.seek(off); return f.read(ln)

def slot(data, n):
    pos = 10
    while True:
        s, o, l = __import__("struct").unpack("III", data[pos:pos+12])
        if s == 0: return None
        if s == n: return data[o:o+l]
        pos += 12

from renpy.compat import fixes
def compile8(src, mode):
    src = src.replace("\r", "")
    if src and src[0] == " " and mode != "eval":
        src = "if True:\n" + src
    m = "exec" if mode == "hide" else mode
    try:
        compile(src, "x", m, ast.PyCF_ONLY_AST, True); return None
    except SyntaxError:
        try:
            compile(fixes.fix_tokens(src), "x", m, ast.PyCF_ONLY_AST, True)
        except Exception as e:
            return e
    return None

def walk(o, out, seen):
    if id(o) in seen: return
    seen.add(id(o))
    if isinstance(o, Any):
        if type(o).__name__ == "PyCode":
            out.append(o)
        for v in o.__dict__.values(): walk(v, out, seen)
    elif isinstance(o, (list, tuple, set, frozenset)):
        for v in o: walk(v, out, seen)
    elif isinstance(o, dict):
        for v in o.values(): walk(v, out, seen)

import re as _re
SCAN_PATTERNS = [(n, _re.compile(r)) for n, r in [
    ("collections ABC", r"collections\.(Iterable|Mapping|MutableMapping|Sequence|Callable|Hashable|Set|MutableSet|MutableSequence|Container|Sized)\b|from collections import [^\n]*(Iterable|Mapping|Sequence|Callable|Hashable)"),
    ("time.clock", r"\bclock\b"),
    (".iteritems/itervalues/iterkeys", r"\.(iteritems|itervalues|iterkeys)\("),
    (".has_key", r"\.has_key\("),
    ("long", r"\blong\("),
    ("cmp", r"\bcmp\(|cmp\s*="),
    ("reduce", r"(?<!\.)\breduce\("),
    ("string.letters etc", r"string\.(letters|lowercase|uppercase|maketrans)"),
    ("py2 modules", r"\b(import|from)\s+(urllib2|cPickle|StringIO|cStringIO|Queue|ConfigParser|HTMLParser|httplib|urlparse|__builtin__|commands)\b"),
    ("dict views indexed", r"\.(keys|values|items)\(\)\s*\["),
    ("sort(cmp)", r"sort(ed)?\([^)]*\bcmp\b"),
    ("raw_input/execfile/unichr/apply/buffer", r"\b(raw_input|execfile|unichr|apply|buffer|file)\("),
    ("print >>", r"print\s*>>"),
    ("sys.maxint", r"sys\.maxint"),
    ("__nonzero__/__div__/__cmp__", r"def __(nonzero|div|cmp|unicode)__"),
    ("dict.keys().sort", r"\.keys\(\)\.sort"),
    ("map/filter/zip indexed", r"\b(map|filter|zip)\([^\n]*\)\s*\["),
    ("integer division (/ on ints, unknowable)", r"[\w\)\]]\s/\s*[\w\(]"),
]]
hits = {}
names = sorted(n for n in index if (n if isinstance(n, str) else n.decode()).endswith(".rpyc"))
bad = 0; total = 0
for n in names:
    data = read(n)
    s = slot(data, 1)
    if s is None: continue
    tree = U(io.BytesIO(zlib.decompress(s)), encoding="utf-8", errors="surrogateescape").load()
    codes = []
    walk(tree, codes, set())
    for c in codes:
        d = c.__dict__
        state = d.get("_state")
        src = d.get("source")
        if os.environ.get("DUMP_STATE") and isinstance(state, tuple) and not isinstance(state[1], str): print(repr(state)[:300], getattr(state[2][2], "__dict__", None) if isinstance(state[2], tuple) and len(state[2]) > 2 else None, getattr(state[2][2], "_args", None) if isinstance(state[2], tuple) and len(state[2])>2 else None); sys.exit()
        if state is not None and isinstance(state, tuple):
            # PyCode.__getstate__: (1, source, location, mode[, py])
            src = state[1]; loc = state[2]; mode = state[3]
        else:
            loc = d.get("location"); mode = d.get("mode")
        if isinstance(src, Any): src = getattr(src, "_args", ("",))[0]
        if isinstance(src, bytes): src = src.decode("utf-8")
        if isinstance(mode, bytes): mode = mode.decode()
        total += 1
        if os.environ.get("SCAN"):
            for pat in SCAN_PATTERNS:
                for m in pat[1].finditer(src):
                    hits.setdefault(pat[0], []).append((str(loc[0]), loc[1] + src.count("\n", 0, m.start()), m.group(0)))
        if os.environ.get("SHOW") and os.environ["SHOW"] in str(loc[0]) and loc[1] <= int(os.environ["LINE"]) <= loc[1] + src.count("\n"):
            print("BLOCK", loc, mode); open("r8probe/block.py", "w").write(src)
        e = compile8(src, mode)
        if e is not None:
            bad += 1
            print("FAIL %s %r: %s: %s" % (n if isinstance(n, str) else n.decode(), loc, type(e).__name__, e))
            if want and want in (n if isinstance(n, str) else n.decode()):
                print(src)
for k, v in sorted(hits.items(), key=lambda kv: -len(kv[1])):
    print("SCAN %-40s %5d   e.g. %s" % (k, len(v), "; ".join("%s:%d %r" % (f.replace("game/scripts/", ""), l, g) for f, l, g in v[:3])))
print("python blocks %d, still failing under Ren'Py 8 %d" % (total, bad))
