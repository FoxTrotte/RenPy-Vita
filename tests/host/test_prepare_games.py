"""Game preparation on a PC (D-073, TEST_REPORT 7dw): prepare-games.bat /
prepare-games.sh -> tools/prepare_games.py (detection, downloads, movies) and
tools/renpy7_prepare.py (Ren'Py 7 first starts), and what the Vita does with
the result (runtime/python/vita_launcher.py, PREPARED FILES):

- the Vita copies prepared files into a game only where they belong, only
  when they are the PC's (sha256), only over the .rpyc the PC started from,
  once per manifest;
- the caches' headers name the Ren'Py release, not the build, and the screen
  cache's digest is the Vita's 32-bit hash on a 64-bit PC as well (a model of
  CPython 2.7's hashes, checked against the host's Python 2 when
  RENPY_VITA_BUILD names the build tree);
- the PC tool finds games and their Python, refuses downloads that are not
  the pinned file and archive members outside their folder, and reuses
  movies an earlier run converted.

    PYTHONPATH=. python3 -m unittest tests.host.test_prepare_games
"""

import hashlib
import importlib.util
import io
import json
import os
import pickle
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"
TOOLS = ROOT / "tools"


def load_launcher():
    ns = {"__name__": "vita_launcher_prepared_test"}
    exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
    return ns


