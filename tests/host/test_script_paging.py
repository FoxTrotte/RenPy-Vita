"""Script paging (runtime/python/vita_launcher.py, SCRIPT PAGING; Ren'Py 7,
TEST_REPORT 7cw), on stand-ins for the parts of Ren'Py 7.8.7 it touches:
statements with names, next links and translate identifiers; a Script whose
load_file reads "files" from a dict; the translator's maps.

The real engine is exercised on the host twin (Butterfly Soup and Summertime
Saga with RENPY_VITA_PAGING_MB, TWIN_SAVE_LOAD); these check the bookkeeping:
which files stay, what the maps hold, when a file is read again, and what
never happens (reads while predicting, paging out the running file, statements
kept for init holding their file).

    PYTHONPATH=. python3 -m unittest tests.host.test_script_paging
"""

import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


def load_launcher():
    ns = {"__name__": "vita_launcher_paging_test"}
    exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
    return ns


class Node(object):
    def __init__(self, filename, name, block=None):
        self.filename = filename
        self.name = name
        self.block = block or []
        self.next = None

    def chain(self, next):  # noqa: A002 - upstream's name
        self.next = next
        chain_block(self.block, None)

    def get_children(self, f):
        f(self)
        for i in self.block:
            i.get_children(f)

    def analyze(self):
        pass


class Translate(Node):
    def __init__(self, filename, name, identifier, language, block):
        Node.__init__(self, filename, name, block)
        self.identifier = identifier
        self.language = language
        self.after = None

    def chain(self, next):  # noqa: A002
        if self.block:
            self.next = self.block[0]
            chain_block(self.block, next)
        else:
            self.next = next
        self.after = next


class TranslateSay(Translate):
    pass


class UserStatement(Node):
    def execute_init(self):
        return "init ran"


def chain_block(block, next):  # noqa: A002
    if not block:
        return
    for a, b in zip(block, block[1:]):
        a.chain(b)
    block[-1].chain(next)


def make_file(fn, label, lines, language=None, ids=None):
    """A file: `label` (a Label-like named statement) then one Translate per
    line, each holding one statement; names are (fn, 0, serial) tuples."""
    stmts = [Node(fn, label)] if label else []
    for k, text in enumerate(lines):
        ident = (ids or {}).get(k, "%s_%d" % (label or fn, k))
        inner = Node(fn, (fn, 0, 100 + k))
        inner.text = text
        stmts.append(Translate(fn, (fn, 0, k), ident, language, [inner]))
    return stmts


