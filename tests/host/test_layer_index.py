"""The layer index for Ren'Py 7 layered images (runtime/python/vita_launcher.py,
LAYERED_FAST_7, TEST_REPORT 7da), against Ren'Py 7.8.7's own layered image
code: the `python early in layeredimage` block of the pinned
renpy/common/00layeredimage.rpy, executed here with stand-ins for the
displayables it builds (Fixed records its children).

For small images every set of attributes is tried; upstream's
LayeredImage._duplicate and the indexed one must ask for the same layers, in
the same order, and find the same unknown attributes; _choose_attributes must
answer the same. Summertime Saga's real images are checked on the host twin
(run_host_twin7.py, TWIN_LAYER_CHECK=1).

    PYTHONPATH=. python3 -m unittest tests.host.test_layer_index
"""

import itertools
import os
import sys
import textwrap
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"
RENPY7_SRC = Path(os.environ.get("RENPYVITA_RENPY7_SRC", str(Path(__file__).resolve().parents[3] / "build-cpython" / "r7" / "renpy-src")))
LAYERED = RENPY7_SRC / "renpy" / "common" / "00layeredimage.rpy"


def load_launcher():
    ns = {"__name__": "vita_launcher_layer_index_test"}
    exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
    return ns


class Fixed(object):
    def __init__(self, *children, **kwargs):
        self.children = list(children)
        self.kwargs = kwargs

    def add(self, d):
        self.children.append(d)


class Img(object):
    """A layer's displayable; duplicating gives a copy that remembers it."""

    _duplicatable = False

    def __init__(self, name, duplicatable=False):
        self.name = name
        self._duplicatable = duplicatable

    def _duplicate(self, args):
        return ("dup", self.name)

    def __repr__(self):
        return "Img(%r)" % (self.name,)


class Wrapped(object):
    """At(...) or Transform(...) of a displayable."""

    _duplicatable = False

    def __init__(self, kind, child, extra):
        self.kind, self.child, self.extra = kind, child, extra

    def __repr__(self):
        return "%s(%r, %r)" % (self.kind, self.child, self.extra)


def load_upstream():
    """store.layeredimage of Ren'Py 7.8.7, on stand-ins."""
    text = LAYERED.read_text("utf-8")
    start = text.index("python early in layeredimage:\n") + len("python early in layeredimage:\n")
    block = textwrap.dedent(text[start:])
    store = types.ModuleType("store")
    store.Fixed = Fixed
    store.Transform = lambda child=None, **kw: Wrapped("transform", child, tuple(sorted(kw.items())))
    store.At = lambda d, *at: Wrapped("at", d, at) if at else d
    store.Text = lambda *a, **k: ("text", a)
    store.ConditionSwitch = lambda *a, **k: Wrapped("switch", a, tuple(sorted(k.items())))
    store.Null = lambda *a, **k: None
    store.config = types.SimpleNamespace(layeredimage_offer_screen=False, developer=False,
                                         screen_width=1280, screen_height=720)
    store.eval = lambda expr: bool(store.flags.get(expr))
    store.flags = {}
    renpy = types.ModuleType("renpy")
    renpy.store = store
    renpy.atl = types.SimpleNamespace(PROPERTIES={"xpos": None, "zoom": None})
    renpy.sl2 = types.SimpleNamespace(slproperties=types.SimpleNamespace(
        position_property_names=["xalign"], box_property_names=["xfit", "yfit"]))
    renpy.easy = types.SimpleNamespace(to_list=lambda v: list(v) if isinstance(v, (list, tuple)) else ([] if v is None else [v]),
                                       displayable=lambda d: d)
    renpy.register_statement = lambda *a, **k: None
    renpy.displayable = lambda d: d
    renpy.list_images = lambda: []
    saved = dict((k, sys.modules.get(k)) for k in ("store", "renpy"))
    sys.modules["store"], sys.modules["renpy"] = store, renpy
    li = types.ModuleType("store.layeredimage")
    li.__dict__["renpy"] = renpy
    try:
        exec(compile(block, str(LAYERED), "exec"), li.__dict__)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    store.layeredimage = li
    return renpy, store, li


class Args(object):
    lint = True

    def __init__(self, args, sink):
        self.name = ("eve",)
        self.args = tuple(args)
        self.sink = sink

    def copy(self):
        return Args(self.args, self.sink)

    def extraneous(self):
        self.sink.append(tuple(sorted(self.args)))


