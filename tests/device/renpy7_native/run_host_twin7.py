"""Run a renpy7_check.py function on the Ren'Py 7 host twin (D-068, R7-2).

    PYTHONHOME=r7/host-python2 r7/host-twin/python2-renpy7 -S -B \\
        tests/device/renpy7_native/run_host_twin7.py <r7 dir> <function>

python2-renpy7 (build_host_twin7.sh) has the native modules linked in, as
renpy7.bin does; -S keeps the stdlib site from running.

renpy7_check.py is executed as data, as renpy7.bin will on the device; the
function's lines are printed with the "engine:" prefix the device log uses.
The exit status is 0 only when the function reports ok.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

r7, func = sys.argv[1], sys.argv[2]
# renpy7.bin's interpreter has sys.argv == [""] (pyhost2.c), not a command
# line; Python 2 embedded has none at all unless the host sets it (device
# run B, TEST_REPORT 7cp).
sys.argv = [""]


def vita_dynload():
    """The host's compiled stdlib modules that the Vita's Python 2 also has
    (built in there: cross2/Modules/config.c), linked into one folder. The
    host's others are not importable, as on the device: with the host's
    _ctypes, Ren'Py 7's guarded `from ctypes import cdll` (nvdrs, at
    display start) reached libffi, which aborts Python 2.7's ctypes; on the
    Vita that import fails and Ren'Py carries on."""
    import re
    cfg = open(os.path.join(r7, "cross2", "Modules", "config.c")).read()
    vita = set(re.findall(r'\{"(\w+)", init\w+\}', cfg))
    src = os.path.join(r7, "host-python2", "lib", "python2.7", "lib-dynload")
    dst = os.path.join(r7, "host-twin", "lib-dynload-vita")
    if not os.path.isdir(dst):
        os.makedirs(dst)
        for f in sorted(os.listdir(src)):
            if f.split(".")[0] in vita:
                os.symlink(os.path.join(src, f), os.path.join(dst, f))
    return dst


# The device's sys.path: renpy7.zip (the engine's Python, pack_renpy7_zip.sh),
# python27.zip (stdlib, Python 2 packages, our site), then the compiled
# stdlib modules the Vita has. The same zips renpy7.bin ships. Modules the
# interpreter already loaded from the host's stdlib at start-up stay loaded.
sys.path[:] = [os.path.join(r7, "renpy7.zip"), os.path.join(r7, "python27.zip"), vita_dynload()]
for _name in [n for n in sys.modules if n == "site"]:
    del sys.modules[_name]

# The Vita's Python 2 has no fcntl (newlib has no sys/ioctl.h).
sys.modules["fcntl"] = None

# renpy7.bin's site module (runtime/python2/site.py: upstream's site2.py cut
# to the Vita, in python27.zip), imported before anything else as on the
# device; the twin runs with -S so the host stdlib's never runs.
import site  # noqa: E402 - python27.zip's, as on the device

native = []
for line in open(os.path.join(r7, "host-twin", "modules.txt")):
    native.append(line.strip().split("\t")[0])

ns = {"__name__": "__main__"}
exec(compile(open(os.path.join(REPO, "runtime", "python2", "renpy7_check.py")).read(), "renpy7_check.py", "exec"), ns)
def ensure_base(base):
    """The device's layout: <base>/renpy.py and <base>/renpy/common from the
    pinned 7.8.7 tree (copied once; Ren'Py compiles common's .rpyc there)."""
    import shutil
    if not os.path.isdir(os.path.join(base, "renpy", "common")):
        os.makedirs(os.path.join(base, "renpy"))
        shutil.copytree(os.path.join(r7, "renpy-src", "renpy", "common"), os.path.join(base, "renpy", "common"))
        shutil.copy(os.path.join(r7, "renpy-src", "renpy.py"), base)


def install_fake_host():
    """Stand-in for renpy7.bin's _renpyvita: live log lines to stdout (fd 1:
    Ren'Py redirects sys.stdout into its own log), heartbeat a no-op."""
    import types
    fake = types.ModuleType("_renpyvita")
    fake.log = lambda msg: os.write(1, ("engine: " + msg + "\n").encode("utf-8", "replace")
                                    if not isinstance(msg, bytes) else b"engine: " + msg + b"\n")
    fake.heartbeat = lambda: None

    def listdir_types(path):
        """pyhost2.c's, from os.listdir and a stat (the device reads the
        type from sceIoDread instead)."""
        if isinstance(path, unicode):
            path = path.encode("utf-8")
        return [(n, os.path.isdir(os.path.join(path, n))) for n in os.listdir(path)]

    fake.listdir_types = listdir_types

    if os.environ.get("TWIN_HEAP_INFO") == "1":
        def heap_info():
            """pyhost2.c's (heap bytes, bytes in use, big-heap mode), from
            this process's resident memory in a pretend 8 GiB heap: for the
            free_memory collection choice (TEST_REPORT 7db)."""
            for line in open("/proc/self/status"):
                if line.startswith("VmRSS:"):
                    return (8 << 30, int(line.split()[1]) * 1024, True)
            return (8 << 30, 0, True)

        fake.heap_info = heap_info
        # pyhost2.c's gpu_free: a VRAM pool with 64 MiB free.
        fake.gpu_free = lambda: (64 << 20, 8 << 20)
    sys.modules["_renpyvita"] = fake
    return fake


