"""Host tests for the Ren'Py 7 runtime's Python 2.7.18 (D-068,
docs/RENPY7_PLAN.md R7-1).

- third_party/patches/cpython-2.7.18-vita-*.patch apply to the pristine
  tarball and reproduce the tree the Vita build compiled;
- python27.zip (tools/pack_python27_zip.py) holds bytecode only, every code
  object names its path on the Vita, and the modules Ren'Py 7 needs are in
  it (python-future's builtins import socket and subprocess, so those are
  checked as importable without the fcntl module the Vita lacks);
- runtime/python2/renpy7_selftest.py passes under the host interpreter
  restricted like the Vita (no fcntl), so a device failure is the device's.

Needs the build tree (not repository content):

    RENPY_VITA_BUILD=$PWD/../build-cpython \\
        python3 -m unittest tests.host.test_python2_runtime
"""

import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCHES = sorted((ROOT / "third_party" / "patches").glob("cpython-2.7.18-vita-*.patch"))
SELFTEST = ROOT / "runtime" / "python2" / "renpy7_selftest.py"

# Run under the host Python 2.7: python27.zip first, the host's compiled
# modules (zlib, _socket, ...) after it, fcntl absent as on the Vita.
VITA_LIKE = r'''
import imp, sys
ARGS = sys.argv[1:]
sys.argv = [""]  # as renpy7.bin's interpreter has it (pyhost2.c)
sys.path[:] = [ARGS[0], ARGS[1]]
sys.modules["fcntl"] = None
'''