def load_tool(name):
    sys.path.insert(0, str(TOOLS))
    try:
        spec = importlib.util.spec_from_file_location(name + "_under_test", TOOLS / (name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(TOOLS))


def sha(data):
    return hashlib.sha256(data).hexdigest()


class TestInstallPreparedFiles(unittest.TestCase):
    """vita_launcher.install_prepared_files: the Vita's side."""

    ENGINE = "7.8.7.25031702+unofficial"

    def setUp(self):
        self.ns = load_launcher()
        self.tmp = tempfile.mkdtemp()
        self.game = os.path.join(self.tmp, "games", "My Game")
        self.gamedir = os.path.join(self.game, "game")
        os.makedirs(os.path.join(self.gamedir, "sub"))
        self.cache = os.path.join(self.tmp, "cache", "My Game")
        self.write(os.path.join(self.gamedir, "script.rpy"), b"label start:\n")
        self.write(os.path.join(self.gamedir, "script.rpyc"), b"old rpyc")
        self.write(os.path.join(self.gamedir, "sub", "new.rpy"), b"label new:\n")
        self.files = []

    def tearDown(self):
        shutil.rmtree(self.tmp)

    @staticmethod
    def write(path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def read(self, rel):
        with open(os.path.join(self.gamedir, *rel.split("/")), "rb") as f:
            return f.read()

    def add(self, rel, data, replaces=None, store=None):
        digest = sha(data)
        self.write(os.path.join(self.cache, "prepared", "files", digest), data if store is None else store)
        self.files.append({"path": rel, "size": len(data), "sha256": digest, "replaces": replaces})

    def manifest(self, **over):
        m = {"format": 1, "engine": "7.8.7.25031702", "python": 2, "gamedir": "game", "files": self.files}
        m.update(over)
        self.write(os.path.join(self.cache, "prepared", "manifest.json"), json.dumps(m).encode())

    def install(self, engine=None, py=2):
        return self.ns["install_prepared_files"](self.game, self.cache, engine or self.ENGINE, py)

    def test_installs_caches_and_rpyc(self):
        self.add("cache/renpyvita-init.bin", b"init")
        self.add("cache/bytecode-27.rpyb", b"bytecode")
        self.add("script.rpyc", b"new rpyc", replaces={"size": 8, "sha256": sha(b"old rpyc")})
        self.add("sub/new.rpyc", b"compiled new")
        self.manifest()
        lines = self.install()
        self.assertIn("2 cache files and 2 compiled scripts", lines[0])
        self.assertEqual(self.read("cache/renpyvita-init.bin"), b"init")
        self.assertEqual(self.read("script.rpyc"), b"new rpyc")
        self.assertEqual(self.read("sub/new.rpyc"), b"compiled new")
        self.assertFalse([n for n in os.listdir(self.gamedir) if n.endswith(".renpyvita-new")])

    def test_once_per_manifest(self):
        self.add("cache/renpyvita-init.bin", b"init")
        self.manifest()
        self.assertTrue(self.install())
        self.write(os.path.join(self.gamedir, "cache", "renpyvita-init.bin"), b"written by the Vita since")
        self.assertEqual(self.install(), [])
        self.assertEqual(self.read("cache/renpyvita-init.bin"), b"written by the Vita since")
        self.files.append({"path": "cache/screens.rpyb", "size": 1, "sha256": sha(b"s"), "replaces": None})
        self.write(os.path.join(self.cache, "prepared", "files", sha(b"s")), b"s")
        self.manifest()  # a new preparation: installed again
        self.assertIn("2 cache files", self.install()[0])

    def test_keeps_a_different_rpyc(self):
        self.add("script.rpyc", b"new rpyc", replaces={"size": 3, "sha256": sha(b"other")})
        self.manifest()
        lines = self.install()
        self.assertIn("0 cache files and 0 compiled scripts", lines[0])
        self.assertTrue(any("not the one the PC started from" in l for l in lines))
        self.assertEqual(self.read("script.rpyc"), b"old rpyc")

    def test_rpyc_needs_its_source(self):
        self.add("gone.rpyc", b"x")
        self.add("sub/new.rpyc", b"y", replaces={"size": 1, "sha256": sha(b"z")})
        self.manifest()
        lines = self.install()
        self.assertTrue(any("gone.rpyc: no source script" in l for l in lines))
        self.assertTrue(any("sub/new.rpyc: the game has no .rpyc where the PC had one" in l for l in lines))
        self.assertFalse(os.path.exists(os.path.join(self.gamedir, "gone.rpyc")))

    def test_refuses_paths_and_kinds(self):
        for rel in ("../escape.rpyc", "/abs.rpyc", "cache/../script.rpyc", "a\\b.rpyc", "c:x.rpyc",
                    "script.rpy", "cache/persistent", "saves/x.rpyc", "options.py", "cache/sub/bytecode-27.rpyb"):
            self.files.append({"path": rel, "size": 1, "sha256": sha(b"q"), "replaces": None})
        self.write(os.path.join(self.cache, "prepared", "files", sha(b"q")), b"q")
        self.manifest()
        lines = self.install()
        self.assertIn("0 cache files and 0 compiled scripts", lines[0])
        self.assertEqual(sum("not a file the PC tool prepares" in l for l in lines), 10)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "games", "escape.rpyc")))
        self.assertEqual(self.read("script.rpy"), b"label start:\n")

    def test_damaged_copy_is_skipped(self):
        self.add("cache/renpyvita-init.bin", b"init", store=b"in")
        self.manifest()
        lines = self.install()
        self.assertTrue(any("not the PC's" in l for l in lines))
        self.assertFalse(os.path.exists(os.path.join(self.gamedir, "cache", "renpyvita-init.bin")))

    def test_other_engine_or_format(self):
        self.add("cache/renpyvita-init.bin", b"init")
        self.manifest()
        self.assertIn("not used", self.install(engine="8.5.3.25101602", py=3)[0])
        self.manifest(format=2)
        self.assertIn("another version of the PC tool", self.install()[0])
        self.manifest(gamedir="../x")
        self.assertIn("bad game folder name", self.install()[0])
        self.assertFalse(os.path.exists(os.path.join(self.gamedir, "cache", "renpyvita-init.bin")))

    def test_nothing_prepared(self):
        self.assertEqual(self.install(), [])