@unittest.skipUnless(LAYERED.exists(), "pinned Ren'Py 7 tree not found")
class TestLayerIndex(unittest.TestCase):

    lazy = False

    def setUp(self):
        self.renpy, self.store, self.li = load_upstream()
        self.ns = load_launcher()
        if self.lazy:
            sys.modules["renpy"] = self.renpy
            self.addCleanup(sys.modules.pop, "renpy", None)
            self.assertTrue(self.ns["install_lazy_layeredimage"](self.renpy))
        cls = self.li.LayeredImage
        self.up_dup = cls._duplicate
        self.up_choose = cls._choose_attributes
        self.assertTrue(self.ns["install_fast_layeredimage"](self.renpy))
        self.assertIsNot(cls._duplicate, self.up_dup)

    def make(self, **kwargs):
        li = self.li
        layers = [
            Img("body"),
            li.Attribute("outfit", "dress", Img("dress"), default=True),
            li.Attribute("outfit", "coat", Img("coat", duplicatable=True)),
            li.Attribute("outfit", "coat", Img("coat_back"), if_not=["sad"]),
            li.Attribute("face", "happy", Img("happy"), default=True),
            li.Attribute("face", "sad", Img("sad")),
            li.Attribute("face", "angry", Img("angry"), variant="red", if_any=["coat", "dress"]),
            li.Condition("rain", Img("wet")),
            li.ConditionGroup([li.Condition("night", Img("dark")), li.Condition("True", Img("light"))]),
            li.Attribute(None, "glasses", Img("glasses"), if_all=["dress"]),
            li.Attribute("hair", "long", Img("long"), default=True, at=["slow"]),
            li.Attribute("hair", "short", Img("short")),
        ]

        class Blink(li.Attribute):
            def get_displayable(self, attributes):
                return self.image if "happy" in attributes else None

        layers.append(Blink(None, "blink", Img("blink")))
        return li.LayeredImage(layers, format_function=lambda what, image, **kw: image, **kwargs)

    def run_both(self, image, combo):
        out = []
        for fn in (self.up_dup, self.li.LayeredImage._duplicate):
            sink = []
            try:
                rv = fn(image, Args(combo, sink))
                while isinstance(rv, Wrapped):
                    rv = rv.child
                kids = rv.children
                err = None
            except Exception as exc:  # noqa: BLE001 - compared
                kids, err = None, "%s: %s" % (type(exc).__name__, exc)
            out.append((repr(kids), sink, err))
        return out

    def all_combos(self, image):
        names = sorted(set(a.attribute for a in image.attributes)) + ["nosuch"]
        for k in range(0, 4):
            for c in itertools.combinations(names, k):
                yield c

    def test_every_attribute_set_shows_the_same_layers(self):
        image = self.make()
        n = errors = 0
        for flags in ({}, {"rain": True}, {"night": True, "rain": True}):
            self.store.flags = flags
            for combo in self.all_combos(image):
                up, fast = self.run_both(image, combo)
                self.assertEqual(up, fast, combo)
                n += 1
                errors += up[2] is not None
        self.assertGreater(n, 300)
        self.assertEqual(errors, 0)

    def test_attribute_function_and_variants(self):
        def af(attributes):
            rv = set(attributes)
            if "sad" in rv:
                rv.add("-dress")
                rv.add("red")
                rv.add("other")
            return rv

        image = self.make(attribute_function=af)
        unknown = 0
        for combo in self.all_combos(image):
            up, fast = self.run_both(image, combo)
            self.assertEqual(up, fast, combo)
            self.assertIsNone(up[2])
            unknown += bool(up[1])
        self.assertGreater(unknown, 0)

    def test_choose_attributes_is_the_same(self):
        image = self.make()
        names = sorted(set(a.attribute for a in image.attributes)) + ["nosuch"]
        for combo in self.all_combos(image):
            for optional in (None, [], ["sad", "coat", "nosuch"], names):
                res = []
                for fn in (self.up_choose, self.li.LayeredImage._choose_attributes):
                    try:
                        r = fn(image, "eve", combo, optional)
                        r = None if r is None else (r[:len(combo)], sorted(r[len(combo):]))
                    except Exception as exc:  # noqa: BLE001 - compared
                        r = "%s: %s" % (type(exc).__name__, exc)
                    res.append(r)
                self.assertEqual(res[0], res[1], (combo, optional))

    def test_layers_added_later_are_seen(self):
        image = self.make()
        self.run_both(image, ("sad",))
        image.add(self.li.Attribute("face", "wink", Img("wink")))
        up, fast = self.run_both(image, ("wink",))
        self.assertEqual(up, fast)
        self.assertIsNone(up[2])
        self.assertIn("wink", up[0])
        self.assertEqual(up[1], [])

    def test_the_copy_is_upstream_apart_from_the_walks(self):
        """LAYERED_FAST_7 is 7.8.7's _duplicate and _choose_attributes with
        three loops and one set replaced."""
        text = LAYERED.read_text("utf-8")
        s = text.index("        def _duplicate(self, args):")
        e = text.index("        def _list_attributes(self, tag, attributes):")
        dup = textwrap.dedent(text[s:e]).strip()
        s = text.index("        def _choose_attributes(self, tag, required, optional):")
        e = text.index("    class RawLayeredImage(object):")
        choose = textwrap.dedent(text[s:e]).strip()
        theirs = dup + "\n\n" + choose
        for old, new in (
            ("""    for a in self.attributes:

        unknown.discard(a.attribute)

        if a.default and (a.attribute not in banned):
            attributes.add(a.attribute)
""", """    index = _renpyvita_layer_index(self)
    unknown.difference_update(index.names)
    attributes.update([i for i in index.defaults if i not in banned])
"""),
            ("""        for a in self.attributes:

            unknown.discard(a.attribute)

            if a.variant:
                unknown.discard(a.variant)
""", """        unknown.difference_update(index.names)
        unknown.difference_update(index.variants)
"""),
            ("    for i in self.layers:\n", "    for i in index.layers(attributes):\n"),
            ("set(a.attribute for a in self.attributes)", "_renpyvita_layer_index(self).names"),
        ):
            self.assertEqual(theirs.count(old), 1, old)
            theirs = theirs.replace(old, new)
        self.assertEqual(self.ns["LAYERED_FAST_7"].strip(), theirs)


class TestLayerIndexLazy(TestLayerIndex):
    """The same with paging's lazy layered images (TEST_REPORT 7cx):
    default/variant behind class properties."""

    lazy = True


if __name__ == "__main__":
    unittest.main()
