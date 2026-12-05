"""Experiment only (TEST_REPORT 7da): a Ren'Py 7 game under Ren'Py 8.5.3 on
the host twin, with the Python 2 layer of r8fix.py. Not part of the app.

    B=<build-cpython>; G=<a hardlinked copy of the game, cache/ and saves/
    real copies, zz_renpyvita_probe.rpy added to game/>
    TWIN_GAME=$G SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
        $B/host-python/bin/python3.12 -S run_r8_fixed.py \
        tests/device/renpy_native/run_host_twin.py $B/host-twin/site play

r8fix patches renpy.compat.fixes (Python 2 syntax: an upstream bug turned
0.0 into 0o.0; `except X, e`; the name `nonlocal`) and renpy.python (code
from Ren'Py 7 .rpyc files, py == 2: Python 2 division, list-returning
keys/items/map, cmp sorts, __nonzero__, identity hash), and adds the Python 2
names the game imports (time.clock, itertools.izip, collections.Iterable...).
pycode_dump.py lists the Python blocks of a game's scripts.rpa and scans
them for Python 2-only features.
"""
import importlib.abc, importlib.util, re, runpy, sys, tokenize, token

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from r8fix import patch, patch_python, install_builtins


class Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name not in ("renpy.compat.fixes", "renpy.python"):
            return None
        sys.meta_path.remove(self)
        spec = importlib.util.find_spec(name)
        sys.meta_path.insert(0, self)
        loader = spec.loader
        orig_exec = loader.exec_module

        def exec_module(module):
            orig_exec(module)
            if name == "renpy.python":
                patch_python(module)
            else:
                patch(module)
        loader.exec_module = exec_module
        return spec


install_builtins()
sys.meta_path.insert(0, Finder())
script = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
