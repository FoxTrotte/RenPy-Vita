# RenPy-Vita experiment (TEST_REPORT 7da): Summertime Saga, a Ren'Py 7.3.5
# game, under Ren'Py 8.5.3 on the PC twin. Not part of the game: added to a
# hardlinked copy only. Logs to stdout with the "probe:" prefix.

init 999 python in _rvprobe:
    import os, sys, time, gc

    _state = {"n": 0, "last": 0.0, "phase": "menu", "t0": time.time()}

    def log(msg):
        os.write(1, ("probe: " + msg + "\n").encode("utf-8", "replace"))

    def memory():
        status = dict(l.split(":", 1) for l in open("/proc/self/status") if ":" in l)
        objs = gc.get_objects()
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
            t = type(o)
            if t is str:
                s32 = (s64 - 40) + 20 if o.isascii() else int(s64 * 0.8)
            elif t is int or t is bool:
                s32 = 16
            elif t is float:
                s32 = 16
            elif t is bytes:
                s32 = s64 - 16
            else:
                s32 = int(s64 * 0.55)
            s32 = (s32 + 7) & ~7
            total64 += s64
            total32 += s32
            n = t.__name__
            by_type[n] = by_type.get(n, 0) + s32
            for r in gc.get_referents(o):
                if id(r) not in seen and not gc.is_tracked(r):
                    seen.add(id(r))
                    stack.append(r)
        top = sorted(by_type.items(), key=lambda kv: -kv[1])[:10]
        log("memory: VmRSS%s, VmHWM%s; Python objects %d: %.0f MB here (64-bit), about %.0f MB on a 32-bit Python; top: %s" % (
            status["VmRSS"].strip(" \n"), status["VmHWM"].strip(" \n"), len(stack),
            total64 / 1048576.0, total32 / 1048576.0,
            ", ".join("%s %.0f" % (k, v / 1048576.0) for k, v in top)))

    def layer_timing():
        # Upstream _duplicate on every layered image: () + sampled single
        # attributes + an unknown one, with Fixed/At/Transform stubbed (the
        # same sets as the Ren'Py 7 twin's TWIN_LAYER_CHECK timing).
        li = renpy.store.layeredimage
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

        saved = dict((k, ns[k]) for k in ("Fixed", "At", "Transform"))
        ns["Fixed"] = Rec
        ns["At"] = lambda rv, *at: rv
        ns["Transform"] = lambda child=None, **kw: child
        seen = set()
        n = calls = 0
        attrs_total = 0
        t = 0.0
        try:
            for name, d in renpy.display.image.images.items():
                if not isinstance(d, li.LayeredImage) or id(d) in seen:
                    continue
                seen.add(id(d))
                n += 1
                names = sorted(set(a.attribute for a in d.attributes))
                attrs_total += len(d.attributes)
                step = max(1, len(names) // 120)
                combos = [()] + [(x,) for x in names[::step]] + [("renpyvita_no_such",)]
                t0 = time.time()
                for c in combos:
                    try:
                        d._duplicate(Args(name, c))
                    except Exception:
                        pass
                t += time.time() - t0
                calls += len(combos)
        finally:
            ns.update(saved)
        log("layer timing: %d layered images, %d attributes, %d shows: upstream _duplicate %.3f s" % (
            n, attrs_total, calls, t))

    def tick():
        st = _state
        now = time.time()
        if st["n"] == 0:
            st["n"] = 1
            log("main menu up %.1f s after init 999" % (now - st["t0"]))
            memory()
            layer_timing()
        if now - st["last"] < 1.0:
            return
        st["last"] = now
        st["n"] += 1
        if st["phase"] == "menu":
            # The splash screen first: dismiss it.
            if st["n"] % 5 == 0:
                sl = renpy.game.context().scene_lists
                log("menu wait %d: main_menu %r, screens %s" % (st["n"], getattr(renpy.store, "main_menu", None),
                    sorted(sl.get_showing_tags("screens"))))
            if st["n"] >= 5 and renpy.get_screen("main_menu") is not None:
                # Summertime Saga's own main menu (label main_menu: call
                # screen main_menu): Start() from a screen timer.
                log("main menu screen up at step %d: Start()" % st["n"])
                st["phase"] = "game"
                st["start"] = now
                # The game's New Game screens ask for the name; Start()
                # skips them.
                if not renpy.store.persistent.firstname:
                    renpy.store.persistent.firstname = "Tester"
                renpy.show_screen("_rvprobe_start")
                return
            if st["n"] >= 5 and renpy.get_screen("splash") is not None and not st.get("splash_done"):
                # The opening screen's first button (Return) continues.
                log("opening screen: pressing its Return button")
                st["splash_done"] = True
                v = renpy.display.behavior.run(renpy.store.Return())
                renpy.end_interaction(v if v is not None else True)
                return
            if st["n"] == 10:
                for sn in ("menu", "splash"):
                    scr = renpy.get_screen(sn)
                    if scr is None:
                        continue
                    found = []
                    def walk(d, depth=0):
                        if depth > 40:
                            return
                        act = getattr(d, "action", None)
                        if act is not None:
                            found.append((type(d).__name__, repr(act)[:160]))
                        for c in (d.visit() or []):
                            if c is not None:
                                walk(c, depth + 1)
                    walk(scr)
                    for f in found[:30]:
                        log("button in %s: %s %s" % (sn, f[0], f[1]))
            renpy.queue_event("dismiss")
            return
        if st["phase"] == "menu" and st["n"] >= 3:
            st["phase"] = "game"
            log("starting the game (Start())")
            st["start"] = now
            renpy.show_screen("_rvprobe_start")
            return
        if st["phase"] == "game":
            if st["n"] >= int(os.environ.get("PROBE_STEPS", "40")):
                log("%d steps done in %.1f s; quitting" % (st["n"], now - st["start"]))
                memory()
                renpy.quit()
            cs = renpy.get_screen("choice")
            if cs is not None:
                items = cs.scope.get("items") or []
                if items:
                    log("step %d: choice %r" % (st["n"], items[0].caption))
                    v = renpy.display.behavior.run(items[0].action)
                    if v is not None:
                        renpy.end_interaction(v)
                    return
            if st["n"] % 5 == 0:
                ctx = renpy.game.context()
                node = renpy.game.script.namemap.get(ctx.current)
                where = "%s:%s" % (node.filename, node.linenumber) if node is not None else repr(ctx.current)
                shown = [n for n in ("say", "choice", "nvl", "input") if renpy.get_screen(n) is not None]
                sl = ctx.scene_lists
                tags = sorted(sl.get_showing_tags("screens"))[:8] + sorted(sl.get_showing_tags("master"))[:8]
                log("step %d: at %s; screens %s; showing %s" % (st["n"], where, shown, tags))
            renpy.queue_event("dismiss")

    renpy.config.periodic_callbacks.append(tick)
    # No graphics on the PC twin: skip Ren'Py's slow-graphics warning screen.
    renpy.config.performance_test = False

# Start() from a screen's timer: an action run from a periodic callback cannot
# jump out of the main menu's context.
screen _rvprobe_start():
    timer 0.1 action Start("start_clean")
