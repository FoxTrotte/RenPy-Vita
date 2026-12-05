"""Host tests for platform/vita/rwops_file.c, the block-cached reader behind
SDL_RWFromFile on the Vita (D-053, TEST_REPORT 7bs).

The portable core is compiled with RVF_HOST_TEST and a C harness that reads
from an in-memory "file" through a counting pread. Every byte returned is
compared with the source, so a cache bookkeeping error shows up as data
corruption, not just as a statistic.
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
#include "platform/vita/rwops_file.h"

static int failures;
#define CHECK(c) do { if (!(c)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)

static unsigned char *g_data;
static int64_t g_size;
static unsigned long g_preads;
static int g_fail_reads;

static long mem_pread(void *ctx, void *dst, size_t len, int64_t off)
{
    (void)ctx;
    g_preads++;
    if (g_fail_reads) return -1;
    if (off >= g_size) return 0;
    if ((int64_t)len > g_size - off) len = (size_t)(g_size - off);
    memcpy(dst, g_data + off, len);
    return (long)len;
}

static unsigned rnd_state = 12345;
static unsigned rnd(void) { rnd_state = rnd_state * 1103515245u + 12345u; return rnd_state >> 8; }

static void make_data(int64_t size)
{
    free(g_data);
    g_size = size;
    g_data = malloc((size_t)size + 1);
    for (int64_t i = 0; i < size; i++) g_data[i] = (unsigned char)(i * 7 + (i >> 9));
}

/* Random seeks and reads of every size class, every byte checked. */
static void fuzz(void)
{
    static RvfFile f;
    unsigned char *buf = malloc(200000);
    make_data(300 * 1024 + 123);
    rvf_init(&f, mem_pread, NULL, g_size);
    int64_t pos = 0;
    for (int i = 0; i < 20000; i++) {
        unsigned op = rnd() % 10;
        if (op < 3) {
            int64_t target = (int64_t)(rnd() % (unsigned)(g_size + 100));
            CHECK(rvf_seek(&f, target, 0) == target);
            pos = target;
        } else if (op == 3) {
            int64_t delta = (int64_t)(rnd() % 40000) - 20000;
            if (pos + delta >= 0) { CHECK(rvf_seek(&f, delta, 1) == pos + delta); pos += delta; }
            else CHECK(rvf_seek(&f, delta, 1) == -1);
        } else {
            size_t len = (op < 8) ? (rnd() % 9000) + 1 : (rnd() % 150000) + 1;
            long got = rvf_read(&f, buf, len);
            int64_t expect = pos >= g_size ? 0 : ((int64_t)len < g_size - pos ? (int64_t)len : g_size - pos);
            CHECK(got == expect);
            if (got > 0) CHECK(memcmp(buf, g_data + pos, (size_t)got) == 0);
            if (got > 0) pos += got;
        }
    }
    CHECK(f.hits > 0 && f.misses > 0 && f.direct > 0);
    free(buf);
    printf("PASS fuzz (hits %lu misses %lu direct %lu)\n", f.hits, f.misses, f.direct);
}

/* FreeType-like access: small reads at scattered offsets inside a 280 KB
 * font cost one block read per distinct block at most (no re-read per seek,
 * the 19b regression). */
static void small_scattered_reads_hit_the_cache(void)
{
    static RvfFile f;
    unsigned char buf[64];
    make_data(280 * 1024);
    rvf_init(&f, mem_pread, NULL, g_size);
    g_preads = 0;
    for (int i = 0; i < 400; i++) {
        int64_t off = 3 * RVF_BLOCK + (int64_t)(rnd() % (unsigned)RVF_BLOCK) - 40; /* within two blocks */
        rvf_seek(&f, off, 0);
        CHECK(rvf_read(&f, buf, 32) == 32);
        CHECK(memcmp(buf, g_data + off, 32) == 0);
    }
    CHECK(g_preads <= 2);
    printf("PASS small_scattered_reads_hit_the_cache (%lu preads)\n", g_preads);
}

/* Sequential small reads: one pread per block. Large reads: one pread. */
static void sequential_and_large_reads(void)
{
    static RvfFile f;
    unsigned char *buf = malloc(400000);
    make_data(200 * 1024);
    rvf_init(&f, mem_pread, NULL, g_size);
    g_preads = 0;
    for (int64_t off = 0; off < g_size; off += 1000) {
        long got = rvf_read(&f, buf, 1000);
        CHECK(got > 0 && memcmp(buf, g_data + off, (size_t)got) == 0);
    }
    CHECK(g_preads == (unsigned long)((g_size + RVF_BLOCK - 1) / RVF_BLOCK));
    rvf_seek(&f, 0, 0);
    g_preads = 0;
    CHECK(rvf_read(&f, buf, 400000) == g_size);
    CHECK(memcmp(buf, g_data, (size_t)g_size) == 0);
    CHECK(g_preads <= 2);
    free(buf);
    printf("PASS sequential_and_large_reads\n");
}

/* End of file, empty files, SEEK_END, negative seeks, read errors. */
static void edges(void)
{
    static RvfFile f;
    unsigned char buf[100];
    make_data(10);
    rvf_init(&f, mem_pread, NULL, g_size);
    CHECK(rvf_seek(&f, -3, 2) == 7);
    CHECK(rvf_read(&f, buf, 100) == 3 && memcmp(buf, g_data + 7, 3) == 0);
    CHECK(rvf_read(&f, buf, 100) == 0);
    CHECK(rvf_seek(&f, -1, 0) == -1);
    CHECK(rvf_seek(&f, 0, 1) == 10);
    CHECK(rvf_seek(&f, 50, 0) == 50 && rvf_read(&f, buf, 5) == 0);
    make_data(0);
    rvf_init(&f, mem_pread, NULL, 0);
    CHECK(rvf_read(&f, buf, 5) == 0);
    make_data(5000);
    rvf_init(&f, mem_pread, NULL, g_size);
    g_fail_reads = 1;
    CHECK(rvf_read(&f, buf, 10) == -1);
    g_fail_reads = 0;
    CHECK(rvf_read(&f, buf, 10) == 10 && memcmp(buf, g_data, 10) == 0);
    printf("PASS edges\n");
}

int main(void)
{
    fuzz();
    small_scattered_reads_hit_the_cache();
    sequential_and_large_reads();
    edges();
    printf(failures ? "FAILURES %d\n" : "ALL OK\n", failures);
    return failures != 0;
}
"""


@unittest.skipUnless(shutil.which("cc"), "no host C compiler")
class TestRwopsFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        src = os.path.join(cls.tmp, "harness.c")
        with open(src, "w") as f:
            f.write(HARNESS)
        cls.exe = os.path.join(cls.tmp, "harness")
        build = subprocess.run(
            ["cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror", "-DRVF_HOST_TEST", "-I", str(ROOT),
             src, str(ROOT / "platform" / "vita" / "rwops_file.c"), "-o", cls.exe],
            capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError("harness build failed:\n" + build.stderr)
        cls.run_result = subprocess.run([cls.exe], capture_output=True, text=True, timeout=60)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_cases_pass(self):
        out = self.run_result.stdout
        self.assertEqual(self.run_result.returncode, 0, out)
        for case in ("fuzz", "small_scattered_reads_hit_the_cache", "sequential_and_large_reads", "edges"):
            self.assertIn("PASS " + case, out)
        self.assertIn("ALL OK", out)


if __name__ == "__main__":
    unittest.main()
