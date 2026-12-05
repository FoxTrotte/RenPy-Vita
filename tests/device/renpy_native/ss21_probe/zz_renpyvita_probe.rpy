# RenPy-Vita PC twin probe for Summertime Saga 21.0 (Ren'Py 8.5.3, TEST_REPORT
# 7dg), copied into a twin copy of the game only (never the owner's files);
# logs with "probe:". Passes the age gate, then presses the menu buttons
# named in PROBE_NEXT in order (a substring of the logged action), then
# dismisses dialogue and picks first choices until PROBE_STEPS.
#   SDL_VIDEODRIVER=offscreen SDL_AUDIODRIVER=dummy TWIN_GAME=<copy> \
#   PROBE_NEXT="screen='mode',screen='name',NameInputValue.enter" PROBE_STEPS=90 \
#   host-python/bin/python3.12 -u -S tests/device/renpy_native/run_host_twin.py <site> play
init 999 python in _rvprobe:
    import os, time
    import sys
    # The pressed action lives outside every store (saves would pickle it).
    sys.modules.setdefault("_rvprobe_pending", type(sys)("_rvprobe_pending")).a = None
    _state = {"n": 0, "last": 0.0, "phase": "menu", "t0": time.time()}

    def log(msg):
        os.write(1, ("probe: " + msg + "\n").encode("utf-8", "replace"))

    def buttons(scr):
        found = []
        def walk(d, depth=0):
            if depth > 60:
                return
            act = getattr(d, "action", None)
            if act is not None:
                found.append(repr(act)[:140])
            try:
                kids = d.visit() or []
            except Exception:
                kids = []
            for c in kids:
                if c is not None:
                    walk(c, depth + 1)
        walk(scr)
        return found

    def textures():
        # GL textures alive (PROBE_TEXTURES=1): Ren'Py's own total, then the
        # live GLTexture objects grouped by size and mipmap property.
        import gc, collections
        try:
            total, count = renpy.display.draw.get_texture_size()
        except Exception:
            return
        groups = collections.Counter()
        nbytes = collections.Counter()
        for o in gc.get_objects():
            if type(o).__name__ in ("GLTexture", "Texture") and getattr(o, "loaded", False):
                props = getattr(o, "properties", None) or {}
                key = "%dx%d mipmap=%r" % (o.width, o.height, props.get("mipmap"))
                groups[key] += 1
                nbytes[key] += o.width * o.height * 4
        log("textures (config.mipmap %r, auto_mipmap %r): %.1f MB in %d (Ren'Py's count); largest groups: %s" % (
            renpy.config.mipmap, getattr(renpy.display.draw, "auto_mipmap", None), total / 1048576.0, count, "; ".join("%s x%d %.1f MB" % (k, groups[k], nbytes[k] / 1048576.0)
                                               for k, _ in nbytes.most_common(8))))

    def save_cost():
        # PROBE_SAVE_AT=<steps>: what a save costs (TEST_REPORT 7dm): the
        # memory the save itself allocates at its peak (tracemalloc, 64-bit
        # host sizes), its time and file size, and the rollback log it pickles.
        import tracemalloc
        n = len(renpy.game.log.log)
        # PROBE_SAVE_OOM=<k,...>: the save's pickling raises MemoryError k times
        # (the Vita's low-memory save path, TEST_REPORT 7dm).
        # A list matching PROBE_SAVE_AT.
        k = _state.setdefault("saves", 0)
        _state["saves"] = k + 1
        counts = (os.environ.get("PROBE_SAVE_OOM", "") or "").split(",")
        oom = {"left": int(counts[k] or 0) if k < len(counts) else 0}
        real_dump = renpy.loadsave.dump
        def dump(*a, **k):
            if oom["left"]:
                oom["left"] -= 1
                raise MemoryError()
            return real_dump(*a, **k)
        renpy.loadsave.dump = dump
        tracemalloc.start()
        t = time.time()
        err = None
        try:
            renpy.save("probe-%d" % _state["n"], extra_info="probe")
        except Exception as e:
            import traceback
            err = repr(e)
            log("save failed: " + traceback.format_exc().replace("\n", " | "))
        renpy.loadsave.dump = real_dump
        cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        size = 0
        try:
            size = renpy.loadsave.location.locations[0].save_size("probe-%d" % _state["n"])
        except Exception:
            try:
                size = os.path.getsize(os.path.join(renpy.config.savedir, "probe-%d.save" % _state["n"]))
            except Exception:
                pass
        log("save at step %d: rollback log %d entries (rollback_length %r), save took %.2f s, "
            "peak extra memory %.1f MB, kept %.1f MB, file %d bytes, rollback log now %d%s" % (
                _state["n"], n, renpy.config.rollback_length, time.time() - t, peak / 1048576.0,
                cur / 1048576.0, size, len(renpy.game.log.log), (", error " + err) if err else ""))

    def tick():
        st = _state
        now = time.time()
        if now - st["last"] < 1.0:
            return
        st["last"] = now
        st["n"] += 1
        ctx = renpy.game.context()
        sl = ctx.scene_lists
        screens = sorted(sl.get_showing_tags("screens"))
        if st["n"] % 5 == 1:
            node = renpy.game.script.namemap.get(ctx.current)
            where = "%s:%s" % (node.filename, node.linenumber) if node is not None else repr(ctx.current)
            ic = renpy.display.im.cache
            log("step %d (%.0f s): at %s; screens %s; master %s; image cache %.0f of %.0f MB" % (
                st["n"], now - st["t0"], where, screens, sorted(sl.get_showing_tags("master"))[:10],
                ic.get_total_size() * 4 / 1048576.0, ic.cache_limit * 4 / 1048576.0))
            if os.environ.get("PROBE_TEXTURES"):
                textures()
        if st["phase"] == "menu" and st["n"] == 8:
            for sn in screens:
                scr = renpy.get_screen(sn)
                if scr is not None:
                    for b in buttons(scr)[:25]:
                        log("button in %s: %s" % (sn, b))
        if st["phase"] == "menu" and st["n"] >= 3 and "menu" in screens and not st.get("gate"):
            st["gate"] = True
            log("age gate: Return")
            v = renpy.display.behavior.run(renpy.store.Return())
            renpy.end_interaction(v if v is not None else True)
            return
        if st["phase"] == "menu" and st["n"] == 12:
            for sn in screens:
                scr = renpy.get_screen(sn)
                if scr is not None:
                    for b in buttons(scr)[:30]:
                        log("button in %s: %s" % (sn, b))
        if st["phase"] == "menu" and st["n"] >= 14 and getattr(renpy.store, "main_menu", False):
            play = None
            for sn in ("main_menu", "menu"):
                scr = renpy.get_screen(sn)
                if scr is None:
                    continue
                def find(d, depth=0):
                    if depth > 60:
                        return None
                    act = getattr(d, "action", None)
                    if act is not None and type(act).__name__ == os.environ.get("PROBE_PLAY", "Play"):
                        return act
                    try:
                        kids = d.visit() or []
                    except Exception:
                        kids = []
                    for c in kids:
                        if c is not None:
                            r = find(c, depth + 1)
                            if r is not None:
                                return r
                    return None
                play = find(scr)
                if play is not None:
                    break
            st["phase"] = "game"
            st["start"] = now
            return
        if st["phase"] == "game" and st["n"] % 3 == 0:
            acts = []
            def collect(d, depth=0):
                if depth > 60:
                    return
                act = getattr(d, "action", None)
                if act is not None:
                    acts.append(act)
                try:
                    kids = d.visit() or []
                except Exception:
                    kids = []
                for c in kids:
                    if c is not None:
                        collect(c, depth + 1)
            for sn in screens:
                if not sn.startswith(("_renpyvita", "_rvprobe")) and renpy.get_screen(sn) is not None:
                    collect(renpy.get_screen(sn))
            desc = []
            for a in acts:
                parts = a if isinstance(a, (list, tuple)) else [a]
                def one(x):
                    extra = ""
                    c = getattr(x, "callable", None)
                    if c is not None:
                        extra = " callable=%s args=%r kwargs=%r" % (getattr(c, "__qualname__", repr(c)), getattr(x, "args", None), getattr(x, "kwargs", None))
                    return "%s(%s)%s" % (type(x).__name__, ", ".join("%s=%r" % (k, v) for k, v in sorted(getattr(x, "__dict__", {}).items()) if isinstance(v, (str, int, float, bool)))[:120], extra[:200])
                desc.append("+".join(one(x) for x in parts))
            sig = tuple(desc)
            if sig != st.get("sig"):
                st["sig"] = sig
                log("screens now %s" % (screens,))
                for d in desc[:50]:
                    log("menu action: %s" % d)
            nxt = os.environ.get("PROBE_NEXT", "").split(",")
            k = st.get("next", 0)
            if k < len(nxt) and nxt[k]:
                for a, d in zip(acts, desc):
                    if nxt[k] in d:
                        log("pressing %s" % d)
                        st["next"] = k + 1
                        # Not in a store: saves would pickle it, and the
                        # game's InputValue refuses that (saga/store.py).
                        sys.modules["_rvprobe_pending"].a = a
                        renpy.queue_event("rvprobe_play")
                        return
        if st["phase"] == "game" and str(st["n"]) in os.environ.get("PROBE_SAVE_AT", "").split(","):
            save_cost()
        if st["phase"] == "game":
            if st["n"] >= int(os.environ.get("PROBE_STEPS", "60")):
                log("%d steps done in %.1f s; quitting" % (st["n"], now - st["start"]))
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
        renpy.queue_event("dismiss")

    def run_play():
        holder = sys.modules["_rvprobe_pending"]
        a, holder.a = holder.a, None
        return renpy.display.behavior.run(a)

    renpy.config.keymap["rvprobe_play"] = []
    renpy.config.underlay.append(renpy.Keymap(rvprobe_play=run_play))
    renpy.config.periodic_callbacks.append(tick)
    renpy.config.performance_test = False

screen _rvprobe_start():
    zorder 2000
    timer 0.1 action [Hide("_rvprobe_start"), _rvprobe_action]

default _rvprobe_action = None
