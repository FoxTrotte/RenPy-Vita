"""_images_with_prefix (runtime/python/vita_launcher.py, TEST_REPORT 7dc):
the image names that start with a prefix, in renpy.list_images() order with
repeats, as the walk in RawAttributeGroup.execute finds them; the index grows
as names are appended during init.

    PYTHONPATH=. python3 -m unittest tests.host.test_image_prefix
"""

import random
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


class TestImagesWithPrefix(unittest.TestCase):

    def setUp(self):
        ns = {"__name__": "vita_launcher_prefix_test"}
        exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
        self.fn = ns["_images_with_prefix"]
        self.names = []
        self.ctx = types.SimpleNamespace(init_phase=True)
        image = types.SimpleNamespace(list_images=lambda: self.names)
        self.saved = sys.modules.get("renpy")
        sys.modules["renpy"] = types.SimpleNamespace(display=types.SimpleNamespace(image=image),
                                                     game=types.SimpleNamespace(context=lambda: self.ctx))

    def tearDown(self):
        if self.saved is None:
            sys.modules.pop("renpy", None)
        else:
            sys.modules["renpy"] = self.saved

    def walk(self, pattern):
        return [i for i in self.names if i.startswith(pattern)]

    def test_same_names_in_the_same_order_as_the_walk(self):
        rnd = random.Random(5)
        tags = ["eve", "eve_face", "jenny", "jenny_face", "player", "bg", "e"]
        parts = ["", "happy", "sad", "face_happy", "face_sad", "arms_up", "x", "happy extra"]
        patterns = ["eve_face_", "eve_", "jenny_face_", "player_", "e", "", "zzz", "jenny_face_happy"]
        checked = 0
        for _ in range(300):
            for _ in range(rnd.randint(0, 40)):  # images defined since the last group
                name = rnd.choice(tags) + "_" + rnd.choice(parts)
                self.names.append(name if rnd.random() > 0.1 else (self.names[-1] if self.names else name))
            for pattern in rnd.sample(patterns, 3):
                self.assertEqual(self.fn(pattern), self.walk(pattern), pattern)
                checked += 1
        self.assertGreater(len(self.names), 3000)
        self.assertGreater(len(set(self.names)), 40)
        self.assertEqual(checked, 900)

    def test_a_new_list_or_a_sorted_one_is_indexed_again(self):
        self.names[:] = ["b_x", "a_y", "b_z"]
        self.assertEqual(self.fn("b_"), ["b_x", "b_z"])
        self.names.sort()  # main.run, after init
        self.names.append("b_a")
        self.assertEqual(self.fn("b_"), self.walk("b_"))
        self.names = ["b_q", "c"]  # a reload's list
        self.assertEqual(self.fn("b_"), ["b_q"])

    def test_outside_init_the_walk(self):
        self.names[:] = ["b_x", "a_y", "b_z"]
        self.ctx.init_phase = False
        self.assertEqual(self.fn("b_"), ["b_x", "b_z"])


if __name__ == "__main__":
    unittest.main()
