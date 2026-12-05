"""Host tests for the Ren'Py 7 native layer (D-068, docs/RENPY7_PLAN.md R7-2).

- runtime/renpy/native_patches_7 applies in name order to the pinned 7.x
  trees and reproduces the scratch tree build_renpy7_native.sh compiled;
  its README lists every patch;
- the generated inittab holds exactly upstream's static module list (the
  `Setup` files of Ren'Py and pygame_sdl2) minus the documented skip, and
  every init function it names is defined by the generated C;
- runtime/python2/site.py keeps upstream's importer for built-in
  submodules (renpy-build runtime/site2.py) unchanged;
- the host twin (python2-renpy7: the native modules linked in, registered
  from the same inittab) imports the whole engine.

Needs the build tree (not repository content):

    RENPY_VITA_BUILD=$PWD/../build-cpython \\
        python3 -m unittest tests.host.test_renpy7_native
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCH_DIR = ROOT / "runtime" / "renpy" / "native_patches_7"
SKIPPED = {"renpy.gl2.live2dmodel"}  # build_renpy7_native.sh SKIP: Live2D Cubism SDK


def patched_paths(patch):
    return [l.split()[1][2:] for l in patch.read_text().splitlines() if l.startswith("+++ ")]


class TestRenpy7Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = os.environ.get("RENPY_VITA_BUILD")
        if not build:
            raise unittest.SkipTest("RENPY_VITA_BUILD is not set; it must name the directory holding r7/")
        cls.r7 = Path(build) / "r7"
        cls.native = cls.r7 / "native"
        cls.pristine = {"renpy": cls.r7 / "renpy-src", "pygame_sdl2": cls.r7 / "pygame_sdl2-src"}
        for p in (cls.native / "jobs.txt", cls.native / "renpy7_native_inittab.c", cls.pristine["renpy"]):
            if not p.exists():
                raise unittest.SkipTest("missing %s (tests/device/renpy7_native/build_renpy7_native.sh)" % p)
        cls.patches = sorted(PATCH_DIR.glob("*.patch"))

    def test_series_applies_and_reproduces_the_build_tree(self):
        self.assertTrue(self.patches)
        touched = sorted({p for patch in self.patches for p in patched_paths(patch)})
        with tempfile.TemporaryDirectory() as tmp:
            for rel in touched:
                top, rest = rel.split("/", 1)
                src = self.pristine[top] / rest
                if src.exists():  # 0001 creates random/vita.h
                    (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(src, Path(tmp) / rel)
            for patch in self.patches:
                with open(patch, "rb") as f:
                    r = subprocess.run(["patch", "-p1", "-d", tmp, "--forward", "--no-backup-if-mismatch"], stdin=f,
                                       capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, "%s:\n%s" % (patch.name, r.stdout + r.stderr))
                self.assertNotIn("fuzz", r.stdout, patch.name)
            for rel in touched:
                self.assertEqual((Path(tmp) / rel).read_bytes(), (self.native / rel).read_bytes(), rel)

    def test_readme_lists_every_patch(self):
        readme = (PATCH_DIR / "README.md").read_text()
        for patch in self.patches:
            number = patch.name[:4]
            self.assertTrue(patch.name in readme or "`%s`" % number in readme, patch.name)

    def test_inittab_is_upstreams_static_list(self):
        setup_mods = []
        for setup in (self.pristine["pygame_sdl2"] / "Setup", self.pristine["renpy"] / "module" / "Setup"):
            for line in setup.read_text().splitlines():
                parts = line.partition("#")[0].split()
                if parts:
                    setup_mods.append(parts[0])
        inittab = (self.native / "renpy7_native_inittab.c").read_text()
        entries = re.findall(r'\{"([\w.]+)", (init\w+)\}', inittab)
        self.assertEqual([n for n, _ in entries], [m for m in setup_mods if m not in SKIPPED])
        self.assertEqual(len(entries), 63)
        self.assertIn("const int renpy7_native_module_count = 63;", inittab)
        gen = {}
        for d in (self.native / "renpy" / "module" / "gen-static", self.native / "pygame_sdl2" / "gen-static"):
            for c in d.glob("*.c"):
                gen[c.stem] = c
        for name, func in entries:
            self.assertEqual(func, "init" + name.replace(".", "_"))
            text = gen[name].read_text(errors="replace")
            self.assertRegex(text, r"(?m)^(__Pyx_)?PyMODINIT_FUNC %s\(void\)" % func, name)

    def test_site_keeps_upstreams_submodule_importer(self):
        upstream = (self.r7 / "renpy-build-ref" / "runtime" / "site2.py").read_text()
        ours = (ROOT / "runtime" / "python2" / "site.py").read_text()

        def block(text, start, end):
            return text[text.index(start):text.index(end)]

        self.assertEqual(block(ours, "class BuiltinSubmoduleImporter", "sys.meta_path.append"),
                         block(upstream, "class BuiltinSubmoduleImporter", "sys.meta_path.append"))
        for statement in ("sys.meta_path.append(BuiltinSubmoduleImporter())",
                          'sys.setdefaultencoding("utf-8")',
                          'def getpreferredencoding(do_setlocale=True):\n    return "utf-8"',
                          "locale.getpreferredencoding = getpreferredencoding",
                          'import Queue\nsys.modules["queue"] = Queue'):
            self.assertIn(statement, upstream)
            self.assertIn(statement, ours)

    def test_host_twin_imports_the_engine(self):
        twin = self.r7 / "host-twin" / "python2-renpy7"
        if not twin.is_file():
            self.skipTest("no host twin (tests/device/renpy7_native/build_host_twin7.sh)")
        env = dict(os.environ, PYTHONHOME=str(self.r7 / "host-python2"), SDL_VIDEODRIVER="dummy",
                   SDL_AUDIODRIVER="dummy")
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([str(twin), "-S", "-B", str(ROOT / "tests" / "device" / "renpy7_native" /
                                                          "run_host_twin7.py"), str(self.r7), "run_engine_import"],
                               capture_output=True, text=True, timeout=300, env=env, cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        self.assertIn("engine: renpy.import_all(): ok", r.stdout)
        self.assertIn("engine: native modules: 63 of 63 imported", r.stdout)
        self.assertEqual(r.stdout.count("(built-in)"), 63)
        self.assertIn("Ren'Py 7.8.7.", r.stdout)


    def test_walkdir_7_is_upstreams_but_for_the_listing(self):
        """vita_launcher.WALKDIR_7 is 7.8.7's renpy.loader.walkdir with only
        the entry types taken from _renpyvita.listdir_types (TEST_REPORT 7cq)."""
        src = (self.pristine["renpy"] / "renpy" / "loader.py").read_text()
        start = src.index("def walkdir(dir):")
        upstream = src[start:src.index("\n\n\n", start)].rstrip() + "\n"
        ns = {}
        exec(compile((ROOT / "runtime" / "python" / "vita_launcher.py").read_text(), "vita_launcher.py", "exec"), ns)
        ours = ns["WALKDIR_7"]
        lines = ours.splitlines()
        doc_end = next(i for i, l in enumerate(lines) if l.strip().endswith('stat per entry."""'))
        lines = [lines[0]] + lines[doc_end + 1:]
        back = "\n".join(l for l in lines if l.strip() != "import _renpyvita") + "\n"
        back = back.replace("for i, is_dir in _renpyvita.listdir_types(dir):", "for i in os.listdir(dir):")
        back = back.replace("        if is_dir:\n", '        if os.path.isdir(dir + "/" + i):\n')
        self.assertEqual(back, upstream)

    def test_renpy7_zip(self):
        """R7-3: the engine's Python as 2.7 bytecode, named for the Vita."""
        import zipfile
        path = self.r7 / "renpy7.zip"
        if not path.is_file():
            self.skipTest("no renpy7.zip (tests/device/renpy7_native/pack_renpy7_zip.sh)")
        names = zipfile.ZipFile(path).namelist()
        self.assertEqual([n for n in names if not n.endswith(".pyc")], [])
        for needed in ("renpy/__init__.pyc", "renpy/vc_version.pyc", "renpy/bootstrap.pyc", "renpy/test/testast.pyc",
                       "renpy/display/core.pyc", "pygame_sdl2/__init__.pyc", "_renpytfd.pyc"):
            self.assertIn(needed, names)
        self.assertFalse([n for n in names if "/common/" in n], "renpy/common is engine data, not in the zip")
        self.assertFalse([n for n in names if n.split("/")[-1][:-4] in ("render", "gl2draw", "renpysound")],
                         "native modules are linked in, never shadowed by bytecode")

    def test_engine_data_staged_under_r7(self):
        """R7-3: renpy.py, renpy/common compiled by 7.8.7 and the fixture,
        under r7/ in the VPK (tools/stage_engine_data.py)."""
        cmake = self.r7 / "engine-data" / "vpk_files.cmake"
        if not cmake.is_file():
            self.skipTest("no staged Ren'Py 7 engine data (docs/NATIVE_BUILD.md)")
        text = cmake.read_text()
        self.assertIn("set(RENPYVITA_R7_ENGINE_VPK_FILES", text)
        targets = re.findall(r'"([^"]+)"\n', text)
        self.assertTrue(targets and all(t.startswith("r7/") for t in targets), targets[:3])
        for needed in ("r7/renpy.py", "r7/renpy/common/00start.rpyc", "r7/renpy/common/_compat/styles.rpymc",
                       "r7/fixture/boot_game7/game/script.rpyc"):
            self.assertIn(needed, targets)
        common = self.r7 / "engine-data" / "renpy" / "common"
        for rpy in common.rglob("*.rpy"):
            self.assertTrue(rpy.with_suffix(".rpyc").is_file(), rpy)

    def run_twin(self, func):
        twin = self.r7 / "host-twin" / "python2-renpy7"
        if not twin.is_file() or not (self.r7 / "renpy7.zip").is_file():
            self.skipTest("no host twin or renpy7.zip")
        env = dict(os.environ, PYTHONHOME=str(self.r7 / "host-python2"), SDL_AUDIODRIVER="dummy")
        if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            self.skipTest("needs a display for GL (WSLg): the dummy driver has none")
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([str(twin), "-S", "-B", str(ROOT / "tests" / "device" / "renpy7_native" /
                                                          "run_host_twin7.py"), str(self.r7), func],
                               capture_output=True, text=True, timeout=300, env=env, cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        return r.stdout

    def test_device_entry_point_boots_the_fixture(self):
        """renpy7_check.run_boot_fixture(), under the device's path model:
        the Ren'Py 7 fixture reaches its last mark."""
        out = self.run_twin("run_boot_fixture")
        self.assertIn("BOOT-FIXTURE: dialogue shown", out)
        self.assertIn("RESULT run_boot_fixture PASS", out)

    def test_device_entry_point_runs_a_users_game(self):
        """renpy7_check.run_game() on a folder with a space and an accent."""
        out = self.run_twin("run_game")
        self.assertIn("BOOT-FIXTURE: dialogue shown", out)
        self.assertIn("game folder after the run: ['game', 'log.txt']", out)


if __name__ == "__main__":
    unittest.main()