class TestInstallPreparedFilesPython2(unittest.TestCase):
    """The same install under the host's CPython 2.7 (renpy7.bin's Python):
    json gives unicode there."""

    CHILD = (
        "import hashlib, json, os, sys\n"
        "ns = {'__name__': 'vita_launcher'}\n"
        "exec(compile(open(sys.argv[1], 'rb').read(), 'vita_launcher.py', 'exec'), ns)\n"
        "root = sys.argv[2]\n"
        "game = os.path.join(root, 'games', u'Caf\\u00e9 Game')\n"
        "os.makedirs(os.path.join(game, 'game'))\n"
        "open(os.path.join(game, 'game', 'script.rpy'), 'wb').write(b'label start:\\n')\n"
        "cache = os.path.join(root, 'cache', u'Caf\\u00e9 Game')\n"
        "os.makedirs(os.path.join(cache, 'prepared', 'files'))\n"
        "files = []\n"
        "for rel, data in (('script.rpyc', b'compiled'), ('cache/renpyvita-screens.bin', b'screens')):\n"
        "    d = hashlib.sha256(data).hexdigest()\n"
        "    open(os.path.join(cache, 'prepared', 'files', d), 'wb').write(data)\n"
        "    files.append({'path': rel, 'size': len(data), 'sha256': d, 'replaces': None})\n"
        "m = {'format': 1, 'engine': '7.8.7.25031702', 'python': 2, 'gamedir': 'game', 'files': files}\n"
        "open(os.path.join(cache, 'prepared', 'manifest.json'), 'wb').write(json.dumps(m).encode('utf-8'))\n"
        "lines = ns['install_prepared_files'](game, cache, '7.8.7.25031702+unofficial', sys.version_info[0])\n"
        "again = ns['install_prepared_files'](game, cache, '7.8.7.25031702+unofficial', sys.version_info[0])\n"
        "print(json.dumps([lines, again, open(os.path.join(game, 'game', 'script.rpyc'), 'rb').read().decode()]))\n")

    def test_install_on_python2(self):
        build = os.environ.get("RENPY_VITA_BUILD")
        py2 = Path(build or "/nonexistent") / "r7" / "host-python2" / "bin" / "python2.7"
        if not py2.is_file():
            self.skipTest("RENPY_VITA_BUILD has no r7/host-python2 (the host CPython 2.7)")
        tmp = tempfile.mkdtemp()
        try:
            r = subprocess.run([str(py2), "-c", self.CHILD, str(LAUNCHER), tmp], capture_output=True, text=True,
                               timeout=60, env=dict(os.environ, LC_ALL="C.UTF-8"))
            self.assertEqual(r.returncode, 0, r.stderr)
            lines, again, rpyc = json.loads(r.stdout.splitlines()[-1])
            self.assertIn("1 cache files and 1 compiled scripts", lines[0])
            self.assertEqual(again, [])
            self.assertEqual(rpyc, "compiled")
        finally:
            shutil.rmtree(tmp)


class TestPortableCaches(unittest.TestCase):
    """Cache headers by release; the screen cache's digest as on the Vita."""

    def setUp(self):
        self.ns = load_launcher()

    def test_engine_release(self):
        f = self.ns["engine_release"]
        self.assertEqual(f("7.8.7.25031702+unofficial"), "7.8.7.25031702")
        self.assertEqual(f("7.8.7.25031702"), "7.8.7.25031702")
        self.assertEqual(f(None), "")

    def test_paging_index_header(self):
        import types
        renpy = types.SimpleNamespace(version_only="7.8.7.25031702")
        match = self.ns["_paging_index_matches"]
        fmt = self.ns["PAGING_INDEX_FORMAT"]
        self.assertTrue(match({"format": fmt, "renpy": "7.8.7.25031702+unofficial"}, renpy))
        self.assertTrue(match({"format": fmt, "renpy": "7.8.7.25031702"}, renpy))
        self.assertFalse(match({"format": fmt - 1, "renpy": "7.8.7.25031702"}, renpy))
        self.assertFalse(match({"format": fmt, "renpy": "7.8.6.24091702"}, renpy))
        self.assertFalse(match(None, renpy))

    def test_screen_cache_reads_old_header(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "renpyvita-screens.bin")
            f = self.ns["_ScreenCacheFile"](path, "OLD")
            f.put(("x + 1", "game/s.rpy", 3, 0), b"payload")
            f.close()
            self.assertIsNone(self.ns["_ScreenCacheFile"](path, "NEW").get(("x + 1", "game/s.rpy", 3, 0)))
            again = self.ns["_ScreenCacheFile"](path, "NEW", ("OLD",))
            self.assertEqual(again.get(("x + 1", "game/s.rpy", 3, 0)), b"payload")
        finally:
            shutil.rmtree(tmp)


def _wrap(x, bits):
    x &= (1 << bits) - 1
    return x - (1 << bits) if x >> (bits - 1) else x