class Harness(object):
    """A Script stand-in on a dict of files, with the pager enabled."""

    def __init__(self, files, budget_mb, sizes, gamedir=None, init_files=()):
        import hashlib
        import tempfile
        ns = load_launcher()
        self.gamedir = gamedir or tempfile.mkdtemp()
        self.ns = ns
        self.files = files
        self.init_files = set(init_files)
        self.reads = []
        self.predicting = False
        self.current = None
        harness = self

        class ScriptTranslator(object):
            def __init__(self):
                self.default_translates = {}
                self.language_translates = {}
                self.languages = set()
                self.chain_worklist = []
                self.file_translates = {}
                self.block, self.early_block, self.python = {}, {}, {}

            def take_translates(self, nodes):
                for n in nodes:
                    if isinstance(n, Translate):
                        if n.language is None:
                            self.default_translates[n.identifier] = n
                        else:
                            self.language_translates[n.identifier, n.language] = n
                            self.chain_worklist.append((n.identifier, n.language))

        class Script(object):
            def __init__(self):
                self.namemap = {}
                self.all_stmts = []
                self.all_pycode = []
                self.all_pyexpr = []
                self.record_pycode = True
                self.need_analysis = []
                self.initcode = []
                self.translator = ScriptTranslator()
                self.digest = hashlib.md5()

            def load_file(self, dir, fn):  # noqa: A002
                harness.reads.append(fn)
                return {"version": 1}, harness.files[fn]()

            def update_bytecode(self):
                self.all_pycode = []

            def load_script(self):
                return []

            def save_bytecode(self):
                pass

            def finish_load(self, stmts, initcode, check_names=True, filename=None):
                chain_block(stmts, None)
                nodes = []
                for i in stmts:
                    i.get_children(nodes.append)
                self.translator.take_translates(nodes)
                for n in nodes:
                    self.namemap[n.name] = n
                    if isinstance(n, UserStatement):
                        initcode.append((0, n.execute_init))
                if filename in harness.init_files:
                    initcode.append((0, lambda: None))  # this file runs init code
                self.need_analysis.extend(nodes)
                return stmts

            def load_appropriate_file(self, compiled, source_extensions, dir, fn, initcode):  # noqa: A002
                data, stmts = self.load_file(dir, fn + compiled)
                self.finish_load(stmts, initcode, filename=fn + compiled)
                self.digest.update(("digest of " + fn).encode("utf-8"))

        class Predict(object):
            @property
            def predicting(self):
                return harness.predicting

        ast = types.SimpleNamespace(Node=Node, Translate=Translate, TranslateSay=TranslateSay,
                                    chain_block=chain_block)
        renpy = types.SimpleNamespace(
            ast=ast,
            config=types.SimpleNamespace(commondir="/common", gamedir=self.gamedir),
            version_only="7.8.7",
            lexer=types.SimpleNamespace(elide_filename=lambda f: f),
            loader=types.SimpleNamespace(archives=[("archive", {k: [(0, v)] for k, v in sizes.items()})]),
            display=types.SimpleNamespace(predict=Predict()),
            game=types.SimpleNamespace(
                context=lambda: types.SimpleNamespace(current=harness.current),
                preferences=types.SimpleNamespace(language=None)),
        )
        self.renpy = renpy
        ns["live"] = lambda msg: None
        ns["renpy"] = renpy
        import sys
        sys.modules["renpy"] = renpy  # _paged_lookup_translate imports it
        self.script = Script()
        self.pager = ns["enable_script_paging"](renpy, self.script, budget_mb)

    def load_all(self, names):
        initcode = []
        for fn in names:
            self.script.load_appropriate_file(".rpyc", [".rpy"], None, fn, initcode)
        self.script.initcode = initcode
        self.script.load_script()
        return initcode


