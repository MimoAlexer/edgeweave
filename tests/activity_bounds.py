"""Exact counts at the uint64 time limit and pulse-check integration."""

import csv
from pathlib import Path
import subprocess
import sys
import unittest

MAX = 2**64 - 1
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class ActivityBounds(unittest.TestCase):
    def analyze(self, text, *args, status=0):
        result = subprocess.run([EXE, "activity", "-", *args], text=True, input=text,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        return list(csv.DictReader(result.stdout.splitlines())), result.stderr

    def test_full_domain(self):
        text = f"time_ns,q,p\n0,0,x\n8,1,x\n{MAX},0,x\n"
        rows, _ = self.analyze(text)
        self.assertEqual(rows[0]["low_samples"], "9")
        self.assertEqual(rows[0]["high_samples"], str(MAX - 8))
        self.assertEqual(rows[0]["shortest_high_ns"], str(MAX - 8))
        self.assertEqual(rows[1]["x_samples"], str(2**64))
        rows, _ = self.analyze("time_ns,constant\n0,1\n", "--until", str(MAX))
        self.assertEqual(rows[0]["high_samples"], str(2**64))

    def test_single_last_point(self):
        text = f"time_ns,a\n0,x\n{MAX},0\n"
        rows, _ = self.analyze(text, "--from", str(MAX), "--reject-x")
        self.assertEqual(rows[0]["low_samples"], "1")
        self.assertEqual(rows[0]["x_samples"], "0")
        self.assertEqual(rows[0]["changes"], "0")

    def test_bad_requests(self):
        for flags in [("--min-pulse", "0"), ("--min-pulse", "-1"), ("--min-pulse",),
                      ("--min-pulse", "2", "--min-pulse", "3"), ("--signals", "absent"),
                      ("--reject-x", "--reject-x"), ("--from", "1")]:
            with self.subTest(flags=flags):
                self.analyze("time_ns,q\n0,1\n", *flags, status=2)
        self.analyze("time_ns,q\n0,1\n0,0\n", status=2)

    def test_hazard_and_settling(self):
        result = subprocess.run([EXE, "run", EXAMPLES / "hazard.ew"],
                                text=True, capture_output=True, check=True, timeout=10)
        rows, errors = self.analyze(result.stdout, "--signals", "y,stable", "--until", "20",
                                    "--min-pulse", "4", "--reject-x", "--stats", status=1)
        self.assertIn("y: 3 ns low pulse at 5 ns, minimum 4 ns", errors)
        self.assertIn("stable: unknown level at 0 ns", errors)
        self.assertIn("unknown_signals=1 short_pulses=1 violations=2", errors)
        self.assertEqual(rows[0]["shortest_low_ns"], "3")
        self.assertEqual(rows[0]["high_samples"], "18")
        self.assertEqual(rows[1]["x_samples"], "4")
        self.assertEqual(rows[1]["high_samples"], "17")
        self.analyze(result.stdout, "--from", "4", "--min-pulse", "3", "--reject-x")

    def test_bounded_diagnostics(self):
        trace = "time_ns,q\n" + "".join(f"{t},{t % 2}\n" for t in range(32))
        rows, errors = self.analyze(trace, "--min-pulse", "2", status=1)
        self.assertEqual(rows[0]["short_pulses"], "30")
        self.assertEqual(errors.count("pulse at"), 20)
        self.assertIn("30 violations", errors)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
