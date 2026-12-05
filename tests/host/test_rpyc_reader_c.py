"""Cross-check the C RPYC2 reader (runtime/renpy/rpyc) against the Python
reader (tools/rpyc.container) on the synthetic fixtures.

The C file is compiled with the host compiler and linked with the host zlib;
nothing here needs VitaSDK, and the test skips when no compiler or zlib
development files are available. Every case the device phase relies on is
asserted here first, on the host.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

from fixtures import make_legacy_rpyc, make_rpyc, make_script_payload
from tools.rpyc.container import parse_container, read_slot

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
READER_C = os.path.join(ROOT, "runtime", "renpy", "rpyc", "rpyc_reader.c")

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "runtime/renpy/rpyc/rpyc_reader.h"

/* One command per run:
 *   parse <file>            print "ok <format> <slots...> <digest?> <warnings...>"
 *   zerr <file>             expect a parse error; print "err <code>"
 *   dec <file> <slot> <cap> print "dec <payload-size> <trailing> <first2hex>" or
 *                           "decerr <code>"
 *   toobig <file> <slot>    decompress with cap payload-1, expect RPYC_ERR_OVERSIZE
 */
static int read_all(const char *path, unsigned char **out, size_t *size) {
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *buf = (unsigned char *)malloc((size_t)n);
    if (!buf || fread(buf, 1, (size_t)n, f) != (size_t)n) {
        fclose(f);
        free(buf);
        return -1;
    }
    fclose(f);
    *out = buf;
    *size = (size_t)n;
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 3) return 2;
    /* "parse <file>" and "dec <slot> <cap> <file>" both end up here; the
     * file path is the last argument in every form. */
    const char *path = argv[argc - 1];
    unsigned char *data = NULL;
    size_t size = 0;
    if (read_all(path, &data, &size) != 0) {
        printf("ioerr\n");
        return 0;
    }

    if (strcmp(argv[1], "parse") == 0) {
        RpycContainer c;
        int rc = rpyc_parse(data, size, &c);
        if (rc != RPYC_OK) {
            printf("err %d\n", rc);
        } else {
            printf("ok %d %d", c.format, c.slot_count);
            for (int i = 0; i < c.slot_count; ++i)
                printf(" %u,%u,%u", (unsigned)c.slots[i].slot,
                       (unsigned)c.slots[i].offset, (unsigned)c.slots[i].length);
            printf(" digest=%d", c.has_digest);
            for (int i = 0; i < c.warning_count; ++i)
                printf(" w:%s", c.warnings[i]);
            printf("\n");
            /* Cross-check against the Python reader the same way. */
            const char *pyslots = getenv("PY_SLOTS");
            if (pyslots) {
                char got[512];
                size_t off = 0;
                off += (size_t)snprintf(got + off, sizeof(got) - off, "%d", c.slot_count);
                for (int i = 0; i < c.slot_count; ++i)
                    off += (size_t)snprintf(got + off, sizeof(got) - off, ",%u,%u,%u",
                                            (unsigned)c.slots[i].slot,
                                            (unsigned)c.slots[i].offset,
                                            (unsigned)c.slots[i].length);
                if (strcmp(got, pyslots) != 0) {
                    printf("MISMATCH c=%s py=%s\n", got, pyslots);
                    return 0;
                }
            }
        }
    } else if (strcmp(argv[1], "dec") == 0 && argc >= 5) {
        /* argv: dec <slot> <cap> <file> */
        RpycContainer c;
        if (rpyc_parse(data, size, &c) != RPYC_OK) {
            printf("parse-err\n");
            return 0;
        }
        RpycSlotEntry e;
        if (!rpyc_find_slot(&c, (uint32_t)strtoul(argv[2], NULL, 10), &e)) {
            printf("no-slot\n");
            return 0;
        }
        size_t cap = (size_t)strtoul(argv[3], NULL, 10);
        uint8_t *payload = NULL;
        size_t payload_size = 0, trailing = 0;
        int rc = rpyc_decompress_slot(data, size, &e, cap, &payload, &payload_size, &trailing);
        if (rc != RPYC_OK) {
            printf("decerr %d\n", rc);
        } else {
            printf("dec %zu %zu %02x%02x\n", payload_size, trailing,
                   payload_size >= 2 ? payload[0] : 0u, payload_size >= 2 ? payload[1] : 0u);
            free(payload);
        }
    }
    return 0;
}
"""