class TestScriptPaging(unittest.TestCase):

    def tearDown(self):
        import sys
        sys.modules.pop("renpy", None)

    def make(self, budget_mb=1, sizes=None, extra=None, gamedir=None, init_files=()):
        files = {
            "a.rpyc": lambda: make_file("a.rpy", "start", ["hello", "world"]),
            "b.rpyc": lambda: make_file("b.rpy", "chapter2", ["later"]),
            "tl/polish/a.rpyc": lambda: make_file("tl/polish/a.rpy", None, ["czesc"], language="polish",
                                                  ids={0: "start_0"}),
        }
        files.update(extra or {})
        # Estimated memory is 10x these: a.rpyc 0.5 MB, b.rpyc 0.8 MB.
        sizes = sizes or {"a.rpyc": 52429, "b.rpyc": 83886, "tl/polish/a.rpyc": 10000}
        h = Harness(files, budget_mb, sizes, gamedir=gamedir, init_files=init_files)
        h.load_all(sorted(k[:-5] for k in files))
        h.start_reads = h.reads
        h.reads = []
        return h

    def test_files_over_the_budget_and_other_languages_are_paged_out(self):
        h = self.make()
        st = h.pager.stats
        self.assertEqual(st["files"], 3)
        self.assertEqual(st["paged_out"], 2)  # b.rpyc (over 1 MB with a) and the Polish file
        self.assertEqual([f.rpyc for f in h.pager.resident], ["a.rpyc"])
        nm = h.script.namemap
        markers = {k: type(v).__name__ for k, v in dict.items(nm)}
        self.assertEqual(markers, {"start": "_PagedFile", "chapter2": "_PagedFile"})
        self.assertIsNone(h.script.all_stmts)

    def test_a_label_reads_its_file_again(self):
        h = self.make()
        node = h.script.namemap["chapter2"]
        self.assertEqual(node.name, "chapter2")
        self.assertEqual(h.reads, ["b.rpyc"])
        self.assertEqual(node.next.next.text, "later")  # chained: label -> translate -> its line
        self.assertIs(h.script.namemap["chapter2"], node)  # loaded: no second read
        self.assertEqual(h.reads, ["b.rpyc"])

    def test_tuple_names_are_found_through_their_file(self):
        h = self.make()
        self.assertNotIn(("b.rpy", 0, 0), dict.keys(h.script.namemap))
        self.assertIn(("b.rpy", 0, 0), h.script.namemap)  # without reading
        self.assertEqual(h.reads, [])
        node = h.script.namemap.get(("b.rpy", 0, 100))
        self.assertEqual(node.text, "later")
        self.assertIsNone(h.script.namemap.get(("nowhere.rpy", 0, 1)))

    def test_names_of_an_older_version_are_not_found(self):
        """TEST_REPORT 7db: Summertime Saga's "skip to new content" loads a
        save made by a 2019 build; rollback asks has_label for its
        statements until one exists. Gone ones must be missing, without
        reading the file."""
        h = self.make()
        nm = h.script.namemap
        self.assertIn(("b.rpy", 0, 0), nm)
        self.assertIn(("b.rpy", 0, 100), nm)
        self.assertNotIn(("b.rpy", 0, 1), nm)  # between the runs
        self.assertNotIn(("b.rpy", 0, 101), nm)
        self.assertNotIn(("b.rpy", 1572118328, 0), nm)  # another build's stamp
        self.assertEqual(h.reads, [])
        self.assertIsNone(nm.get(("b.rpy", 1572118328, 0)))
        self.assertEqual(h.pager.by_name0["b.rpy"][0].runs, [["b.rpy", 0, 0, 0, ""], ["b.rpy", 0, 100, 100, ""]])

    def test_names_ren_py_adds_at_load_have_runs(self):
        """Ren'Py 7 wraps dialogue in Translate statements named
        (file, stamp, serial, "translate") when it loads a file."""
        def with_translate():
            stmts = make_file("d.rpy", "d_label", ["x"])
            stmts.append(Node("d.rpy", ("d.rpy", 0, 7, "translate")))
            return stmts
        h = self.make(extra={"d.rpyc": with_translate},
                      sizes={"a.rpyc": 52429, "b.rpyc": 83886, "d.rpyc": 99999, "tl/polish/a.rpyc": 1})
        f = h.pager.by_name0["d.rpy"][0]
        self.assertIsNotNone(f.runs)
        nm = h.script.namemap
        self.assertIn(("d.rpy", 0, 7, "translate"), nm)
        self.assertNotIn(("d.rpy", 0, 7, "end_translate"), nm)
        self.assertNotIn(("d.rpy", 0, 7), nm)
        self.assertEqual(h.reads, [])

    def test_a_file_with_init_code_gets_its_runs_when_read_or_paged_out(self):
        """Runs are computed at load only for the start index's files (the
        others: ~10% of loading); a file that runs init code is read the
        first time a name of it is asked about, and keeps its runs once
        paged out again."""
        h = self.make(init_files=("b.rpyc",))
        f = h.pager.by_name0["b.rpy"][0]
        self.assertIsNone(f.runs)
        nm = h.script.namemap
        self.assertNotIn(("b.rpy", 1572118328, 0), nm)
        self.assertEqual(h.reads, ["b.rpyc"])
        h.pager.page_out(f)
        self.assertEqual(f.runs, [["b.rpy", 0, 0, 0, ""], ["b.rpy", 0, 100, 100, ""]])
        self.assertNotIn(("b.rpy", 1572118328, 0), nm)
        self.assertIn(("b.rpy", 0, 100), nm)
        self.assertEqual(h.reads, ["b.rpyc"])

    def test_a_read_with_other_dialogue_identifiers_is_read_again(self):
        """TEST_REPORT 7de: out of memory, Ren'Py falls back to slot 1 and
        names the dialogue <id>_1; the pager reads the file once more."""
        h = self.make()
        bad = {"left": 1}

        def b_file():
            if bad["left"]:
                bad["left"] -= 1
                return make_file("b.rpy", "chapter2", ["later"], ids={0: "chapter2_0_1"})
            return make_file("b.rpy", "chapter2", ["later"])
        h.files["b.rpyc"] = b_file
        node = h.script.namemap["chapter2"]
        self.assertEqual(h.reads, ["b.rpyc", "b.rpyc"])
        self.assertEqual(node.next.identifier, "chapter2_0")

    def test_twice_other_identifiers_stops_clearly(self):
        h = self.make()
        h.files["b.rpyc"] = lambda: make_file("b.rpy", "chapter2", ["later"], ids={0: "chapter2_0_1"})
        with self.assertRaises(Exception) as cm:
            h.script.namemap["chapter2"]
        self.assertIn("other dialogue identifiers", str(cm.exception))

    def test_a_file_without_runs_is_read_to_check(self):
        h = self.make()
        f = h.pager.by_name0["b.rpy"][0]
        f.runs = None
        self.assertNotIn(("b.rpy", 0, 1), h.script.namemap)
        self.assertEqual(h.reads, ["b.rpyc"])
        self.assertIn(("b.rpy", 0, 100), h.script.namemap)
        h.predicting = True
        h.pager.page_out(f)
        self.assertNotIn(("b.rpy", 0, 100), h.script.namemap)  # never read while predicting
        self.assertEqual(h.reads, ["b.rpyc"])

    def test_least_recently_used_goes_but_never_the_running_file(self):
        h = self.make()
        self.assertEqual([f.rpyc for f in h.pager.resident], ["a.rpyc"])
        h.current = ("a.rpy", 0, 0)  # the game is in a.rpy
        h.script.namemap["chapter2"]  # a (0.5) + b (0.8) > 1 MB
        self.assertEqual(sorted(f.rpyc for f in h.pager.resident), ["a.rpyc", "b.rpyc"])
        h.current = ("b.rpy", 0, 0)
        h.script.namemap["start"]  # touches a; b is running
        self.assertEqual(sorted(f.rpyc for f in h.pager.resident), ["a.rpyc", "b.rpyc"])
        h.current = ("a.rpy", 0, 0)
        h.pager.make_room(None)
        self.assertEqual([f.rpyc for f in h.pager.resident], ["a.rpyc"])
        self.assertEqual(h.pager.stats["evictions"], 1)

    def test_no_reads_while_predicting(self):
        h = self.make()
        h.predicting = True
        self.assertNotIn("chapter2", h.script.namemap)
        self.assertIsNone(h.script.namemap.get("chapter2"))
        self.assertIsNone(h.script.namemap.get(("b.rpy", 0, 0)))
        with self.assertRaises(KeyError):
            h.script.namemap["chapter2"]
        self.assertIn("start", h.script.namemap)  # resident
        self.assertEqual(h.reads, [])
        h.predicting = False
        self.assertIn("chapter2", h.script.namemap)

    def test_a_translation_is_read_and_chained_when_looked_up(self):
        h = self.make()
        tr = h.script.translator
        self.assertEqual(tr.chain_worklist, [])
        default = tr.default_translates["start_0"]
        self.assertEqual(default.block[0].text, "hello")
        self.assertEqual(tr.lookup_translate("start_0").text, "hello")  # language None
        h.renpy.game.preferences.language = "polish"
        line = tr.lookup_translate("start_0")
        self.assertEqual(line.text, "czesc")
        self.assertIn("tl/polish/a.rpyc", h.reads)
        self.assertIs(line.next, default.after)  # back to the dialogue after it

    def test_init_statements_are_copies_that_do_not_hold_their_file(self):
        def with_user():
            stmts = make_file("c.rpy", "c_label", ["x"])
            stmts.insert(1, UserStatement("c.rpy", ("c.rpy", 0, 50)))
            return stmts
        h = self.make(extra={"c.rpyc": with_user},
                      sizes={"a.rpyc": 52429, "b.rpyc": 83886, "c.rpyc": 999999, "tl/polish/a.rpyc": 1})
        init = [fn for _, fn in h.script.initcode]
        self.assertEqual(len(init), 1)
        self.assertIsNone(init[0].__self__.next)
        self.assertEqual(init[0](), "init ran")
        resident = [f.rpyc for f in h.pager.resident]
        self.assertNotIn("c.rpyc", resident)
        label = h.script.namemap["c_label"]  # read again: label -> user statement -> translate
        self.assertIsNot(label.next, init[0].__self__)
        self.assertEqual(label.next.next.name, ("c.rpy", 0, 0))


