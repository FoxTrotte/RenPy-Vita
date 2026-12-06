"""Host tests for tools/make_prepare_kit.py (D-076): the game preparation
kit holds everything prepare-games.* reach, and runs without the repository.
"""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location(
    "make_prepare_kit", os.path.join(REPO, "tools", "make_prepare_kit.py"))
mpk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mpk)


class PrepareKitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.zip_path = mpk.build("HEAD", cls.tmp.name)
        cls.top = "RenPy-Vita-HEAD-prepare-games"
        cls.root = os.path.join(cls.tmp.name, "x")
        with zipfile.ZipFile(cls.zip_path) as z:
            cls.infos = {i.filename: i for i in z.infolist()}
            z.extractall(cls.root)
        cls.kit = os.path.join(cls.root, cls.top)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def member(self, name):
        return self.infos["%s/%s" % (self.top, name)]

    def test_contents(self):
        for name in ("README.txt", "LICENSE.txt", "prepare-games.bat",
                     "prepare-games.sh", "tools/prepare_games.py",
                     "tools/convert_movies.py", "tools/renpy7_prepare.py",
                     "runtime/python/vita_launcher.py",
                     "runtime/renpy/python_patches_7/0001-im-composite-empty.patch"):
            self.member(name)
        # Nothing outside the kit's own folder.
        self.assertTrue(all(n.startswith(self.top + "/") for n in self.infos))

    def test_line_ends_and_modes(self):
        with open(os.path.join(self.kit, "prepare-games.bat"), "rb") as f:
            bat = f.read()
        self.assertIn(b"\r\n", bat)
        self.assertNotIn(b"\n", bat.replace(b"\r\n", b""))
        with open(os.path.join(self.kit, "prepare-games.sh"), "rb") as f:
            self.assertNotIn(b"\r", f.read())
        self.assertEqual(self.member("prepare-games.sh").external_attr >> 16, 0o100755)
        self.assertEqual(self.member("tools/convert_movies.py").external_attr >> 16 & 0o111, 0)

    def test_paths_the_tools_name_are_in_the_kit(self):
        code = (
            "import sys, os\n"
            "sys.path.insert(0, os.path.join(sys.argv[1], 'tools'))\n"
            "import prepare_games, renpy7_prepare, convert_movies\n"
            "assert os.path.dirname(convert_movies.__file__) == os.path.join(sys.argv[1], 'tools')\n"
            "assert prepare_games.ENGINE_PATCHES.startswith(sys.argv[1])\n"
            "assert any(n.endswith('.patch') for n in os.listdir(prepare_games.ENGINE_PATCHES))\n"
            "launcher = os.path.join(renpy7_prepare.REPO, 'runtime', 'python', 'vita_launcher.py')\n"
            "assert launcher.startswith(sys.argv[1]) and os.path.isfile(launcher), launcher\n"
            "assert prepare_games.TOOLS.startswith(sys.argv[1]) or os.environ.get('RENPY_VITA_TOOLS_DIR')\n"
        )
        subprocess.run([sys.executable, "-I", "-c", code, self.kit], check=True,
                       cwd=self.tmp.name)

    def test_runs_from_the_kit(self):
        out = subprocess.run(
            [sys.executable, os.path.join(self.kit, "tools", "prepare_games.py"), "--help"],
            check=True, capture_output=True, text=True, cwd=self.tmp.name).stdout
        # The default output folder is next to the kit's scripts (argparse
        # wraps the long path, so compare without the wrapping).
        flat = "".join(out.split())
        self.assertIn("".join(os.path.join(self.kit, "RenPy-Vita-cache").split()), flat)


if __name__ == "__main__":
    unittest.main()