def py2_hash(obj, bits):
    """CPython 2.7.18's hash (no randomisation) in a C long of `bits`:
    string_hash/unicode_hash, int_hash, tuplehash."""
    if isinstance(obj, (bytes, str)):
        units = list(obj) if isinstance(obj, bytes) else [ord(c) for c in obj]
        if not units:
            return 0
        x = _wrap(units[0] << 7, bits)
        for c in units:
            x = _wrap(1000003 * x, bits) ^ c
        x ^= len(units)
        x = _wrap(x, bits)
        return -2 if x == -1 else x
    if isinstance(obj, int):
        return -2 if obj == -1 else obj
    if isinstance(obj, tuple):
        x, mult = 0x345678, 1000003
        n = len(obj)
        for item in obj:
            n -= 1
            y = py2_hash(item, bits)
            x = _wrap((x ^ y) * mult, bits)
            mult = _wrap(mult + 82520 + n + n, bits)
        x = _wrap(x + 97531, bits)
        return -2 if x == -1 else x
    raise TypeError(obj)


KEYS = [(u"gui.text_size", u"game/screens.rpy", 12, 0),
        (u"[p.name for p in party if p.hp > 0]", u"game/hud.rpy", 345, 8192),
        (u"_(u'Café du monde')", u"game/tl/fr/screens.rpy", 7, 0),
        (u"", u"game/x.rpy", 0, 0),
        (u"renpy.get_screen('say') is not None and store.quick_menu", u"renpy/common/00gui.rpy", 1, 4096)]
KEYS += [(u"expr_%d * %d" % (i, i * 7919), u"game/scripts/f%d.rpy" % i, i * 13, (i % 3) * 4096) for i in range(200)]