def install_autoplay(steps, shots, log):
    """TWIN_AUTOPLAY=<steps>: play the game unattended through Ren'Py's own
    config.periodic_callbacks (main thread, inside the event loop, where a
    click's action runs). At the main menu: a screenshot, then Start(). Then
    once a second: the first choice of a choice screen, otherwise a
    "dismiss" event (advance); a screenshot every 5 steps; quit after
    `steps`. Screenshots go to `shots`."""
    import renpy
    state = {"phase": "menu", "n": 0, "last": 0.0, "waited": 0}

    def shot(name):
        try:
            renpy.exports.screenshot(os.path.join(shots, name))
            log("autoplay: screenshot %s" % name)
        except Exception as exc:
            log("autoplay: screenshot %s failed: %r" % (name, exc))

    def start_button(screen):
        """The action of the first button on `screen` whose action is, or
        contains, a Start action."""
        found = []

        def is_start(a):
            return type(a).__name__ == "Start"

        def visit(d):
            action = getattr(d, "action", None)
            if action is not None and not found:
                actions = action if isinstance(action, (list, tuple)) else [action]
                if any(is_start(a) for a in actions):
                    found.append(action)

        if screen is not None:
            screen.visit_all(visit)
        return found[0] if found else None

    alloc_sites = {}

    def count_alloc_sites(names):
        """TWIN_ALLOC_SITES=module.Class,... (TEST_REPORT 7cx): counts, per
        class, the game line that created each instance (the first frame
        outside the engine), reported with the memory."""
        import importlib

        def make(orig, counts):
            def wrapped(self, *a, **k):
                f = sys._getframe(1)
                site = None
                depth = 0
                while f is not None and depth < 12:
                    depth += 1
                    fn = f.f_code.co_filename
                    if not fn.startswith("app0:/"):
                        site = "%s:%d" % (fn, f.f_lineno)
                        if not fn.startswith("renpy/common"):
                            break
                    f = f.f_back
                if site is None or "renpy.py:" in site:
                    # Created by the engine itself: name its call chain.
                    f = sys._getframe(1)
                    chain = []
                    while f is not None and len(chain) < 6:
                        chain.append("%s:%s" % (f.f_code.co_filename.rsplit("/", 1)[-1], f.f_code.co_name))
                        f = f.f_back
                    site = " < ".join(chain)
                counts[site] = counts.get(site, 0) + 1
                return orig(self, *a, **k)
            return wrapped

        for full in names:
            modname, _, clsname = full.rpartition(".")
            cls = getattr(importlib.import_module(modname), clsname)
            cls.__init__ = make(cls.__init__, alloc_sites.setdefault(full, {}))

    def report_alloc_sites():
        for full, counts in alloc_sites.items():
            top = sorted(counts.items(), key=lambda kv: -kv[1])[:10]
            log("autoplay: %s created %d times; sites: %s" % (
                full, sum(counts.values()), ", ".join("%s %d" % kv for kv in top)))

    def report_leaf_owners(objs, everything):
        """TWIN_LEAF_OWNERS=1 (TEST_REPORT 7cy): for a sample of unicode
        strings, tuples and lists, what holds them (the referrer's type, or
        for a dict, the owner the dict belongs to)."""
        import gc
        import random
        import types as _types
        owner_of = {}
        for o in objs:
            if isinstance(o, _types.ModuleType):
                owner_of[id(o.__dict__)] = "module " + o.__name__
                continue
            try:
                d = object.__getattribute__(o, "__dict__")
                if type(d) is dict:
                    owner_of[id(d)] = type(o).__name__
            except Exception:
                pass
        for kind in (unicode, tuple, list):
            pool = [o for o in everything if type(o) is kind]
            total = sum(sys.getsizeof(o) for o in pool)
            random.seed(1)
            sample = random.sample(pool, min(300, len(pool)))
            holders = {}
            for o in sample:
                refs = [r for r in gc.get_referrers(o) if r is not pool and r is not sample and r is not everything
                        and r is not objs and not isinstance(r, _types.FrameType)]
                if not refs:
                    key = "(untracked holder)"
                else:
                    r = refs[0]
                    if type(r) is dict or isinstance(r, dict):
                        key = "dict of " + owner_of.get(id(r), "%s(%d)" % (type(r).__name__, len(r)))
                    else:
                        key = type(r).__name__
                holders[key] = holders.get(key, 0) + 1
            top = sorted(holders.items(), key=lambda kv: -kv[1])[:8]
            log("autoplay: %s: %d objects, %.0f MB (64-bit); a sample of %d is held by: %s" % (
                kind.__name__, len(pool), total / 1048576.0, len(sample), ", ".join("%s %d" % kv for kv in top)))

    def report_dict_owners(objs):
        """TWIN_DICT_OWNERS=1 (TEST_REPORT 7cw): who holds the dicts.
        Instance __dict__s summed by class, module globals by module, the
        rest: the largest few with what refers to them."""
        import gc
        import types as _types

        def size32(d):
            return int(sys.getsizeof(d) * 0.55)

        owned = {}
        owner_of = {}
        for o in objs:
            if isinstance(o, _types.ModuleType):
                d = getattr(o, "__dict__", None)
                if d is not None:
                    owner_of[id(d)] = "module " + o.__name__
                continue
            if isinstance(o, type):
                continue
            try:
                d = object.__getattribute__(o, "__dict__")
            except Exception:
                continue
            if type(d) is dict:
                owner_of[id(d)] = "instances of " + type(o).__module__ + "." + type(o).__name__
        loose = []
        for o in objs:
            if type(o) is not dict:
                continue
            key = owner_of.get(id(o))
            if key is None:
                loose.append(o)
                key = "other dicts"
            owned[key] = owned.get(key, 0) + size32(o)
        top = sorted(owned.items(), key=lambda kv: -kv[1])[:15]
        log("autoplay: dict owners (32-bit MB): %s" % ", ".join("%s %.1f" % (k, v / 1048576.0) for k, v in top))
        counts = {}
        for o in objs:
            if type(o) is not dict and not isinstance(o, _types.ModuleType):
                try:
                    if type(object.__getattribute__(o, "__dict__")) is dict:
                        n = type(o).__module__ + "." + type(o).__name__
                        counts[n] = counts.get(n, 0) + 1
                except Exception:
                    pass
        shapes = {}
        for o in objs:
            n = type(o).__name__
            if n in ("Attribute", "Image"):
                try:
                    d = object.__getattribute__(o, "__dict__")
                except Exception:
                    continue
                key = (n, tuple(sorted(d.keys())), sys.getsizeof(d))
                shapes[key] = shapes.get(key, 0) + 1
        for key, count in sorted(shapes.items(), key=lambda kv: -kv[1])[:6]:
            log("autoplay: instance dict shape %s x%d: %d bytes, keys %r" % (key[0], count, key[2], key[1]))
        values = {}
        for o in objs:
            if type(o).__name__ == "Image" and type(o).__module__ == "renpy.display.im":
                for k, v in object.__getattribute__(o, "__dict__").items():
                    if k in ("filename", "identity"):
                        continue
                    r = repr(v)[:40] if not hasattr(v, "__dict__") else type(v).__name__
                    values.setdefault(k, {})
                    values[k][r] = values[k].get(r, 0) + 1
        for k, vs in sorted(values.items()):
            log("autoplay: im.Image %s values: %s" % (k, sorted(vs.items(), key=lambda kv: -kv[1])[:3]))
        log("autoplay: most numerous instances: %s" % ", ".join(
            "%s %d" % kv for kv in sorted(counts.items(), key=lambda kv: -kv[1])[:12]))
        loose.sort(key=lambda d: -len(d))
        for d in loose[:6]:
            refs = [r for r in gc.get_referrers(d) if r is not loose and r is not objs]
            desc = []
            for r in refs[:3]:
                if isinstance(r, dict):
                    keys = [k for k, v in r.items() if v is d][:2]
                    desc.append("dict key %r (%s)" % (keys, owner_of.get(id(r), "dict of %d" % len(r))))
                else:
                    desc.append(type(r).__name__)
            sample = list(d.items())[:2]
            log("autoplay: large dict of %d entries (e.g. %s) held by %s" % (
                len(d), repr(sample)[:120], "; ".join(desc)))

    def report_memory():
        """Once, after the script is loaded and init has run: the process's
        memory and Python's live objects (64-bit host; the Vita is 32-bit)."""
        import gc
        status = dict(l.split(":", 1) for l in open("/proc/self/status") if ":" in l)
        objs = gc.get_objects()
        log("autoplay: memory after init: VmRSS%s, VmHWM%s, %d gc objects" % (
            status["VmRSS"].strip(" \n"), status["VmHWM"].strip(" \n"), len(objs)))
        if os.environ.get("TWIN_MEMORY_DETAIL") != "1":
            return
        # Python heap estimate for the Vita's 32-bit Python 2: every live
        # object (gc-tracked ones and the untracked str/unicode/int/float
        # they reference), each at its 32-bit size: exact for the common
        # leaf types, ~0.55 of the 64-bit size for pointer-sized structures.
        seen = set(id(o) for o in objs)
        stack = list(objs)
        total64 = total32 = 0
        by_type = {}
        i = 0
        while i < len(stack):
            o = stack[i]
            i += 1
            try:
                s64 = sys.getsizeof(o)
            except Exception:
                s64 = 0
            if type(o) is str:
                s32 = 21 + len(o)
            elif type(o) is unicode:
                s32 = 24 + 2 * (len(o) + 1)
            elif type(o) in (int, bool):
                s32 = 12
            elif type(o) is float:
                s32 = 16
            else:
                s32 = int(s64 * 0.55)
            s32 = (s32 + 7) & ~7  # obmalloc's 8-byte classes
            total64 += s64
            total32 += s32
            name = type(o).__name__
            by_type[name] = by_type.get(name, 0) + s32
            for r in gc.get_referents(o):
                if id(r) not in seen and not gc.is_tracked(r):
                    seen.add(id(r))
                    stack.append(r)
        if os.environ.get("TWIN_DICT_OWNERS") == "1":
            report_dict_owners(objs)
        if os.environ.get("TWIN_LEAF_OWNERS") == "1":
            report_leaf_owners(objs, stack)
        report_alloc_sites()
        top = sorted(by_type.items(), key=lambda kv: -kv[1])[:8]
        log("autoplay: Python objects %d: %.0f MB here (64-bit), about %.0f MB on the Vita (32-bit); top: %s" % (
            len(stack), total64 / 1048576.0, total32 / 1048576.0,
            ", ".join("%s %.0f" % (k, v / 1048576.0) for k, v in top)))

    def check_layers():
        """TWIN_LAYER_CHECK=1 (TEST_REPORT 7da): every layered image of the
        game, shown with sampled attribute sets through upstream's
        LayeredImage._duplicate/_choose_attributes and through the
        launcher's index: the same layers chosen (in order), the same
        unknown attributes, the same choices; and the time of each."""
        import random
        import time
        li = renpy.store.layeredimage
        cls = li.LayeredImage
        if not getattr(cls, "_renpyvita_fast", False):
            log("autoplay: layer check: index not installed")
            return
        up_dup, up_choose = cls._renpyvita_upstream_duplicate, cls._renpyvita_upstream_choose_attributes
        fast_dup, fast_choose = cls.__dict__["_duplicate"], cls.__dict__["_choose_attributes"]
        images = []
        seen = set()
        for name, d in renpy.display.image.images.items():
            if isinstance(d, cls) and id(d) not in seen:
                seen.add(id(d))
                images.append((name, d))
        class Args(object):
            lint = True

            def __init__(self, name, args, sink):
                self.name, self.args, self.sink = name, args, sink

            def copy(self):
                return Args(self.name, self.args, self.sink)

            def extraneous(self):
                self.sink.append(tuple(sorted(self.args)))

        # The real Fixed/At/Transform: paging's lazy layers build their
        # displayables when first shown, here too (a stand-in Transform
        # gave both versions broken layers, differently).
        rnd = random.Random(7)
        combos_n = mismatches = 0
        t_up = t_fast = 0.0
        biggest = (0, None)
        try:
            for name, d in images:
                names = sorted(set(a.attribute for a in d.attributes))
                if len(names) > biggest[0]:
                    biggest = (len(names), " ".join(name))
                step = max(1, len(names) // 120)
                combos = [()] + [(n,) for n in names[::step]] + [("renpyvita_no_such",)]
                groups = {}
                for a in d.attributes:
                    groups.setdefault(a.group, []).append(a.attribute)
                glist = list(groups.values())
                for _ in range(60):
                    k = rnd.randint(2, 5)
                    combos.append(tuple(rnd.choice(g) for g in rnd.sample(glist, min(k, len(glist)))))
                    combos.append(tuple(rnd.sample(names, min(k, len(names)))))
                record = []

                def rec_layer(i, layer):
                    orig = type(layer).get_displayable

                    def get_displayable(attributes):
                        r = orig(layer, attributes)
                        if r is not None:
                            record.append((i, id(r)))
                        return r
                    return get_displayable

                for i, layer in enumerate(d.layers):
                    layer.__dict__["get_displayable"] = rec_layer(i, layer)
                try:
                    for combo in combos:
                        out = []
                        for fn in (up_dup, fast_dup):
                            del record[:]
                            sink = []
                            try:
                                fn(d, Args(name, combo, sink))
                                err = None
                            except Exception as exc:  # noqa: BLE001 - compared below
                                err = "%s: %s" % (type(exc).__name__, exc)
                            out.append((list(record), sink, err))
                        opt = rnd.sample(names, min(4, len(names))) + ["renpyvita_no_such"]
                        for o in (None, opt):
                            ch = []
                            for fn in (up_choose, fast_choose):
                                try:
                                    ch.append(fn(d, name[0], combo, o))
                                except Exception as exc:  # noqa: BLE001 - compared below
                                    ch.append("%s: %s" % (type(exc).__name__, exc))
                            if ch[0] != ch[1]:
                                mismatches += 1
                                log("autoplay: layer check: %s %r choose(%r) upstream %r, index %r" % (
                                    " ".join(name), combo, o, ch[0], ch[1]))
                        combos_n += 1
                        if out[0] != out[1]:
                            mismatches += 1
                            if mismatches <= 10:
                                log("autoplay: layer check: %s %r: upstream %r, index %r" % (
                                    " ".join(name), combo, out[0], out[1]))
                finally:
                    for layer in d.layers:
                        layer.__dict__.pop("get_displayable", None)
                # Timing, without the recording wrappers.
                for fn in (up_dup, fast_dup):
                    t0 = time.time()
                    for combo in combos:
                        try:
                            fn(d, Args(name, combo, []))
                        except Exception:  # noqa: BLE001 - compared above
                            pass
                    if fn is up_dup:
                        t_up += time.time() - t0
                    else:
                        t_fast += time.time() - t0
        finally:
            pass
        log("autoplay: layer check: %d layered images, %d attribute sets, %d mismatches; "
            "upstream %.3f s, index %.3f s (largest: %s, %d attributes)" % (
                len(images), combos_n, mismatches, t_up, t_fast, biggest[1], biggest[0]))

    def layer_timing():
        """TWIN_LAYER_TIMING=1 (TEST_REPORT 7da): the same measurement as
        the Ren'Py 8 experiment's probe: every layered image shown with ()
        + sampled single attributes + an unknown one, Fixed/At/Transform
        stubbed, through upstream's _duplicate and through the index.
        Without paging (eager layers: the stubs build nothing)."""
        import time
        li = renpy.store.layeredimage
        cls = li.LayeredImage
        ns = li.__dict__

        class Rec(object):
            def __init__(self, *a, **k):
                self.children = list(a)

            def add(self, d):
                self.children.append(d)

        class Args(object):
            lint = False

            def __init__(self, name, args):
                self.name, self.args = name, args

        fns = [("upstream", getattr(cls, "_renpyvita_upstream_duplicate", cls.__dict__["_duplicate"]))]
        if getattr(cls, "_renpyvita_fast", False):
            fns.append(("index", cls.__dict__["_duplicate"]))
        saved = dict((k, ns[k]) for k in ("Fixed", "At", "Transform"))
        ns["Fixed"] = Rec
        ns["At"] = lambda rv, *at: rv
        ns["Transform"] = lambda child=None, **kw: child
        seen = set()
        n = calls = attrs_total = 0
        times = dict((k, 0.0) for k, _ in fns)
        try:
            for name, d in renpy.display.image.images.items():
                if not isinstance(d, cls) or id(d) in seen:
                    continue
                seen.add(id(d))
                n += 1
                names = sorted(set(a.attribute for a in d.attributes))
                attrs_total += len(d.attributes)
                step = max(1, len(names) // 120)
                combos = [()] + [(x,) for x in names[::step]] + [("renpyvita_no_such",)]
                for k, fn in fns:
                    t0 = time.time()
                    for c in combos:
                        try:
                            fn(d, Args(name, c))
                        except Exception:  # noqa: BLE001 - timing only
                            pass
                    times[k] += time.time() - t0
                calls += len(combos)
        finally:
            ns.update(saved)
        log("autoplay: layer timing: %d layered images, %d attributes, %d shows: %s" % (
            n, attrs_total, calls, ", ".join("%s _duplicate %.3f s" % (k, times[k]) for k, _ in fns)))

    def autoplay():
        import time
        if not state.get("reported"):
            state["reported"] = True
            report_memory()
            if os.environ.get("TWIN_LAYER_CHECK") == "1":
                check_layers()
            if os.environ.get("TWIN_LAYER_TIMING") == "1":
                layer_timing()
            if os.environ.get("TWIN_PHYSICAL"):
                # The Vita's screen ("960x544"): the game then draws at the
                # device's pixels per game pixel.
                size = tuple(int(v) for v in os.environ["TWIN_PHYSICAL"].split("x"))
                renpy.exports.set_physical_size(size)
                log("autoplay: window resized to %dx%d" % size)
        now = time.time()
        if now - state["last"] < 1.0:
            return
        state["last"] = now
        def run(action):
            # A button's action; its value ends the interaction, as a click
            # does (a menu choice returns the chosen item: TEST_REPORT 7cw).
            value = renpy.display.behavior.run(action)
            if value is not None:
                renpy.exports.end_interaction(value)
            return value
        if state["phase"] == "menu" and state.get("menu_seen", 0) >= 3 and \
                renpy.exports.get_screen("main_menu") is None:
            state["phase"] = "play"
        if state["phase"] == "menu":
            state["waited"] += 1
            if renpy.exports.get_screen("main_menu") is None:
                state["menu_seen"] = 0
                # A menu before the main menu (Butterfly Soup asks for the
                # language in its splash screen): TWIN_FIRST_CHOICE picks
                # the item with that caption, else the first.
                choice = renpy.exports.get_screen("choice")
                items = (choice.scope.get("items") or []) if choice is not None else []
                if items:
                    want = os.environ.get("TWIN_FIRST_CHOICE")
                    pick = [i for i in items if want and want in (i.caption or "")] or items
                    log("autoplay: menu before the main menu: %r (of %r)" % (pick[0].caption,
                                                                          [i.caption for i in items]))
                    if os.environ.get("TWIN_CALL_TRACE"):
                        # Every Python call from here on, unbuffered: the
                        # last lines locate a native crash (no debugger here).
                        trace = open(os.environ["TWIN_CALL_TRACE"], "w", 0)
                        import threading

                        def tracer(frame, event, arg):
                            if event == "call":
                                trace.write("%s %s:%d %s\n" % (threading.current_thread().name,
                                                                 frame.f_code.co_filename,
                                                                 frame.f_lineno, frame.f_code.co_name))
                            return None
                        sys.settrace(tracer)
                        threading.settrace(tracer)
                    run(pick[0].action)
                    return
                renpy.exports.queue_event("dismiss")  # splash screens
                return
            # Let the menu's own transition finish; Start() during it is lost.
            state["menu_seen"] = state.get("menu_seen", 0) + 1
            if state["menu_seen"] < 3:
                return
            if state["menu_seen"] == 3:
                shot("main_menu.png")
            if state["menu_seen"] % 3 == 0:
                # The game's own start button (Echo's runs Start("saturday"),
                # not label start), else Start().
                action, where = start_button(renpy.exports.get_screen("main_menu")), "the menu's start button"
                if action is None:
                    action, where = renpy.store.Start(), "Start()"
                log("autoplay: main menu after %d s; %s" % (state["waited"], where))
                run(action)
            return
        state["n"] += 1
        if state["n"] == 1:
            log("autoplay: in the game")
        if os.environ.get("TWIN_OVERLAY") == "1" and state["n"] in (3, 4, 5):
            # Select, as the launcher's pad map turns it into: the overlay
            # opens (invoke_in_new_context), shows, and Circle closes it.
            if state["n"] == 3:
                log("autoplay: Select (overlay event)")
                renpy.exports.queue_event("renpyvita_overlay")
            elif state["n"] == 4:
                shown = renpy.exports.get_screen("_renpyvita_overlay") is not None
                log("autoplay: overlay screen shown: %s" % shown)
                shot("overlay.png")
                renpy.exports.queue_event("game_menu")
            else:
                log("autoplay: overlay screen after Circle: %s" % (renpy.exports.get_screen("_renpyvita_overlay")
                                                                   is not None))
            return
        if os.environ.get("TWIN_SAVE_LOAD") == "1" and state["n"] in (12, 16, 20):
            # Save, roll back, load (script paging finds statements by name
            # through their files: TEST_REPORT 7cw).
            if state["n"] == 12:
                renpy.exports.save("twin-paging", "twin")
                state["saved_at"] = renpy.game.context().current
                log("autoplay: saved at %r" % (state["saved_at"],))
            elif state["n"] == 16:
                log("autoplay: rollback from %r" % (renpy.game.context().current,))
                renpy.exports.rollback(force=True)
            else:
                log("autoplay: loading the save from step 12")
                renpy.exports.load("twin-paging")
            return
        if state["n"] == 21 and state.get("saved_at") is not None:
            log("autoplay: after the load at %r (saved at %r)" % (renpy.game.context().current, state["saved_at"]))
        if os.environ.get("TWIN_SAVE_MENU") == "1" and state["n"] in (6, 8, 9):
            # The game menu (Escape / the Vita's menu button): the device
            # powered off opening it in Lake of Voices (TEST_REPORT 7cv).
            if state["n"] == 6:
                log("autoplay: game menu (event)")
                renpy.exports.queue_event("game_menu")
            elif state["n"] == 8:
                log("autoplay: game menu screens: %s" % sorted(
                    s for s in ("save", "load", "preferences", "game_menu", "navigation")
                    if renpy.exports.get_screen(s) is not None))
                shot("game_menu.png")
                # Image textures held now: their bytes, and what VitaGL
                # allocates for them with mipmaps on (it builds the chain at
                # power-of-two sizes, pinned gpu_alloc_mipmaps).
                def po2(v):
                    n = 1
                    while n < v:
                        n *= 2
                    return n
                count, plain, chained = 0, 0, 0
                for ce in list(renpy.display.im.cache.cache.values()):
                    tex = ce.texture
                    if tex is None or not hasattr(tex, "get_size"):
                        continue
                    w, h = tex.get_size()
                    count += 1
                    plain += w * h * 4
                    chained += po2(w) * po2(h) * 4 * 4 // 3
                log("autoplay: image textures at the game menu: %d, %.1f MiB (with VitaGL mip chains %.1f MiB); "
                    "config.max_mipmap_level %r" % (count, plain / 1048576.0, chained / 1048576.0,
                                                    renpy.config.max_mipmap_level))
                renpy.exports.queue_event("game_menu")
            return
        if state["n"] % 5 == 0:
            shot("step%03d.png" % state["n"])
        choice = renpy.exports.get_screen("choice")
        if choice is not None:
            items = choice.scope.get("items") or []
            if items:
                log("autoplay: step %d, choice %r" % (state["n"], items[0].caption))
                run(items[0].action)
                return
        if state["n"] >= steps:
            shot("last.png")
            pager = getattr(renpy.game.script, "_renpyvita_pager", None)
            if pager is not None:
                log("autoplay: paging %r; %d files loaded (%.1f MB estimated)" % (
                    pager.stats, len(pager.resident), pager.resident_cost() / 1048576.0))
            report_memory()
            log("autoplay: %d steps done; quitting" % state["n"])
            renpy.exports.quit()
        renpy.exports.queue_event("dismiss")

    # Added when import_all() ends, after its snapshot of every module
    # (renpy.Backup pickles module variables; a closure cannot be pickled).
    orig_init = renpy.Backup.__init__

    def init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        renpy.config.periodic_callbacks.append(autoplay)
        if os.environ.get("TWIN_ALLOC_SITES"):
            count_alloc_sites(os.environ["TWIN_ALLOC_SITES"].split(","))

    renpy.Backup.__init__ = init


if func in ("boot_game", "compile_modules", "play"):
    # boot_game: a fresh copy of the Ren'Py 7 boot fixture; compile_modules:
    # the host step that compiles renpy/common's .rpym (the fixture of that
    # name, shared with Ren'Py 8); play: the game in TWIN_GAME, in place. All
    # through the launcher's boot_game(), as renpy7.bin runs them. Never
    # after run_engine_import in one process: upstream's import_all() is not
    # idempotent (D-038).
    import shutil
    twin = os.path.join(r7, "host-twin")
    base = os.path.join(twin, "base")
    ensure_base(base)
    if func != "play":
        fixture = "boot_game7" if func == "boot_game" else "compile_modules"
        game = os.path.join(twin, "games", fixture)
        if os.environ.get("TWIN_KEEP_GAME") != "1" or not os.path.isdir(game):
            shutil.rmtree(game, ignore_errors=True)
            shutil.copytree(os.path.join(REPO, "tests", "fixtures", fixture), game)
    else:
        game = os.environ["TWIN_GAME"]
    fake = install_fake_host()
    if os.environ.get("TWIN_COUNT_ISFILE") == "1":
        # How often the game folder is probed (TEST_REPORT 7db: each one is
        # a slow stat on the Vita's memory card); printed with the result.
        import posixpath
        _isfile = posixpath.isfile
        ISFILE_CALLS = [0]

        def counting_isfile(path):
            ISFILE_CALLS[0] += 1
            return _isfile(path)
        posixpath.isfile = counting_isfile

    if os.environ.get("TWIN_AUTOPLAY"):
        shots = os.path.join(twin, "shots")
        shutil.rmtree(shots, ignore_errors=True)
        os.makedirs(shots)
        install_autoplay(int(os.environ["TWIN_AUTOPLAY"]), shots, fake.log)
    lns = {"__name__": "vita_launcher"}
    exec(compile(open(os.path.join(REPO, "runtime", "python", "vita_launcher.py"), "rb").read(),
                 "vita_launcher.py", "exec"), lns)
    if os.environ.get("TWIN_PROFILE"):
        # cProfile of the whole run into TWIN_PROFILE (TEST_REPORT 7dc); the
        # host's compiled _lsprof, which the Vita build does not have.
        sys.path.append(os.path.join(r7, "host-python2", "lib", "python2.7", "lib-dynload"))
        import cProfile
        prof = cProfile.Profile()
        result = prof.runcall(lns["boot_game"], base, game, os.path.join(twin, "data"),
                              fixture=(func == "boot_game"))
        prof.dump_stats(os.environ["TWIN_PROFILE"])
    else:
        result = lns["boot_game"](base, game, os.path.join(twin, "data"), fixture=(func == "boot_game"))
    for m in result.get("marks", []):
        result["lines"].append("mark: " + m)
elif func in ("run_boot_fixture", "run_game"):
    # The device's entry points (renpy7.bin -> renpy7_check.py) under the
    # device's path model: a sandbox whose folders are literally "app0:"
    # (the VPK: vita_launcher.py, r7/ = the staged engine data) and
    # "ux0:data", entered as cwd, with the launcher's device-path rules
    # installed, as run_host_twin.py does for Ren'Py 8.
    import shutil
    root = os.path.join(r7, "host-twin", "vita-root")
    shutil.rmtree(root, ignore_errors=True)
    app0 = os.path.join(root, "app0:")
    shutil.copytree(os.path.join(r7, "engine-data"), os.path.join(app0, "r7"))
    shutil.copy(os.path.join(REPO, "runtime", "python", "vita_launcher.py"), app0)
    os.makedirs(os.path.join(root, "ux0:data", "RenPy-Vita", "games"))
    os.chdir(root)
    install_fake_host()
    # The device's path rules: is_vita_paths() is false here (the host's cwd
    # starts with "/"), so install them as the device's launcher would.
    lns = {"__name__": "vita_launcher"}
    exec(compile(open("app0:/vita_launcher.py", "rb").read(), "vita_launcher.py", "exec"), lns)
    lns["install_vita_paths"]()
    import posixpath
    assert posixpath.isabs("app0:/r7") and posixpath.join("app0:/r7", "renpy") == "app0:/r7/renpy"
    ns = {"__name__": "__renpyvita__"}
    exec(compile(open(os.path.join(REPO, "runtime", "python2", "renpy7_check.py"), "rb").read(),
                 "renpy7_check.py", "exec"), ns)
    if func == "run_boot_fixture":
        result = ns["run_boot_fixture"]()
    else:
        # A user's game as the picker hands it over: a folder with a space
        # and a non-ASCII letter, run in place (the Ren'Py 7 fixture here).
        user_game = u"ux0:data/RenPy-Vita/games/Boot Fixture \u00e9"
        shutil.copytree(os.path.join(REPO, "tests", "fixtures", "boot_game7"), user_game.encode("utf-8"))
        result = ns["run_game"](user_game)
        result["lines"].append("game folder after the run: %s" % sorted(os.listdir(user_game.encode("utf-8"))))
elif func == "prepare":
    # The PC preparation (tools/renpy7_prepare.py, D-073) on the twin's
    # engine instead of renpy.org's SDK: TWIN_GAME, TWIN_PREPARE_OUT,
    # TWIN_PREPARE_WORK.
    twin = os.path.join(r7, "host-twin")
    base = os.path.join(twin, "base")
    ensure_base(base)
    pns = {"__name__": "renpy7_prepare", "__file__": os.path.join(REPO, "tools", "renpy7_prepare.py")}
    exec(compile(open(pns["__file__"], "rb").read(), pns["__file__"], "exec"), pns)
    code = pns["main"](["--renpy", base, "--game", os.environ["TWIN_GAME"], "--out", os.environ["TWIN_PREPARE_OUT"],
                        "--work", os.environ["TWIN_PREPARE_WORK"]])
    result = {"ok": code == 0, "lines": ["prepare: exit code %d" % code]}
elif func == "run_python":
    # A host test's script (TWIN_PYTHON), after the engine is imported as on
    # the device; it leaves its outcome in `result`, as run_host_twin.py's
    # run_python does for Ren'Py 8 (tests/host/test_render_canvas_half.py).
    result = ns["run_engine_import"](native)
    if result["ok"]:
        path = os.environ["TWIN_PYTHON"]
        tns = {"__name__": "__twin_test__", "__file__": path}
        exec(compile(open(path).read(), path, "exec"), tns)
        result = tns["result"]
else:
    result = ns[func](native)

# Straight to fd 1: importing renpy replaces sys.stdout with Ren'Py's log
# redirector (renpy.log.StdoutRedirector).
for line in result["lines"]:
    os.write(1, ("engine: %s\n" % line).encode("utf-8"))
if result.get("reason"):
    os.write(1, ("engine: reason: %s\n" % result["reason"]).encode("utf-8"))
if "ISFILE_CALLS" in globals():
    os.write(1, "engine: twin: os.path.isfile called %d times\n" % ISFILE_CALLS[0])
os.write(1, "RESULT %s %s\n" % (func, "PASS" if result["ok"] else "FAIL"))
sys.exit(0 if result["ok"] else 1)
