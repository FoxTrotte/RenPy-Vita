init 999 python in _rvclip:
    import os, time
    _st = {"n": 0, "t": time.time()}

    def log(msg):
        os.write(1, ("clip: " + msg + "\n").encode("utf-8"))

    def sample(tag):
        R = renpy.display.render
        sr = R.screen_render
        W, H = 800, 600
        child = R.Render(W, H)
        child.blit(sr, (0, 0))
        child.forward = renpy.display.matrix.Matrix2D(2, 0, 0, 2)
        child.reverse = renpy.display.matrix.Matrix2D(0.5, 0, 0, 0.5)
        parent = R.Render(W, H)
        parent.blit(child, (W // 4, H // 4))
        surf = renpy.display.draw.screenshot(parent)
        sw, sh = surf.get_size()
        def at(vx, vy):
            # virtual (vx, vy) of the game's screen -> the quarter-size copy
            x = int((W / 4.0 + vx * 0.5) / W * sw)
            y = int((H / 4.0 + vy * 0.5) / H * sh)
            return tuple(surf.get_at((x, y)))[:4]
        log("%s: clip flags %r/%r; red past the left edge %r; red inside %r; blue past the right edge %r; green inside %r" % (
            tag, sr.xclipping, sr.yclipping, at(-100, 200), at(50, 200), at(900, 400), at(400, 50)))

    def tick():
        now = time.time()
        if now - _st["t"] < 1.0:
            return
        _st["t"] = now
        _st["n"] += 1
        n = _st["n"]
        if n == 3:
            sample("window the game's size")
            renpy.set_physical_size((960, 544))
            log("window set to 960x544")
        elif n == 6:
            d = renpy.display.draw
            log("physical_box %r physical_size %r" % (d.physical_box, d.physical_size))
            sample("960x544, bars")
        elif n == 7:
            renpy.quit()
        renpy.restart_interaction()

    renpy.config.periodic_callbacks.append(tick)
    renpy.config.performance_test = False