class TestScreenCacheDigest(unittest.TestCase):

    def test_model_32_is_low_bits_of_64(self):
        digest = load_launcher()["_screen_cache_digest"]
        for key in KEYS:
            h64, h32 = py2_hash(key, 64), py2_hash(key, 32)
            low = _wrap(h64, 32)
            self.assertEqual(-2 if low == -1 else low, h32, key)

    def test_launcher_digest_on_host_python2(self):
        """The model against the host's real 64-bit CPython 2.7, and the
        launcher's digest there against the model's 32-bit value."""
        build = os.environ.get("RENPY_VITA_BUILD")
        py2 = Path(build or "/nonexistent") / "r7" / "host-python2" / "bin" / "python2.7"
        if not py2.is_file():
            self.skipTest("RENPY_VITA_BUILD has no r7/host-python2 (the host CPython 2.7)")
        child = ("import json, sys\n"
                 "ns = {'__name__': 'vita_launcher'}\n"
                 "exec(compile(open(sys.argv[1], 'rb').read(), 'vita_launcher.py', 'exec'), ns)\n"
                 "keys = [tuple(k) for k in json.loads(sys.stdin.read())]\n"
                 "print(json.dumps([[hash(k), ns['_screen_cache_digest'](k), sys.maxint] for k in keys]))\n")
        r = subprocess.run([str(py2), "-c", child, str(LAUNCHER)], input=json.dumps(KEYS), capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        for key, (real, digest, maxint) in zip(KEYS, json.loads(r.stdout)):
            self.assertEqual(maxint, 2 ** 63 - 1)
            self.assertEqual(real, py2_hash(key, 64), key)
            self.assertEqual(digest, py2_hash(key, 32), key)


class TestAskForFolders(unittest.TestCase):
    """Folders dropped into the window: Enter adds them; Enter on an empty
    line starts, once there is a game."""

    def setUp(self):
        self.tool = load_tool("prepare_games")
        self.tmp = tempfile.mkdtemp()
        self.games = []
        for name in ("One Game", "Two"):
            os.makedirs(os.path.join(self.tmp, name, "game"))
            self.games.append(os.path.join(self.tmp, name))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def ask(self, lines):
        from unittest import mock
        prompts = []
        feed = iter(lines)

        def fake_input(prompt=""):
            prompts.append(prompt)
            try:
                return next(feed)
            except StopIteration:
                raise EOFError
        out = io.StringIO()
        with mock.patch("builtins.input", fake_input), mock.patch.object(self.tool, "say",
                                                                          lambda *a: out.write(" ".join(a) + "\n")):
            found = self.tool.ask_for_folders()
        return found, prompts, out.getvalue()

    def test_enter_starts_only_once_there_is_a_game(self):
        one, two = self.games
        found, prompts, text = self.ask(["", '"%s"' % one, '"%s"' % two, '"%s"' % one, ""])
        self.assertEqual(found, [one, two])
        self.assertEqual(len(prompts), 5)
        self.assertIn("game folder", prompts[0])
        self.assertIn("Enter to start", prompts[-1])
        self.assertIn("drop a game's folder into this window first", text)
        self.assertIn("2 games ready", text)
        self.assertIn("already in the list", text)


class TestEnginePatches(unittest.TestCase):
    """runtime/renpy/python_patches_7 applied to renpy.org's Ren'Py by the
    PC tool, as pack_renpy7_zip.sh applies them to renpy7.zip."""

    OLD = ["        self.images = [ image(i) for i in args[1::2] ]", "",
           "        # Only supports all the images having the same oversample factor",
           "        self.oversample = self.images[0].get_oversample()", "", "    def get_hash(self):",
           "        rv = 0"]

    def setUp(self):
        self.tool = load_tool("prepare_games")
        self.tmp = tempfile.mkdtemp()
        self.im = os.path.join(self.tmp, "renpy", "display", "im.py")
        os.makedirs(os.path.dirname(self.im))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, lines, eol="\n"):
        with open(self.im, "wb") as f:
            f.write(eol.join(lines).encode("utf-8"))

    def read(self):
        with open(self.im, "rb") as f:
            return f.read().decode("utf-8")

    def test_applied_once_from_the_shipped_file(self):
        shipped = ["# x"] * 880 + self.OLD + ["# end", ""]
        self.write(shipped)
        open(self.im[:-3] + ".pyo", "wb").close()
        self.assertEqual(self.tool.apply_engine_patches(self.tmp), 1)
        text = self.read()
        self.assertIn("get_oversample() if self.images else 1", text)
        self.assertEqual(text.count("get_oversample() if self.images else 1"), 1)
        self.assertFalse(os.path.exists(self.im[:-3] + ".pyo"))
        with open(self.im + ".renpyvita-orig", "rb") as f:
            self.assertEqual(f.read().decode("utf-8"), "\n".join(shipped))
        mtime = os.stat(self.im).st_mtime_ns
        self.tool.apply_engine_patches(self.tmp)
        self.assertEqual(self.read(), text)
        self.assertEqual(os.stat(self.im).st_mtime_ns, mtime)

    def test_crlf_file_and_moved_lines(self):
        self.write(["# x"] * 20 + self.OLD + [""], eol="\r\n")
        self.tool.apply_engine_patches(self.tmp)
        text = self.read()
        self.assertIn("if self.images else 1\r\n", text)
        self.assertNotIn("\n\n", text.replace("\r\n", "#"))

    def test_patch_gone_restores_the_shipped_file(self):
        shipped = ["# x"] * 880 + self.OLD + [""]
        self.write(shipped)
        self.tool.apply_engine_patches(self.tmp)
        self.tool.ENGINE_PATCHES = os.path.join(self.tmp, "no-patches")
        self.tool.apply_engine_patches(self.tmp)
        self.assertEqual(self.read(), "\n".join(shipped))
        self.assertFalse(os.path.exists(self.im + ".renpyvita-orig"))

    def test_file_that_does_not_fit_is_refused(self):
        self.write(["# x"] * 900 + [""])
        with self.assertRaises(self.tool.Problem):
            self.tool.apply_engine_patches(self.tmp)

    def test_same_result_as_renpy7_zip(self):
        build = os.environ.get("RENPY_VITA_BUILD")
        src = Path(build or "/nonexistent") / "r7" / "renpy-src"
        stage = Path(build or "/nonexistent") / "r7" / "renpy7-stage"
        if not (src / "renpy").is_dir() or not (stage / "renpy").is_dir():
            self.skipTest("RENPY_VITA_BUILD has no r7/renpy-src and r7/renpy7-stage")
        for name in sorted(os.listdir(self.tool.ENGINE_PATCHES)):
            if name.endswith(".patch"):
                with open(os.path.join(self.tool.ENGINE_PATCHES, name), encoding="utf-8") as f:
                    for rel in self.tool.parse_patch(f.read()):
                        os.makedirs(os.path.join(self.tmp, os.path.dirname(rel)), exist_ok=True)
                        shutil.copy(src / rel, os.path.join(self.tmp, rel))
                        self.tool.apply_engine_patches(self.tmp)
                        self.assertEqual(Path(self.tmp, rel).read_bytes(), (stage / rel).read_bytes(), rel)


