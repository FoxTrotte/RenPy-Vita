"""fast_round (runtime/python/vita_launcher.py, FAST ROUND, TEST_REPORT 7db):
Ren'Py 7's round is python-future's newround, Python 3's round through
decimal.Decimal. fast_round must give Python 3's round for every float and
integer without ndigits, and hand everything else to newround.

    PYTHONPATH=. python3 -m unittest tests.host.test_fast_round
"""

import math
import random
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "runtime" / "python" / "vita_launcher.py"


def load_fast_round():
    ns = {"__name__": "vita_launcher_round_test"}
    exec(compile(LAUNCHER.read_text("utf-8"), str(LAUNCHER), "exec"), ns)
    fr = ns["fast_round"]
    calls = []

    def newround(number, ndigits=None):
        calls.append((number, ndigits))
        return round(number, ndigits) if ndigits is not None else round(number)

    fr.newround = newround
    return fr, calls


class TestFastRound(unittest.TestCase):

    def setUp(self):
        self.fr, self.calls = load_fast_round()

    def check(self, x):
        got = self.fr(x)
        self.assertEqual(got, round(x), x)
        self.assertIs(type(got), int, x)

    def test_halves_go_to_even(self):
        for k in range(-50, 51):
            self.check(k + 0.5)
            self.check(k - 0.5)
            self.check(float(k))
        self.assertEqual(self.fr(2.5), 2)
        self.assertEqual(self.fr(3.5), 4)
        self.assertEqual(self.fr(-2.5), -2)
        self.assertEqual(self.fr(-0.5), 0)
        self.assertEqual(self.fr(0.49999999999999994), 0)  # the double just below 0.5

    def test_neighbours_of_halves_and_random_doubles(self):
        rnd = random.Random(7)
        for _ in range(20000):
            x = rnd.uniform(-5000, 5000) * rnd.choice((1, 0.001, 1000))
            self.check(x)
            h = math.floor(x) + 0.5
            self.check(h)
            self.check(math.nextafter(h, math.inf))
            self.check(math.nextafter(h, -math.inf))
        for _ in range(5000):  # any double below 2**52, by bits
            x = struct.unpack("<d", struct.pack("<Q", rnd.getrandbits(64)))[0]
            if math.isfinite(x) and abs(x) < 2.0 ** 52:
                self.check(x)
        for x in (2.0 ** 52 - 0.5, -(2.0 ** 52 - 0.5), 2.0 ** 51 + 0.5, -0.0, 5e-324):
            self.check(x)
        self.assertEqual(self.calls, [])
        for x in (2.0 ** 52, 2.0 ** 60, -1e300):  # newround's (it raises at 29 digits)
            self.check(x)
        self.assertEqual(len(self.calls), 3)

    def test_integers_and_bools(self):
        for x in (0, 7, -7, 2 ** 52 - 1, True, False):
            self.assertEqual(self.fr(x), round(x))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.fr(10 ** 30), 10 ** 30)
        self.assertEqual(self.calls, [(10 ** 30, None)])

    def test_everything_else_goes_to_newround(self):
        from decimal import Decimal
        self.assertEqual(self.fr(2.675, 2), round(2.675, 2))
        self.assertEqual(self.fr(Decimal("2.5")), 2)
        with self.assertRaises((ValueError, OverflowError)):
            self.fr(float("nan"))
        with self.assertRaises(OverflowError):
            self.fr(float("inf"))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual([type(c[0]).__name__ for c in self.calls], ["float", "Decimal", "float", "float"])


if __name__ == "__main__":
    unittest.main()