class TestPagingIndex(unittest.TestCase):
    """PAGING INDEX (TEST_REPORT 7cy): the second start reads only the files
    that run something at start; the digest is the same; a changed file is
    read again."""

    def tearDown(self):
        import sys
        sys.modules.pop("renpy", None)

    def test_second_start_skips_files_that_run_nothing(self):
        import os
        import tempfile
        gamedir = tempfile.mkdtemp()
        first = TestScriptPaging().make(gamedir=gamedir, init_files=("b.rpyc",))
        self.assertTrue(os.path.exists(os.path.join(gamedir, "cache", "renpyvita-paging.json")))
        digest = first.script.digest.hexdigest()
        self.assertEqual(first.pager.stats["skipped"], 0)

        second = TestScriptPaging().make(gamedir=gamedir, init_files=("b.rpyc",))
        self.assertEqual(second.pager.stats["skipped"], 2)  # a.rpyc and the Polish file; b runs init
        self.assertEqual(second.script.digest.hexdigest(), digest)
        self.assertEqual(second.start_reads, ["b.rpyc"])  # only the file with init code
        self.assertEqual(second.script.namemap["start"].name, "start")  # read on demand
        self.assertEqual(second.reads, ["a.rpyc"])
        self.assertIn(("a.rpy", 0, 0), second.script.namemap)
        self.assertNotIn(("tl/polish/a.rpy", 0, 7), second.script.namemap)  # runs from the index
        self.assertIn(("tl/polish/a.rpy", 0, 100), second.script.namemap)
        self.assertEqual(second.reads, ["a.rpyc"])
        second.renpy.game.preferences.language = "polish"
        self.assertEqual(second.script.translator.lookup_translate("start_0").text, "czesc")

    def test_a_changed_file_is_read_again(self):
        import tempfile
        gamedir = tempfile.mkdtemp()
        TestScriptPaging().make(gamedir=gamedir)
        sizes = {"a.rpyc": 52430, "b.rpyc": 83886, "tl/polish/a.rpyc": 10000}  # a.rpyc changed
        again = TestScriptPaging().make(gamedir=gamedir, sizes=sizes)
        self.assertEqual(again.pager.stats["skipped"], 2)  # b and the Polish file
        self.assertEqual(again.start_reads, ["a.rpyc"])


