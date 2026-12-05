# RenPy-Vita probe (TEST_REPORT 7db): Summertime Saga on the Ren'Py 7 PC twin
# (run_host_twin7.py play), copied into a test copy of the game only; logs
# with the "probe:" prefix. It dismisses the opening screens and starts a new
# game (start_clean), then dismisses dialogue and picks first choices.
#   PROBE_START=recap   presses "Skip to new content" (StartRecap: a save of
#                       an older build, scripts/data/official.log)
#   PROBE_EVICT=1       pages out the bedroom script first, as on the Vita
#   PROBE_WALK=<n>      in free roam, runs game_main n times, timed
#   PROBE_NAME=1        reports the keyboard hint on the game's name screen
#   PROBE_SAVE=1        in free roam, saves to slot 1-1 and loads it, timed
#   PROBE_PIZZA=<level> the pizza delivery minigame, pizzas at 2, 6, 10 s
#   PROBE_STEPS=<n>     steps before quitting (40) Not part of the game: added to a
# hardlinked copy only. Logs to stdout with the "probe:" prefix.

init 999 python in _rvprobe:
    import os, sys, time, gc

    _state = {"n": 0, "last": 0.0, "phase": "menu", "t0": time.time()}

    def log(msg):
        if not isinstance(msg, unicode):
            msg = msg.decode("utf-8", "replace")
        os.write(1, (u"probe: " + msg + u"\n").encode("utf-8", "replace"))

    def tick():
        st = _state
        now = time.time()
        if st["n"] == 0:
            st["n"] = 1
            log("main menu up %.1f s after init 999" % (now - st["t0"]))
            lf = getattr(sys.modules.get("_renpyvita_layers"), "loose_files", None)
            if lf:
                log("loose index: %d rebuilds, %d names answered without a stat, %d game files listed" % (lf.get("rebuilds", 0), lf["skipped"], len(renpy.loader.game_files)))
        walking = os.environ.get("PROBE_WALK") and st["phase"] == "game" and renpy.get_screen("bedroom") is not None
        if now - st["last"] < (0.0 if walking else 1.0):
            return
        st["last"] = now
        st["n"] += 1
        if st["phase"] == "menu":
            # The splash screen first: dismiss it.
            if st["n"] % 5 == 0:
                sl = renpy.game.context().scene_lists
                log("menu wait %d: main_menu %r, screens %s" % (st["n"], getattr(renpy.store, "main_menu", None),
                    sorted(sl.get_showing_tags("screens"))))
            if os.environ.get("PROBE_NAME") and renpy.get_screen("name") is not None:
                ov = sys.modules.get("_renpyvita_overlay")
                st.setdefault("name_seen", now)
                log("name screen %.0f s: hint shown %r" % (now - st["name_seen"], ov.keyboard_input_active() if ov else None))
                if now - st["name_seen"] > 6:
                    renpy.quit()
                return
            if os.environ.get("PROBE_NAME") and st["n"] >= 5 and renpy.get_screen("main_menu") is not None:
                # The game's name screen (an input with a ScreenVariableInputValue):
                # is the keyboard hint up, second by second (TEST_REPORT 7db)?
                ov = sys.modules.get("_renpyvita_overlay")
                if not st.get("name_shown"):
                    st["name_shown"] = now
                    renpy.show_screen("name")
                    renpy.restart_interaction()
                    return
                log("name screen %.0f s: hint shown %r" % (now - st["name_shown"], ov.keyboard_input_active() if ov else None))
                if now - st["name_shown"] > 6:
                    renpy.quit()
                return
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
                if os.environ.get("PROBE_EVICT") == "1":
                    # As on the Vita (TEST_REPORT 7db): the file of the
                    # bundled save's statement not loaded when it is restored.
                    pg = renpy.game.script._renpyvita_pager
                    for f in list(pg.resident):
                        if "bedroom" in f.rpyc:
                            pg.page_out(f)
                    stale = (u'game/scripts/locations/home/entrance/hallway/bedroom/bedroom.rpy', 1572118328, 97954)
                    log("evicted; has_label(2019 bedroom line) = %r; predicting %r; has_name %r" % (renpy.game.script.has_label(stale), renpy.display.predict.predicting, pg.has_name(stale)))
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
        if os.environ.get("PROBE_PIZZA") and st["phase"] == "game":
            # The pizza minigame (TEST_REPORT 7df): pizzas 1, 2, 3 at 2, 6
            # and 10 s (PROBE_PIZZA_TAP of them), as taps on their buttons
            # would (Function(game.attempt, pizza)).
            scr = renpy.get_screen("minigame_pizza")
            if scr is not None:
                game = scr.scope.get("game")
                pz = st.setdefault("pizza", {"t0": now, "tries": []})
                log("pizza %.1f s: eta %.1f, status %r, anon.x %.0f" % (
                    now - pz["t0"], game.eta, sorted(game.status.items()), game.anon.x))
                taps = int(os.environ.get("PROBE_PIZZA_TAP", "3"))
                k = len(pz["tries"])
                if k < taps and now - pz["t0"] > 2 + 4 * k:
                    pz["tries"].append(k + 1)
                    game.attempt(k + 1)
                    renpy.restart_interaction()
                    log("pizza: attempted pizza %d" % (k + 1,))
            return
        if st["phase"] == "game" and os.environ.get("PROBE_SAVE") and renpy.get_screen("bedroom") is not None \
                and renpy.get_screen("say") is None:
            # Save in free roam, then load that save, timed (TEST_REPORT 7dc).
            sv = st.setdefault("save", {"step": 0})
            if sv["step"] == 0:
                sv["step"], sv["t"] = 1, now
                renpy.show_screen("_rvprobe_save")
                renpy.restart_interaction()
            elif sv["step"] == 1 and renpy.can_load("1-1"):
                log("save: slot 1-1 written in %.2f s" % (now - sv["t"]))
                sv["step"], sv["t"] = 2, now
                st["loaded_at"] = now
                renpy.show_screen("_rvprobe_load")
                renpy.restart_interaction()
            elif sv["step"] == 2 and st.get("after_load"):
                log("load: back in the bedroom %.2f s after the load started" % (now - sv["t"]))
                renpy.quit()
            return
        if st["phase"] == "game" and os.environ.get("PROBE_WALK") and renpy.get_screen("bedroom") is not None \
                and renpy.get_screen("say") is None:
            # Free roam: game_main again (what every room change and the end
            # of every conversation runs), timed (TEST_REPORT 7db).
            if st.get("jumped") and not _timing.get("free_memory_calls"):
                return  # the jump has not happened yet
            if st.get("jumped"):
                st.setdefault("cycles", []).append(now - st["jumped"])
                log("walk %d: game_main back to the room in %.2f s (free_memory %.2f s, of which gc %.2f s)" % (
                    len(st["cycles"]), now - st["jumped"], _timing.get("free_memory", 0), _timing.get("gc", 0)))
                _timing.clear()
            if len(st.get("cycles", [])) >= int(os.environ.get("PROBE_WALK")):
                c = sorted(st["cycles"])
                log("walk done: median %.2f s, max %.2f s" % (c[len(c) // 2], c[-1]))
                renpy.quit()
            st["jumped"] = time.time()
            renpy.show_screen("_rvprobe_jump")
            renpy.restart_interaction()
            return
        if st["phase"] == "game":
            if st["n"] >= int(os.environ.get("PROBE_STEPS", "40")):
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
            if st["n"] % 5 == 0:
                ctx = renpy.game.context()
                node = renpy.game.script.namemap.get(ctx.current)
                where = "%s:%s" % (node.filename, node.linenumber) if node is not None else repr(ctx.current)
                shown = [n for n in ("say", "choice", "nvl", "input") if renpy.get_screen(n) is not None]
                sl = ctx.scene_lists
                tags = sorted(sl.get_showing_tags("screens"))[:8] + sorted(sl.get_showing_tags("master"))[:8]
                c = renpy.display.im.cache
                log("step %d: at %s; screens %s; showing %s; image cache %.0f of %.0f MB" % (
                    st["n"], where, shown, tags, c.get_total_size() * 4 / 1048576.0, c.cache_limit * 4 / 1048576.0))
            renpy.queue_event("dismiss")

    _timing = {}

    def _timed(key, fn):
        def wrapper(*a, **k):
            _timing[key + "_calls"] = _timing.get(key + "_calls", 0) + 1
            t0 = time.time()
            try:
                return fn(*a, **k)
            finally:
                _timing[key] = _timing.get(key, 0) + time.time() - t0
        return wrapper

    if os.environ.get("PROBE_WALK"):
        import gc as _gc
        _ex = sys.modules["renpy.exports"]
        _ex.free_memory = _timed("free_memory", _ex.free_memory)
        _gc.collect = _timed("gc", _gc.collect)
    renpy.store.rvprobe_recap = os.environ.get("PROBE_START") == "recap"
    renpy.store.rvprobe_pizza = int(os.environ.get("PROBE_PIZZA") or 0)
    def _after_load():
        _state["after_load"] = True

    renpy.config.after_load_callbacks.append(_after_load)
    renpy.config.periodic_callbacks.append(tick)
    # No graphics on the PC twin: skip Ren'Py's slow-graphics warning screen.
    renpy.config.performance_test = False

# Start() from a screen's timer: an action run from a periodic callback cannot
# jump out of the main menu's context.
screen _rvprobe_save():
    timer 0.1 action [Hide("_rvprobe_save"), FileSave(1, confirm=False, page=1)]

screen _rvprobe_load():
    timer 0.1 action [Hide("_rvprobe_load"), FileLoad(1, confirm=False, page=1)]

screen _rvprobe_jump():
    timer 0.1 action [Hide("_rvprobe_jump"), Jump("game_main")]

label rvprobe_pizza:
    show screen minigame_pizza(rvprobe_pizza) with fade
    $ _rvprobe_t0 = _rvprobe.time.time()
    call screen empty()
    hide screen minigame_pizza
    $ _rvprobe.log("pizza: minigame returned %r after %.1f s" % (_return, _rvprobe.time.time() - _rvprobe_t0))
    $ renpy.quit()

screen _rvprobe_start():
    if rvprobe_pizza:
        timer 0.1 action Start("rvprobe_pizza")
    elif rvprobe_recap:
        timer 0.1 action StartRecap()
    else:
        timer 0.1 action Start("start_clean")