class TestPython2Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = os.environ.get("RENPY_VITA_BUILD")
        if not build:
            raise unittest.SkipTest("RENPY_VITA_BUILD is not set; it must name the directory holding r7/")
        cls.r7 = Path(build) / "r7"
        cls.py2 = cls.r7 / "host-python2" / "bin" / "python2.7"
        cls.zip = cls.r7 / "python27.zip"
        for p in (cls.py2, cls.zip, cls.r7 / "Python-2.7.18.tgz", cls.r7 / "Python-2.7.18"):
            if not p.exists():
                raise unittest.SkipTest("missing %s (tests/device/cpython2/build_cpython2.sh, build_python27_zip.sh)" % p)
        cls.dynload = cls.r7 / "host-python2" / "lib" / "python2.7" / "lib-dynload"

    def run_py2(self, code, *args):
        return subprocess.run([str(self.py2), "-S", "-c", VITA_LIKE + code, str(self.zip), str(self.dynload)] +
                              list(args), capture_output=True, text=True, timeout=120)

    def test_patches_reproduce_the_build_tree(self):
        self.assertEqual([p.name for p in PATCHES],
                         ["cpython-2.7.18-vita-fairgil.patch", "cpython-2.7.18-vita-newlib.patch",
                          "cpython-2.7.18-vita-threadstack.patch"])
        with tempfile.TemporaryDirectory() as tmp:
            with tarfile.open(self.r7 / "Python-2.7.18.tgz") as t:
                t.extractall(tmp, filter="data")
            src = Path(tmp) / "Python-2.7.18"
            for p in PATCHES:
                with open(p, "rb") as f:
                    subprocess.run(["patch", "-s", "-p1", "-d", str(src)], stdin=f, check=True)
            for rel in ("Lib/subprocess.py", "Modules/posixmodule.c", "Modules/socketmodule.c",
                        "Modules/timemodule.c", "Python/thread_pthread.h", "Python/ceval.c"):
                self.assertEqual((src / rel).read_bytes(), (self.r7 / "Python-2.7.18" / rel).read_bytes(), rel)

    def test_zip_holds_bytecode_named_for_the_vita(self):
        with zipfile.ZipFile(self.zip) as z:
            names = z.namelist()
        self.assertTrue(names)
        self.assertEqual([n for n in names if not n.endswith(".pyc")], [])
        for needed in ("os.pyc", "subprocess.pyc", "socket.pyc", "threading.pyc", "encodings/utf_8.pyc",
                       "future/utils/__init__.pyc", "builtins/__init__.pyc", "six.pyc", "typing.pyc",
                       "ecdsa/__init__.pyc", "rsa/__init__.pyc", "pyasn1/__init__.pyc"):
            self.assertIn(needed, names)
        self.assertFalse([n for n in names if n.startswith(("test/", "idlelib/", "lib-tk/", "ctypes/"))])
        r = self.run_py2('import json; print(json.__file__); print(json.load.__code__.co_filename)')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("app0:/python27.zip/json/__init__.py", r.stdout)

    def test_renpy7_dependencies_import_without_fcntl(self):
        r = self.run_py2('import builtins, future.standard_library, subprocess, socket, six, typing, ecdsa\n'
                         'sys.stdout.write("ok %s" % subprocess.fcntl)')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ok None", r.stdout)

    SELFTEST_RUNNER = r'''
m = imp.new_module("_renpyvita")
m.log = lambda s: sys.stdout.write(s + "\n")
sys.modules["_renpyvita"] = m
g = {"__name__": "__renpyvita__"}
exec(compile(open(ARGS[2]).read(), "renpy7_selftest.py", "exec"), g)
sys.stdout.write("RESULT %s\n" % g["RESULT"])
'''

    def run_selftest(self, prefix=()):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run(list(prefix) + [str(self.py2), "-S", "-c", VITA_LIKE + self.SELFTEST_RUNNER,
                                               str(self.zip), str(self.dynload), str(SELFTEST)],
                               capture_output=True, text=True, timeout=120, cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("17 of 17 checks passed -> PASS", r.stdout, r.stdout)
        self.assertIn("RESULT True", r.stdout)
        return r.stdout

    def test_selftest_passes_on_the_host(self):
        self.run_selftest()

    def test_selftest_passes_with_the_vitas_scheduling(self):
        """The Vita does not preempt a running thread for one it wakes, so
        Python 2's stock GIL release-and-retake starved the other thread
        there (device run A: 1 tick in 0.3 s). One core and SCHED_BATCH (no
        wake-up preemption, allowed without root) do the same on Linux:
        stock 2.7.18 got 7 ticks, the fair hand-off 26 (TEST_REPORT 7cm).
        The host interpreter is built with -DPY_FAIR_GIL."""
        if not (shutil.which("chrt") and shutil.which("taskset")):
            self.skipTest("needs chrt and taskset (util-linux)")
        out = self.run_selftest(["chrt", "-b", "0", "taskset", "-c", "0"])
        self.assertIn("PASS GIL hand-off", out)
        self.assertIn("PASS GIL hand-back", out)

    def test_selftest_passes_on_the_static_host_twin(self):
        """The interpreter with the Ren'Py 7 native modules linked in and the
        site module from python27.zip (build_host_twin7.sh, R7-2), as
        renpy7.bin: the native-layer check runs for real there."""
        twin = self.r7 / "host-twin" / "python2-renpy7"
        if not twin.is_file():
            self.skipTest("no host twin (tests/device/renpy7_native/build_host_twin7.sh)")
        code = r'''
import imp, sys
ARGS = sys.argv[1:]
sys.argv = [""]
sys.path[:] = [ARGS[0], ARGS[1]]
sys.modules["fcntl"] = None
import site
m = imp.new_module("_renpyvita")
m.log = lambda s: sys.stdout.write(s + "\n")
m.native_module_count = 63
sys.modules["_renpyvita"] = m
g = {"__name__": "__renpyvita__"}
exec(compile(open(ARGS[2]).read(), "renpy7_selftest.py", "exec"), g)
sys.stdout.write("RESULT %s site %s\n" % (g["RESULT"], site.__file__))
'''
        env = dict(os.environ, PYTHONHOME=str(self.r7 / "host-python2"))
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([str(twin), "-S", "-B", "-c", code, str(self.zip), str(self.dynload), str(SELFTEST)],
                               capture_output=True, text=True, timeout=120, cwd=tmp, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("17 of 17 checks passed -> PASS", r.stdout, r.stdout)
        self.assertIn("PASS Ren'Py 7 native layer", r.stdout)
        self.assertIn("63 built-in modules, utf-8, submodule importer; imported _renpybidi, pygame_sdl2.error", r.stdout)
        self.assertIn("RESULT True site " + str(self.zip) + "/site.pyc", r.stdout)

if __name__ == "__main__":
    unittest.main()