def with_user_statement():
    """c.rpy: a label, a user statement (init code: execute_init), a line."""
    stmts = make_file("c.rpy", "c_label", ["x"])
    stmts.insert(1, UserStatement("c.rpy", ("c.rpy", 0, 50)))
    return stmts


class TestInitCache(unittest.TestCase):
    """INIT CACHE (TEST_REPORT 7dc): a file whose loading ran init code and
    nothing else is not read again; its init entries come from
    cache/renpyvita-init.bin at its place in the load order."""

    def tearDown(self):
        import sys
        sys.modules.pop("renpy", None)

    def start(self, gamedir, **kwargs):
        return TestScriptPaging().make(gamedir=gamedir, extra={"c.rpyc": with_user_statement},
                                       sizes={"a.rpyc": 52429, "b.rpyc": 83886, "c.rpyc": 99999,
                                              "tl/polish/a.rpyc": 1}, **kwargs)

    def test_second_start_takes_the_init_entries_from_the_cache(self):
        import os
        import tempfile
        gamedir = tempfile.mkdtemp()
        first = self.start(gamedir)
        self.assertEqual(first.pager.stats["cache_written"], 1)
        self.assertTrue(os.path.exists(os.path.join(gamedir, "cache", "renpyvita-init.bin")))
        digest = first.script.digest.hexdigest()
        order = [(p, type(getattr(w, "__self__", w)).__name__) for p, w in first.script.initcode]

        second = self.start(gamedir)
        self.assertEqual(second.start_reads, [])  # a and polish: index; c: init cache
        self.assertEqual(second.pager.stats["cached"], 1)
        self.assertEqual(second.script.digest.hexdigest(), digest)
        self.assertEqual([(p, type(getattr(w, "__self__", w)).__name__) for p, w in second.script.initcode], order)
        init = second.script.initcode[0][1]
        self.assertEqual(init(), "init ran")
        self.assertIsNone(init.__self__.next)
        label = second.script.namemap["c_label"]  # read on demand, as a paged-out file
        self.assertEqual(second.reads, ["c.rpyc"])
        self.assertEqual(label.next.name, ("c.rpy", 0, 50))

    def test_a_damaged_cache_reads_the_file(self):
        import os
        import tempfile
        gamedir = tempfile.mkdtemp()
        self.start(gamedir)
        path = os.path.join(gamedir, "cache", "renpyvita-init.bin")
        with open(path, "r+b") as f:
            f.seek(5)
            f.write(b"\xff\xff\xff")
        again = self.start(gamedir)
        self.assertEqual(again.start_reads, ["c.rpyc"])
        self.assertEqual(again.pager.stats["cached"], 0)
        self.assertEqual(again.script.initcode[0][1](), "init ran")
        third = self.start(gamedir)  # written again by the second start
        self.assertEqual(third.start_reads, [])

    def test_a_changed_file_is_read_and_cached_again(self):
        import tempfile
        gamedir = tempfile.mkdtemp()
        self.start(gamedir)
        sizes = {"a.rpyc": 52429, "b.rpyc": 83886, "c.rpyc": 99998, "tl/polish/a.rpyc": 1}
        again = TestScriptPaging().make(gamedir=gamedir, extra={"c.rpyc": with_user_statement}, sizes=sizes)
        self.assertEqual(again.start_reads, ["c.rpyc"])
        self.assertEqual(again.pager.stats["cache_written"], 1)


