"""Acceptance checks for the exact examples shipped in the source release."""

import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release import read_vcd


class Demos(unittest.TestCase):
    def demo(self, name, end):
        path = Path(__file__).resolve().parents[1] / "examples" / (name + ".ew")
        with tempfile.TemporaryDirectory() as temp:
            trace = Path(temp) / "signals.vcd"
            subprocess.run([EXE, "check", path], cwd=temp, check=True, timeout=10,
                           stdout=subprocess.PIPE)
            result = subprocess.run([EXE, "run", path, "--vcd", trace, "--stats"], cwd=temp,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = list(csv.reader(io.StringIO(result.stdout)))
            self.assertEqual(read_vcd(trace.read_text(), end), rows)
            self.assertIn("failures=0", result.stderr)
            return [(int(t), "".join(bits)) for t, *bits in rows[1:]]

    def test_adder(self):
        expected = [(n, f"{n:03b}{bin(n).count('1'):02b}") for n in range(8)]
        self.assertEqual(self.demo("adder", 7), expected)

    def test_counter(self):
        count, expected = 0, []
        for t in range(0, 181, 5):
            clk, enabled = (t // 5) % 2, int(not (25 <= t < 45))
            count = (count + clk * enabled) % 16
            expected.append((t, f"{clk}{enabled}{count:04b}"))
        self.assertEqual(self.demo("counter", 180), expected)

    def test_crossing(self):
        src = tap = synced = 0
        expected = []
        for t in range(51):
            if t % 10 == 5:
                tap, synced = src, tap
            if t % 6 == 3:
                src ^= 1
            if t % 3 == 0 or t % 5 == 0:
                expected.append((t, f"{(t // 3) % 2}{(t // 5) % 2}{src}{tap}{synced}"))
        self.assertEqual(self.demo("crossing", 50), expected)

    def test_pulse(self):
        expected = [(0, "0x0"), (3, "000"), (5, "100"), (7, "000"), (10, "100"),
                    (12, "101"), (13, "011"), (16, "001"), (20, "100"), (23, "110"),
                    (25, "010"), (28, "001"), (32, "000")]
        self.assertEqual(self.demo("pulse", 34), expected)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
