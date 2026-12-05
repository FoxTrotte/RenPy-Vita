"""Host test for native patch 0008 (runtime/renpy/native_patches): canvases
uploaded at half size in games drawn at half the screen's pixels per game
pixel (D-067, TEST_REPORT 7cj).

It runs the host twin's compiled renpy.display.render (the same patched
Cython source the Vita build compiles) under the pinned host Python 3.12, and
calls Render.canvas() with a stand-in for the GL2 renderer that records the
texture requests. Checked: the half-size request, the child render that
draws the half texture at the canvas's size (the image cache's mechanism,
D-063), odd sizes, and every case that must keep upstream's full-size upload
(feature off, a full-resolution screen, the loader refusing half size).

The same cases run on the Ren'Py 7 host twin (tests/device/renpy7_native,
D-068 R7-2): Ren'Py 7.8.7's render.pyx with its re-based patch, linked into
python2-renpy7 as on the device.

    RENPY_VITA_BUILD=$PWD/../build-cpython \\
        python3 -m unittest tests.host.test_render_canvas_half
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[2] / "tests" / "device" / "renpy_native" / "run_host_twin.py"
RUNNER7 = Path(__file__).resolve().parents[2] / "tests" / "device" / "renpy7_native" / "run_host_twin7.py"

CHILD = r'''
import json
import renpy
import renpy.display.render as render


class FakeTexture(object):
    def __init__(self, size):
        self.size = size

    def get_size(self):
        return self.size


class FakeDraw(object):
    """GL2Draw.load_texture as far as canvas() sees it: the half size when
    asked and allowed (TextureLoader.load_surface, patch 0004)."""

    def __init__(self, per_virt, half_ok):
        self.draw_per_virt = per_virt
        self.half_ok = half_ok
        self.calls = []

    def mutated_surface(self, surf):
        return

    def load_texture(self, surf, transient=False, properties={}):
        self.calls.append(sorted(properties.items()))
        w, h = surf.get_size()
        if properties.get("renpyvita_half") and self.half_ok:
            return FakeTexture(((w + 1) // 2, (h + 1) // 2))
        return FakeTexture((w, h))


def case(size, flag, per_virt, half_ok):
    renpy.display.draw = FakeDraw(per_virt, half_ok)
    render.models = True
    render._renpyvita_canvas_half = flag
    r = render.Render(*size)
    canvas = r.canvas()
    canvas.line((255, 0, 0, 255), (0, 0), (size[0] - 1, size[1] - 1), 3)
    (child, x, y, _focus, _main), = r.children
    out = {"calls": renpy.display.draw.calls, "pos": [x, y], "surface": list(canvas.surf.get_size())}
    if isinstance(child, FakeTexture):
        out["texture"] = list(child.size)
    else:
        (tex, tx, ty, _f, _m), = child.children
        out["child"] = {
            "size": [child.width, child.height],
            "forward": [child.forward.xdx, child.forward.ydy, child.forward.xdy, child.forward.ydx],
            "reverse": [child.reverse.xdx, child.reverse.ydy],
            "texture": list(tex.size), "texture_pos": [tx, ty]}
    return out


if not hasattr(render, "_renpyvita_canvas_half"):
    out = {"skip": "host twin built before native patch 0008"}
else:
    out = {
        "half": case((1920, 1080), True, 0.5, True),
        "odd": case((1001, 7), True, 0.5, True),
        "off": case((1920, 1080), False, 0.5, True),
        "full_screen": case((1920, 1080), True, 1.0, True),
        "refused": case((1920, 1080), True, 0.5, False),
        "tiny": case((1, 1), True, 0.5, True),
    }
result = {"ok": True, "lines": ["CANVAS-JSON " + json.dumps(out)]}
'''


class CanvasHalfBase(object):
    @classmethod
    def command(cls, build):
        """The host twin command line running TWIN_PYTHON."""
        raise NotImplementedError

    @classmethod
    def setUpClass(cls):
        build = os.environ.get("RENPY_VITA_BUILD")
        if not build:
            raise unittest.SkipTest("RENPY_VITA_BUILD is not set; it must name the directory holding host-twin/")
        cmd, extra_env = cls.command(Path(build))
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "canvas_child.py")
            with open(script, "w") as f:
                f.write(CHILD)
            env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy", TWIN_PYTHON=script, **extra_env)
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env, cwd=tmp)
        lines = [l for l in r.stdout.splitlines() if l.startswith("engine: CANVAS-JSON ")]
        if r.returncode != 0 or not lines:
            raise AssertionError("host twin run failed:\n" + r.stdout[-3000:] + r.stderr[-3000:])
        cls.result = json.loads(lines[-1][len("engine: CANVAS-JSON "):])
        if "skip" in cls.result:
            raise unittest.SkipTest(cls.result["skip"])

    def test_half_size_texture_drawn_at_canvas_size(self):
        half = self.result["half"]
        self.assertEqual(half["calls"], [[["renpyvita_half", True]]])
        self.assertEqual(half["pos"], [0, 0])
        self.assertEqual(half["surface"], [1920, 1080])  # the game still draws on the full size
        child = half["child"]
        self.assertEqual(child["size"], [1920, 1080])
        self.assertEqual(child["texture"], [960, 540])
        self.assertEqual(child["texture_pos"], [0, 0])
        self.assertEqual(child["forward"], [0.5, 0.5, 0.0, 0.0])  # layout units -> texture pixels
        self.assertEqual(child["reverse"], [2.0, 2.0])

    def test_odd_size(self):
        child = self.result["odd"]["child"]
        self.assertEqual(child["texture"], [501, 4])
        self.assertAlmostEqual(child["forward"][0], 501 / 1001, places=6)
        self.assertAlmostEqual(child["forward"][1], 4 / 7, places=6)
        self.assertAlmostEqual(child["reverse"][0], 1001 / 501, places=5)
        self.assertAlmostEqual(child["reverse"][1], 7 / 4, places=6)

    def test_upstream_full_size_otherwise(self):
        for name, calls in (("off", [[]]), ("full_screen", [[]]), ("tiny", [[]]),
                            ("refused", [[["renpyvita_half", True]]])):
            case = self.result[name]
            self.assertEqual(case["calls"], calls, name)
            self.assertNotIn("child", case, name)
        self.assertEqual(self.result["off"]["texture"], [1920, 1080])
        self.assertEqual(self.result["refused"]["texture"], [1920, 1080])



class TestRenderCanvasHalf(CanvasHalfBase, unittest.TestCase):
    """Ren'Py 8.5.3 host twin, Python 3.12."""

    @classmethod
    def command(cls, build):
        site = build / "host-twin" / "site"
        python = build / "host-python" / "bin" / "python3.12"
        if not (site / "renpy").is_dir() or not python.is_file():
            raise unittest.SkipTest("no host twin (tests/device/renpy_native/build_host_twin.sh)")
        return [str(python), "-S", str(RUNNER), str(site), "run_python"], {}


class TestRenderCanvasHalf7(CanvasHalfBase, unittest.TestCase):
    """Ren'Py 7.8.7 host twin (python2-renpy7, build_host_twin7.sh)."""

    @classmethod
    def command(cls, build):
        r7 = build / "r7"
        python = r7 / "host-twin" / "python2-renpy7"
        if not python.is_file():
            raise unittest.SkipTest("no Ren'Py 7 host twin (tests/device/renpy7_native/build_host_twin7.sh)")
        return ([str(python), "-S", "-B", str(RUNNER7), str(r7), "run_python"],
                {"PYTHONHOME": str(r7 / "host-python2")})


if __name__ == "__main__":
    unittest.main()