class TestLazyLayeredImage(unittest.TestCase):
    """install_lazy_layeredimage (TEST_REPORT 7cx) on stand-ins for
    store.layeredimage's Layer/Attribute/Always (Ren'Py 7.8.7's code for
    __init__, wrap and get_displayable)."""

    def setUp(self):
        import sys
        self.made = []
        made = self.made

        class Layer(object):
            def __init__(self, if_all=[], if_any=[], if_not=[], at=[], group_args={}, **kwargs):
                self.at = list(at)
                self.if_all = list(if_all)
                self.if_any = list(if_any)
                self.if_not = list(if_not)
                self.group_args = group_args
                self.transform_args = kwargs

            def wrap(self, d):
                return ("wrapped", d, tuple(self.at), tuple(sorted(self.transform_args.items())))

        class Attribute(Layer):
            def __init__(self, group, attribute, image=None, default=False, group_args={}, **kwargs):
                prefix = kwargs.pop("prefix", None)
                variant = kwargs.pop("variant", None)
                super(Attribute, self).__init__(group_args=group_args, **kwargs)
                self.group = group
                self.raw_attribute = attribute
                if prefix is not None:
                    attribute = prefix + "_" + attribute
                self.attribute = attribute
                self.image = image
                self.default = default
                self.variant = variant

            def apply_format(self, ai):
                raise AssertionError("upstream apply_format must be replaced")

            def get_displayable(self, attributes):
                return self.image if self.attribute in attributes else None

        class Always(Layer):
            def __init__(self, image, **kwargs):
                self.image = image
                super(Always, self).__init__(**kwargs)

        class LayeredImage(object):
            def format(self, what, attribute=None, group=None, variant=None, image=None):
                made.append(what)
                return ("formatted", what, image)

        self.li = types.SimpleNamespace(Attribute=Attribute, Always=Always, LayeredImage=LayeredImage)
        easy = types.SimpleNamespace(displayable=lambda name: ("displayable", name))
        sys.modules["renpy"] = types.SimpleNamespace(easy=easy)
        self.ns = load_launcher()
        self.assertTrue(self.ns["install_lazy_layeredimage"](types.SimpleNamespace(store=types.SimpleNamespace(
            layeredimage=self.li))))

    def tearDown(self):
        import sys
        sys.modules.pop("renpy", None)

    def test_the_displayable_is_built_when_first_read(self):
        ai = self.li.LayeredImage()
        a = self.li.Attribute("face", "happy", "eve_happy", if_any=["x"], xpos=10)
        a.apply_format(ai)
        self.assertEqual(self.made, [])
        self.assertEqual(a.get_displayable({"happy"}),
                         ("wrapped", ("formatted", "Attribute ('face', 'happy')", "eve_happy"), (), (("xpos", 10),)))
        a.get_displayable({"happy"})
        self.assertEqual(len(self.made), 1)

    def test_shared_defaults_leave_a_small_dict(self):
        a = self.li.Attribute("face", "happy", "eve_happy", prefix="p")
        a.apply_format(self.li.LayeredImage())
        self.assertEqual(sorted(a.__dict__), ["_renpyvita_lazy", "_renpyvita_raw", "attribute", "group"])
        self.assertEqual((a.at, a.if_all, a.group_args, a.default, a.variant), ((), (), {}, False, None))
        self.assertEqual((a.raw_attribute, a.attribute), ("happy", "p_happy"))
        b = self.li.Attribute("face", "sad", "eve_sad", default=True)
        b.apply_format(self.li.LayeredImage())
        self.assertNotIn("_renpyvita_raw", b.__dict__)
        self.assertEqual((b.raw_attribute, b.default), ("sad", True))

    def test_auto_attribute_names_become_displayables_when_shown(self):
        a = self.li.Attribute("face", "angry", self.ns["_LazyImageName"]("eve face angry"))
        a.apply_format(self.li.LayeredImage())
        self.assertEqual(a.image[1][2], ("displayable", "eve face angry"))

    def test_setting_the_image_replaces_the_pending_work(self):
        a = self.li.Always("bg")
        a.apply_format(self.li.LayeredImage())
        a.image = "other"
        self.assertEqual(a.image, "other")
        self.assertEqual(self.made, [])