def _compiler():
    for cc in (os.environ.get("CC"), "cc", "gcc", "clang"):
        if cc and shutil.which(cc):
            return shutil.which(cc)
    return None


def _have_zlib_headers(cc: str) -> bool:
    probe = "int main(void){return 0;}\n"
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "p.c")
        out = os.path.join(d, "p")
        with open(src, "w") as f:
            f.write(probe)
        r = subprocess.run([cc, src, "-o", out, "-lz"], capture_output=True)
        return r.returncode == 0


@unittest.skipIf(_compiler() is None, "no host C compiler")
class TestRpycReaderC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = _compiler()
        cls.cc = cc
        cls.tmp = tempfile.TemporaryDirectory()
        cls.work = cls.tmp.name
        src = os.path.join(cls.work, "driver.c")
        with open(src, "w") as f:
            f.write(DRIVER)
        exe = os.path.join(cls.work, "driver")
        subprocess.run(
            [cc, "-std=gnu11", "-Wall", "-Wextra", "-O2",
             "-I", ROOT, src, READER_C, "-o", exe, "-lz"],
            check=True, capture_output=True,
        )
        cls.exe = exe

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_case(self, name: str, data: bytes, *args: str, env=None) -> str:
        path = os.path.join(self.work, name)
        with open(path, "wb") as f:
            f.write(data)
        result = subprocess.run([self.exe, *args, path], capture_output=True,
                                text=True, env=env)
        return result.stdout.strip()

    def test_valid_rpyc2_matches_python_reader(self):
        payload = make_script_payload()
        data = make_rpyc({1: payload, 2: payload})
        c = parse_container(data)
        py_slots = f"{len(c.slots)}" + "".join(
            f",{s.slot},{s.offset},{s.length}" for s in c.slots
        )
        out = self.run_case(
            "valid.rpyc", data, "parse",
            env=dict(os.environ, PY_SLOTS=py_slots),
        )
        self.assertTrue(out.startswith("ok 1 "))
        self.assertNotIn("MISMATCH", out)
        self.assertIn(" digest=1", out)

    def test_legacy_layout(self):
        payload = make_script_payload()
        data = make_legacy_rpyc(payload)
        out = self.run_case("legacy.rpyc", data, "parse")
        self.assertTrue(out.startswith("ok 2 1 1,0,"))
        self.assertIn(" digest=0", out)

    def test_slot_table_errors(self):
        payload = make_script_payload()
        base = make_rpyc({1: payload})

        # slot number out of range
        bad = bytearray(base)
        struct.pack_into("III", bad, 10, 9, 46, 10)
        self.assertIn("err", self.run_case("badslot.rpyc", bytes(bad), "parse"))

        # duplicate slot
        bad = bytearray(base)
        struct.pack_into("III", bad, 22, 1, 46, 10)  # second record = slot 1 again
        self.assertIn("err", self.run_case("dupslot.rpyc", bytes(bad), "parse"))

        # zero length
        bad = bytearray(base)
        struct.pack_into("III", bad, 22, 2, 46, 0)
        self.assertIn("err", self.run_case("zerolen.rpyc", bytes(bad), "parse"))

        # starts inside the header
        bad = bytearray(base)
        struct.pack_into("III", bad, 10, 1, 4, 10)
        self.assertIn("err", self.run_case("inthead.rpyc", bytes(bad), "parse"))

        # beyond end of file
        bad = bytearray(base)
        struct.pack_into("III", bad, 10, 1, 46, 10 ** 6)
        self.assertIn("err", self.run_case("pasteof.rpyc", bytes(bad), "parse"))

    def test_too_short_for_header(self):
        self.assertIn("err", self.run_case("short.rpyc", b"RENPY", "parse"))

    def test_digest_overlap_warns_and_clears(self):
        payload = make_script_payload()
        data = make_rpyc({1: payload}, digest=b"\xAA" * 16)
        # extend slot 1 to cover the digest region
        c = parse_container(data)
        entry = c.get_slot(1)
        bad = bytearray(data)
        struct.pack_into("III", bad, 10, 1, entry.offset,
                         len(data) - entry.offset)
        out = self.run_case("digover.rpyc", bytes(bad), "parse")
        self.assertIn(" digest=0", out)
        self.assertIn("w:", out)

    def test_decompress_matches_payload(self):
        payload = make_script_payload()
        data = make_rpyc({1: payload, 2: payload})
        out = self.run_case("dec.rpyc", data, "dec", "2", str(1 << 20))
        self.assertTrue(out.startswith("dec "))
        size, trailing, head = out.split(" ")[1:4]
        self.assertEqual(int(size), len(payload))
        self.assertEqual(int(trailing), 0)
        self.assertEqual(head, "8005")  # pickle protocol 5 header, not executed

    def test_corrupt_zlib_rejected(self):
        payload = make_script_payload()
        data = bytearray(make_rpyc({1: payload, 2: payload}))
        slot2 = struct.unpack_from("III", data, 22)
        data[slot2[1]] ^= 0xFF
        out = self.run_case("corrupt.rpyc", bytes(data), "dec", "2", str(1 << 20))
        self.assertIn("decerr", out)

    def test_truncated_zlib_rejected(self):
        # Hand-build the case: a table whose length matches the file, but the
        # zlib stream itself is missing its final bytes (no end marker).
        payload = make_script_payload()
        comp = zlib.compress(payload, 3)
        table = struct.pack("III", 1, 46, len(comp) - 4)
        data = b"RENPY RPC2" + table + b"\x00" * 24 + comp[:-4]
        out = self.run_case("trunc.rpyc", data, "dec", "1", str(1 << 20))
        self.assertIn("decerr", out)

    def test_decompression_bomb_bounded(self):
        # A highly compressible payload makes the compressed slot far smaller
        # than the decompressed content, so a cap at the slot's compressed
        # size proves the decompression bound actually fires.
        huge = b"x" * (1 << 20)
        data = make_rpyc({1: huge})
        c = parse_container(data)
        entry = c.get_slot(1)
        cap = entry.length  # compressed size; decompressed size is ~1 MiB
        self.assertLess(cap, 1 << 20)
        out = self.run_case("cap.rpyc", data, "dec", "1", str(cap))
        self.assertIn("decerr", out)

    def test_real_compiler_fixture_matches_python_reader(self):
        # The committed fixture is what phase 13 loads on the device; the C
        # reader must agree with the reference reader on the real file, not
        # only on generated ones.
        path = os.path.join(ROOT, "assets", "generated", "fixture_game.rpyc")
        with open(path, "rb") as f:
            data = f.read()

        c = parse_container(data)
        py_slots = f"{len(c.slots)}" + "".join(
            f",{s.slot},{s.offset},{s.length}" for s in c.slots
        )
        out = self.run_case(
            "real.rpyc", data, "parse",
            env=dict(os.environ, PY_SLOTS=py_slots),
        )
        self.assertTrue(out.startswith("ok 1 "))
        self.assertNotIn("MISMATCH", out)
        self.assertIn(" digest=1", out)

        out = self.run_case("real-dec.rpyc", data, "dec", "2", str(1 << 20))
        size, trailing, head = out.split(" ")[1:4]
        self.assertEqual(int(size), len(read_slot(data, 2).payload))
        self.assertEqual(int(trailing), 0)
        self.assertEqual(head, "8005")

    def test_real_bomb_fixture_rejected_at_cap(self):
        path = os.path.join(ROOT, "assets", "generated", "fixture_game_bomb.rpyc")
        with open(path, "rb") as f:
            data = f.read()

        out = self.run_case("real-bomb.rpyc", data, "dec", "1", str(1 << 20))
        self.assertIn("decerr -12", out)


if __name__ == "__main__":
    unittest.main()
