# RenPy-Vita check (TEST_REPORT 7dc): what init produced, as one line in the
# log ("fingerprint:"), to compare a start that read every script with one
# that took init statements from the init cache. Copied into a test copy of a
# game on the PC twin only; quits once the main menu is up.

init 999 python in _rvfp:
    import os, sys, hashlib

    def _h(items):
        m = hashlib.md5()
        for i in items:
            m.update(repr(i).encode("utf-8", "replace") if not isinstance(i, bytes) else i)
        return m.hexdigest()[:12]

    def _plain(v, depth=0):
        if v is None or isinstance(v, (bool, int, long, float, basestring)):
            return True
        if depth < 2 and isinstance(v, (tuple, list)):
            return all(_plain(x, depth + 1) for x in v)
        return False

    def fingerprint():
        images = renpy.display.image.images
        names = sorted(" ".join(k) for k in images)
        kinds = sorted("%s %s" % (" ".join(k), type(v).__name__) for k, v in images.items())
        screens = sorted("%s %r" % (k, sorted(v.parameters.parameters) if getattr(v, "parameters", None) else None)
                         for k, v in renpy.display.screen.screens.items())
        li = renpy.store.layeredimage
        layered = []
        for k, v in sorted(images.items()):
            if isinstance(v, li.LayeredImage):
                layered.append((k, [(a.group, a.attribute, a.default, a.variant) for a in v.attributes],
                                len(v.layers)))
        store = renpy.store.__dict__
        plain = sorted((k, repr(v)) for k, v in store.items() if not k.startswith("_") and _plain(v))
        others = sorted("%s %s" % (k, type(v).__name__) for k, v in store.items() if not k.startswith("_"))
        styles = sorted(str(k) for k in renpy.style.styles)
        line = ("fingerprint: images %d %s, kinds %s, screens %d %s, layered %d %s, store plain %d %s, "
                "store all %d %s, styles %d %s, initcode %d" % (
                    len(names), _h(names), _h(kinds), len(screens), _h(screens), len(layered), _h(layered),
                    len(plain), _h(plain), len(others), _h(others), len(styles), _h(styles),
                    len(renpy.game.script.initcode)))
        os.write(1, (line + "\n").encode("utf-8"))
        dump = os.environ.get("RVFP_DUMP")
        if dump:
            with open(dump, "wb") as f:
                for k, v in plain:
                    f.write((u"%s = %s\n" % (k, v)).encode("utf-8", "replace"))

    def _tick():
        if not _state.get("done"):
            _state["done"] = True
            fingerprint()
            renpy.quit()

    _state = {}
    renpy.config.periodic_callbacks.append(_tick)