class TestLazyLayeredImageFields(TestLazyLayeredImage):
    def test_fields_that_differ_live_in_one_tuple(self):
        a = self.li.Attribute("face", "happy", "img", if_any=["x"], variant="v", xpos=3)
        a.apply_format(self.li.LayeredImage())
        self.assertEqual(sorted(a.__dict__), ["_renpyvita_lazy", "_renpyvita_x", "attribute", "group"])
        self.assertEqual((a.if_any, a.if_all, a.variant, a.transform_args, a.at), (["x"], (), "v", {"xpos": 3}, ()))


class TestCompactImages(unittest.TestCase):
    def test_shared_values_move_to_the_class(self):
        ns = load_launcher()

        class Image(object):
            def __init__(self, filename, oversample=1):
                self.filename = filename
                self.identity = (filename,)
                self._tooltip = None
                self.cache = True
                self.default = False
                self.dpi = 96
                self.focus_name = None
                self.is_svg = False
                self.optimize_bounds = True
                self.oversample = oversample
                self.pixel_perfect = False
                self.rle = None
                self.style = object()

        pkg = types.SimpleNamespace(display=types.SimpleNamespace(im=types.SimpleNamespace(Image=Image)))
        self.assertTrue(ns["install_compact_images"](pkg))
        a = Image("a.png")
        self.assertEqual(sorted(a.__dict__), ["filename", "identity", "style"])
        self.assertEqual((a.cache, a.dpi, a.oversample, a.rle), (True, 96, 1, None))
        b = Image("b.png", oversample=2)
        self.assertEqual(b.oversample, 2)
        self.assertIn("oversample", b.__dict__)


class TestBigHeapMarker(unittest.TestCase):
    def test_restart_only_the_first_time(self):
        import os
        import sys
        import tempfile
        ns = load_launcher()
        ns["live"] = lambda msg: None
        calls = []
        sys.modules["_renpyvita"] = types.SimpleNamespace(relaunch=lambda: calls.append(1))
        try:
            gamedir = tempfile.mkdtemp()
            pkg = types.SimpleNamespace(config=types.SimpleNamespace(gamedir=gamedir))
            ns["request_big_heap"](pkg, restart=True)
            self.assertEqual(calls, [1])
            self.assertTrue(os.path.exists(os.path.join(gamedir, "cache", "renpyvita-bigheap.txt")))
            ns["request_big_heap"](pkg, restart=True)  # marker there: no loop
            self.assertEqual(calls, [1])
        finally:
            sys.modules.pop("_renpyvita", None)


if __name__ == "__main__":
    unittest.main()