class TestPrepareGamesTool(unittest.TestCase):

    def setUp(self):
        self.tool = load_tool("prepare_games")
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def game(self, name, files=(), dirs=()):
        base = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(base, "game"))
        for d in dirs:
            os.makedirs(os.path.join(base, d), exist_ok=True)
        for rel, data in files:
            path = os.path.join(base, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        return base

    @staticmethod
    def rpa(protocol):
        index = zlib.compress(pickle.dumps({"a.rpyc": [(51, 1, b"")]}, protocol=protocol))
        return b"RPA-3.0 %016x 42424242\n" % 51 + b"x" * 17 + index

    def test_python_major(self):
        major = self.tool.python_major
        self.assertEqual(major(self.game("a", dirs=["lib/py3-windows-x86_64"])), 3)
        self.assertEqual(major(self.game("b", dirs=["lib/py2-linux-x86_64"])), 2)
        self.assertEqual(major(self.game("c", dirs=["lib/windows-i686"])), 2)
        self.assertEqual(major(self.game("d", dirs=["renpy/__pycache__"])), 3)
        self.assertEqual(major(self.game("e", files=[("renpy/__init__.pyc", b"\x03\xf3\r\n")])), 2)
        self.assertEqual(major(self.game("f", files=[("game/archive.rpa", self.rpa(5))])), 3)
        self.assertEqual(major(self.game("g", files=[("game/archive.rpa", self.rpa(2))])), 2)
        self.assertEqual(major(self.game("h", files=[("game/cache/bytecode-27.rpyb", b"")])), 2)
        self.assertEqual(major(self.game("i", files=[("renpy/vc_version.py", b"version = u'8.3.7.25031702'\n")])), 3)
        self.assertEqual(major(self.game("j", files=[("game/script_version.txt", b"(7, 3, 5)")])), 2)
        self.assertIsNone(major(self.game("k")))

    def test_versions_and_engine(self):
        base = self.game("SS", files=[("renpy/__init__.py",
                                       b"if PY2:\n    version_tuple = (7, 5, 3, vc_version)\n"
                                       b"else:\n    version_tuple = (8, 0, 3, vc_version)\n"),
                                      ("game/cache/bytecode-27.rpyb", b"")])
        g = self.tool.Game(base, "SS")
        self.assertEqual((g.py, g.version, g.engine), (2, "7.5.3", "renpy7"))
        old = self.game("Old", files=[("renpy/__init__.py", b'version = "Ren\'Py 6.10.2d"\n'),
                                      ("game/script_version.txt", b"(6, 10, 2)")])
        self.assertEqual(self.tool.Game(old, "Old").engine, "old")

    def test_find_games(self):
        a = self.game("holder/Game A-1.0-pc")
        b = self.game("many/B")
        c = self.game("many/C")
        os.makedirs(os.path.join(self.tmp, "empty"))
        find = self.tool.find_games
        self.assertEqual(find(a), [a])
        self.assertEqual(find(os.path.join(self.tmp, "holder")), [a])
        self.assertEqual(find(os.path.join(self.tmp, "many")), [b, c])
        self.assertEqual(find(os.path.join(self.tmp, "empty")), [])
        self.assertEqual(find(os.path.join(self.tmp, "nowhere")), [])

    def test_split_dropped(self):
        split = self.tool.split_dropped
        spaced = self.game("My Game")
        self.assertEqual(split('"%s"' % spaced), [spaced])
        self.assertEqual(split("'%s'" % spaced), [spaced])
        self.assertEqual(split('"/a b/c" "/d"'), ["/a b/c", "/d"])
        if os.name != "nt":
            self.assertEqual(split(r"/a\ b/c /d"), ["/a b/c", "/d"])

    def test_download_checks_sha256(self):
        src = os.path.join(self.tmp, "tool.zip")
        with open(src, "wb") as f:
            f.write(b"pinned bytes")
        url = Path(src).as_uri()
        dest = os.path.join(self.tmp, "dl")
        with self.assertRaises(self.tool.Problem):
            self.tool.download((url, sha(b"other bytes"), 12), dest, "tool")
        self.assertEqual(os.listdir(dest), [])
        path = self.tool.download((url, sha(b"pinned bytes"), 12), dest, "tool")
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"pinned bytes")

    def test_unpack_keeps_members_inside(self):
        zpath = os.path.join(self.tmp, "a.zip")
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("top/bin/ffmpeg.exe", b"ff")
            z.writestr("top/../../evil.exe", b"no")
            z.writestr("top/doc/readme.txt", b"skip")
        dest = os.path.join(self.tmp, "out")
        keep = lambda n: n.rsplit("/", 1)[-1] if n.endswith(".exe") else None
        self.tool.unpack(zpath, dest, keep)
        self.assertEqual(sorted(os.listdir(dest)), ["ffmpeg.exe"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.exe")))

        tpath = os.path.join(self.tmp, "a.tar.bz2")
        with tarfile.open(tpath, "w:bz2") as t:
            data = b"#!/bin/sh\n"
            info = tarfile.TarInfo("sdk/lib/py2-linux-x86_64/python")
            info.size, info.mode = len(data), 0o755
            t.addfile(info, io.BytesIO(data))
            link = tarfile.TarInfo("sdk/lib/py2-linux-x86_64/link")
            link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
            t.addfile(link)
        dest = os.path.join(self.tmp, "sdk")
        self.tool.unpack(tpath, dest, lambda n: n[4:] if n.startswith("sdk/") else None)
        py = os.path.join(dest, "lib", "py2-linux-x86_64", "python")
        self.assertTrue(os.stat(py).st_mode & stat.S_IXUSR)
        self.assertFalse(os.path.lexists(os.path.join(dest, "lib", "py2-linux-x86_64", "link")))

    def test_movies_converted_earlier_are_reused(self):
        cm = load_tool("convert_movies")
        base = self.game("M", files=[("game/movies/intro.webm", b"webm")])
        calls = []
        cm.probe = lambda ffprobe, path: ({"codec": "vp9", "width": 1920, "height": 1080, "profile": -99,
                                            "pix_fmt": "yuv420p", "interlaced": False, "duration": 1.0,
                                            "audio": 0}, True)

        def convert(ffmpeg, src, dst, w, h):
            calls.append(dst)
            with open(dst, "wb") as f:
                f.write(b"h264")
        cm.convert = convert
        out = os.path.join(self.tmp, "out", "M")
        first = cm.convert_game(os.path.join(base, "game"), out, "ffmpeg", "ffprobe", lambda s: None)
        second = cm.convert_game(os.path.join(base, "game"), out, "ffmpeg", "ffprobe", lambda s: None)
        self.assertEqual((first["conv"], first["reused"], second["conv"], second["reused"]), (1, 0, 1, 1))
        self.assertEqual(len(calls), 1)
        with open(os.path.join(out, "movies.txt"), encoding="utf-8") as f:
            self.assertEqual(sum(1 for l in f if l.startswith("movies/intro.webm\t")), 1)
        os.utime(os.path.join(base, "game", "movies", "intro.webm"), (1, 1))  # changed since
        cm.convert_game(os.path.join(base, "game"), out, "ffmpeg", "ffprobe", lambda s: None)
        self.assertEqual(len(calls), 2)


class TestRenpy7PrepareStage(unittest.TestCase):
    """tools/renpy7_prepare.py's scratch copy (it runs under Python 2.7 in
    use; these helpers are the same in 3)."""

    def test_stage_has_scripts_only_and_is_writable(self):
        ns = {"__name__": "renpy7_prepare_test", "__file__": str(TOOLS / "renpy7_prepare.py")}
        exec(compile((TOOLS / "renpy7_prepare.py").read_text("utf-8"), "renpy7_prepare.py", "exec"), ns)
        tmp = tempfile.mkdtemp()
        try:
            base = os.path.join(tmp, "G")
            for rel in ("game/script.rpy", "game/script.rpyc", "game/a/b.rpym", "game/x_ren.py", "game/bg.png",
                        "game/archive.rpa", "game/cache/bytecode.rpyb", "game/saves/1-1-LT1.save"):
                path = os.path.join(base, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(b"x")
                os.chmod(path, 0o444)
            stage = os.path.join(tmp, "stage", "G")
            ns["make_stage"](base, "game", stage)
            got = sorted(rel for rel, _ in ns["walk_files"](os.path.join(stage, "game")))
            self.assertEqual(got, ["a/b.rpym", "script.rpy", "script.rpyc", "x_ren.py"])
            self.assertTrue(os.access(os.path.join(stage, "game", "script.rpyc"), os.W_OK))
            self.assertEqual(os.path.getmtime(os.path.join(stage, "game", "script.rpy")),
                             os.path.getmtime(os.path.join(base, "game", "script.rpy")))
        finally:
            for dirpath, _, names in os.walk(tmp):
                for n in names:
                    os.chmod(os.path.join(dirpath, n), 0o644)
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
