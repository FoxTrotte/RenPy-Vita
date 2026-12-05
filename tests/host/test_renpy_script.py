"""Host rehearsal of ``run_script()`` against the real upstream package.

Phase 12 hands a whole ``.rpyc`` to upstream's own parser
(``renpy.script.Script.read_rpyc_data``) and unpickles the slot with a
subclass of ``renpy.compat.pickle.Unpickler``. That cannot be checked with the
stand-in ``renpy`` package used by ``test_renpy_check.py``: the point is that
the *pinned upstream source* accepts the container.

This test therefore runs a child interpreter with the pinned ``renpy.zip`` and
the host builds of the three Cython modules. Those artefacts are build output,
not repository content, so the test skips unless they are pointed at:

    RENPY_VITA_BUILD   directory holding renpy.zip, host-modules/*.so and
                       (by default) host-python/bin/python3.12
    RENPY_VITA_HOST_PYTHON
                       optional override for the interpreter to use; it must
                       be CPython 3.12 because the host modules are built for
                       that ABI

On the development machine:

    RENPY_VITA_BUILD=$PWD/../build-cpython \\
        python3 -m unittest discover -s tests/host -p "test_*.py"

The child is a separate process so a crash in the Cython modules or a polluted
``sys.path`` cannot take the rest of the suite with it, and so the test proves
the same import order the device uses (renpy.object, renpy.ast, renpy.script).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CHECK_SCRIPT = ROOT / "runtime" / "python" / "renpy_check.py"
AST_FIXTURE = ROOT / "assets" / "generated" / "fixture_script_ast.rpyc"
HOSTILE_FIXTURE = ROOT / "assets" / "generated" / "fixture_script_hostile.rpyc"

CHILD_SOURCE = r'''
import importlib.util
import io
import json
import sys

build, root = sys.argv[1], sys.argv[2]
sys.path.insert(0, build + "/renpy.zip")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


for name in ("pydict", "cslots", "astsupport"):
    load("renpy." + name, build + "/host-modules/" + name + ".so")

check = load("renpy_check_under_test", root + "/runtime/python/renpy_check.py")

with open(root + "/assets/generated/fixture_script_ast.rpyc", "rb") as f:
    ast = f.read()
with open(root + "/assets/generated/fixture_script_hostile.rpyc", "rb") as f:
    hostile = f.read()
with open(root + "/assets/generated/fixture_game.rpyc", "rb") as f:
    game = f.read()

import renpy.script

slots = {}
for slot in (2, 1):
    payload = renpy.script.Script.read_rpyc_data(None, io.BytesIO(game), slot)
    slots[str(slot)] = check.run_game_script(payload, slot)

print(json.dumps({
    "valid": check.run_script(ast, hostile),
    "hostile_as_script": check.run_script(hostile, hostile),
    "slot": check._read_script_slot(ast)[0],
    "game": slots,
    "modules": sorted(m for m in sys.modules
                      if m == "renpy" or m.startswith("renpy.")),
}))
'''


def _probe_paths():
    """Return (python, build) or raise SkipTest with the reason."""

    build_text = os.environ.get("RENPY_VITA_BUILD")
    if not build_text:
        raise unittest.SkipTest(
            "RENPY_VITA_BUILD is not set; it must name the directory holding "
            "renpy.zip and host-modules/*.so"
        )

    build = Path(build_text)
    python = Path(
        os.environ.get(
            "RENPY_VITA_HOST_PYTHON",
            str(build / "host-python" / "bin" / "python3.12"),
        )
    )

    required = [python, build / "renpy.zip"] + [
        build / "host-modules" / (name + ".so")
        for name in ("pydict", "cslots", "astsupport")
    ]
    for path in required:
        if not path.exists():
            raise unittest.SkipTest(f"missing build artefact: {path}")

    for path in (CHECK_SCRIPT, AST_FIXTURE, HOSTILE_FIXTURE):
        if not path.exists():
            raise unittest.SkipTest(f"missing repository file: {path}")

    return python, build


class TestUpstreamScriptLoader(unittest.TestCase):
    """run_script() with the pinned renpy.zip and Cython modules."""

    @classmethod
    def setUpClass(cls):
        python, build = _probe_paths()

        probe = subprocess.run(
            [str(python), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if probe.returncode != 0:
            raise unittest.SkipTest(
                f"{python} did not run: {probe.stderr.strip()}"
            )
        if probe.stdout.strip() != "3.12":
            raise unittest.SkipTest(
                f"host modules need CPython 3.12, {python} is {probe.stdout.strip()}"
            )

        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        run = subprocess.run(
            [str(python), "-c", CHILD_SOURCE, str(build), str(ROOT)],
            capture_output=True,
            text=True,
            timeout=300,
            env=env,
        )
        if run.returncode != 0:
            raise AssertionError(
                "upstream script probe failed\n"
                f"exit: {run.returncode}\nstdout:\n{run.stdout}\nstderr:\n{run.stderr}"
            )
        cls.result = json.loads(run.stdout)

    def test_container_parses_with_upstream_reader(self):
        valid = self.result["valid"]

        self.assertEqual(valid["format"], "rpyc2")
        self.assertEqual(valid["slot"], 2, "slot 2 is the static-transform slot")
        self.assertEqual(self.result["slot"], 2)

    def test_payload_loads_as_engine_statements(self):
        valid = self.result["valid"]

        self.assertTrue(valid["ok"], valid)
        self.assertEqual(valid["script_version"], 5003000)
        self.assertEqual(valid["data_version"], 5003000)
        self.assertEqual(valid["statement_count"], 2)
        self.assertEqual(valid["statement_types"], "Say,Menu")
        self.assertEqual(valid["error"], "")

    def test_hostile_slot_is_refused(self):
        valid = self.result["valid"]

        self.assertTrue(valid["hostile_rejected"], valid)
        self.assertIn("blocked global os.system", valid["hostile_error"])

    def test_hostile_container_cannot_be_loaded_as_the_script(self):
        # Same container, but handed in as the script to load: the parser must
        # succeed and the whitelist must still refuse the payload.
        hostile = self.result["hostile_as_script"]

        self.assertFalse(hostile["ok"])
        self.assertIn("UnpicklingError", hostile["error"])
        self.assertIn("blocked global os.system", hostile["error"])

    def test_engine_imports_come_from_the_pinned_package(self):
        modules = self.result["modules"]

        for name in ("renpy", "renpy.object", "renpy.ast", "renpy.script",
                     "renpy.compat.pickle"):
            with self.subTest(module=name):
                self.assertIn(name, modules)

    def test_real_compiled_fixture_loads_both_slots(self):
        game = self.result["game"]

        for slot in ("2", "1"):
            with self.subTest(slot=slot):
                result = game[slot]
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["slot"], int(slot))
                self.assertEqual(result["version"], 5003000)
                self.assertEqual(result["labels"], "start,next")
                self.assertEqual(result["say_text"], "Hello from the fixture.")
                self.assertEqual(result["menu_items"], 2)
                self.assertEqual(result["menu_captions"], "Continue?|Stop.")
                self.assertEqual(result["jump_target"], "next")
                self.assertEqual(result["error"], "")

    def test_slot2_is_transformed_and_slot1_is_raw(self):
        game = self.result["game"]

        self.assertIn("TranslateSay", game["2"]["start_types"])
        self.assertNotIn("TranslateSay", game["1"]["start_types"])


class TestWhitelistIsShared(unittest.TestCase):
    """Both phases must use one policy, not two copies that can drift."""

    @classmethod
    def setUpClass(cls):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "renpy_check_under_test", CHECK_SCRIPT
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cls.check = module

    def test_engine_names_are_allowed(self):
        self.assertTrue(self.check._is_allowed("renpy", "Script"))
        self.assertTrue(self.check._is_allowed("renpy.ast", "Say"))

    def test_dangerous_names_are_not_allowed(self):
        for module, name in (("os", "system"), ("posix", "system"),
                             ("builtins", "eval"), ("subprocess", "Popen")):
            with self.subTest(module=module, name=name):
                self.assertFalse(self.check._is_allowed(module, name))


if __name__ == "__main__":
    unittest.main()
