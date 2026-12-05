"""Host tests for app/deep_prep.c: game files nested deeper than the Vita
opens are copied into the cache by briefly moving their folder somewhere
shallow inside the game's own folder (D-061, TEST_REPORT 7cc).

The C decides by path components only, so the PC can play the Vita's limit
with a small one: limit = depth of game/ + 3.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "app/deep_prep.h"
int main(int argc, char **argv) {
    DeepScan s;
    char err[200] = "";
    if (argc < 3) return 2;
    if (strcmp(argv[1], "depth") == 0) { printf("%d\n", deep_path_depth(argv[2])); return 0; }
    if (strcmp(argv[1], "recover") == 0) { printf("recovered %d\n", deep_recover(argv[2])); return 0; }
    /* scan|build|valid <base> <cache> <limit> */
    char game[1024]; snprintf(game, sizeof(game), "%s/game", argv[2]);
    int limit = atoi(argv[4]);
    deep_scan(game, limit, &s);
    printf("files %d signature %016llx sample %s\n", s.files, (unsigned long long)s.signature, s.sample);
    if (strcmp(argv[1], "valid") == 0) printf("valid %d\n", deep_store_valid(argv[3], &s));
    if (strcmp(argv[1], "build") == 0) { int r = deep_build(argv[2], argv[3], limit, &s, err, sizeof(err)); printf("built %d err '%s'\n", r, err); }
    return 0;
}
"""


def fnv(text):
    h = 14695981039346656037
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h


def snapshot(base):
    out = {}
    for root, dirs, files in os.walk(base):
        for d in dirs:
            out[os.path.relpath(os.path.join(root, d), base) + "/"] = None
        for f in files:
            p = os.path.join(root, f)
            out[os.path.relpath(p, base)] = Path(p).read_bytes()
    return out


@unittest.skipUnless(shutil.which("cc"), "no host C compiler")
class TestDeepPrep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        src = os.path.join(cls.tmp, "h.c")
        cls.exe = os.path.join(cls.tmp, "h")
        with open(src, "w") as f:
            f.write(HARNESS)
        build = subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                                "-I", str(ROOT), src, str(ROOT / "app" / "deep_prep.c"), "-o", cls.exe],
                               capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError(build.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_h(self, *args):
        r = subprocess.run([self.exe] + [str(a) for a in args], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def make_game(self):
        work = tempfile.mkdtemp(dir=self.tmp)
        base = os.path.join(work, "games", "Game")
        files = {
            "script.rpyc": b"top",
            "a/b/readable.rpy": b"at the limit's level",
            "a/b/c/x.rpy": b"x" * 70000,                 # a/b/c is `limit` deep: lifted
            "a/b/c/d/top.txt": b"top text",
            "a/b/c/d/e/deep.rpy": b"deep",
            "a/b/c/d/e/f/g/deeper.rpy": "plus profond é".encode("utf-8"),  # f: lifted again inside the lift
            "a/b/c/.hidden": b"skipped like Ren'Py",
            "a/b/empty/": None,                          # `limit` deep but empty: left alone
        }
        for rel, data in files.items():
            p = os.path.join(base, "game", *rel.rstrip("/").split("/"))
            if data is None:
                os.makedirs(p)
            else:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                Path(p).write_bytes(data)
        cache = os.path.join(work, "cache", "Game")
        os.makedirs(cache)
        limit = int(self.run_h("depth", os.path.join(base, "game")).strip()) + 3
        return base, cache, limit, files

    def test_build_copies_deep_files_and_restores_the_game(self):
        base, cache, limit, files = self.make_game()
        before = snapshot(base)
        out = self.run_h("build", base, cache, limit)
        self.assertIn("built 4 err ''", out)
        self.assertEqual(snapshot(base), before)  # same names and bytes, no .rvlift left
        self.assertFalse(os.path.exists(os.path.join(cache, "deep-journal.txt")))
        index = [l.split("\t") for l in Path(cache, "deep.txt").read_text("utf-8").splitlines()
                 if not l.startswith("#")]
        deep = {"a/b/c/x.rpy", "a/b/c/d/top.txt", "a/b/c/d/e/deep.rpy", "a/b/c/d/e/f/g/deeper.rpy"}
        self.assertEqual({r[0] for r in index}, deep)
        for rel, size, name in index:
            self.assertEqual(name, "%016x.dat" % fnv(rel))
            data = Path(cache, "deep", name).read_bytes()
            self.assertEqual(data, files[rel])
            self.assertEqual(int(size), len(data))
        self.assertIn("valid 1", self.run_h("valid", base, cache, limit))
        # A change in the deep region (as the listing shows it) invalidates the copies.
        with open(os.path.join(base, "game", "a", "b", "c", "x.rpy"), "ab") as f:
            f.write(b"more")
        self.assertIn("valid 0", self.run_h("valid", base, cache, limit))

    def test_nothing_deep(self):
        base, cache, limit, _ = self.make_game()
        out = self.run_h("scan", base, cache, limit + 10)
        self.assertIn("files 0 ", out)

    def test_recover_after_an_interruption(self):
        base, cache, limit, _ = self.make_game()
        before = snapshot(base)
        orig = os.path.join(base, "game", "a", "b", "c")
        tmp = os.path.join(base, ".rvlift-0")
        os.rename(orig, tmp)  # as if the console died while it was lifted
        with open(os.path.join(cache, "deep-journal.txt"), "w") as f:
            f.write("%s\t%s\n" % (tmp, orig))
        self.assertIn("recovered 1", self.run_h("recover", cache))
        self.assertEqual(snapshot(base), before)
        self.assertFalse(os.path.exists(os.path.join(cache, "deep-journal.txt")))
        self.assertIn("recovered 0", self.run_h("recover", cache))


if __name__ == "__main__":
    unittest.main()
