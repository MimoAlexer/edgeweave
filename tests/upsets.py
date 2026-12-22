"""Directed recovery tests beyond the independent small-ROM oracle."""
from itertools import combinations
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = str(2**64-1)
FIX = "clock tick 1\nconst z 0000\ndff q z tick init 0101\n"


class UpsetTests(unittest.TestCase):
    def command(self, circuit, *args, status=0):
        net = "-" if "\n" in circuit else ROOT / "examples" / circuit
        p = subprocess.run([EXE, "basins", net, *args], text=True, capture_output=True,
                           input=circuit if net == "-" else None, timeout=45)
        self.assertEqual(p.returncode, status, (p.stderr, args))
        if status == 2 or "--quiet" in args:
            self.assertEqual(p.stdout, "")
        return p

    def trial(self, circuit, *args, status=0):
        return self.command(circuit, "--upsets", "initial", *args, status=status)

    def test_work_and_trial_bounds(self):
        # Four storage bits, no gates, one batch, one phase and six pairs.
        args = ("--weight", "2", "--stats", "--quiet")
        p = self.trial(FIX, *args, "--max-work", "10", "--max-trials", "6")
        self.assertIn("work=10", p.stderr)
        self.assertIn("source_cycle=0000 source_period=1 weight=2 trials=6 exact=6 shifted=0", p.stderr)
        self.assertIn("max_recovery=1 total_recovery=6", p.stderr)
        p = self.trial(FIX, *args, "--max-work", "9", status=2)
        self.assertIn("--max-work", p.stderr)
        p = self.trial(FIX, "--weight", "2", "--max-trials", "5", "--details", status=2)
        self.assertIn("--max-trials", p.stderr)

    def test_malformed_or_ambiguous(self):
        for args in [["--weight", "0"], ["--weight", "5"], ["--weight", MAX],
                     ["--details", "--details"], ["--upsets", "0000"], ["--cycles"],
                     ["--orbit", "0011"], ["--states"], ["--max-trials", "0"],
                     ["--recover-within", "0", "--recover-within", "1"],
                     ["--recover-within", "-1"], ["--weight"], ["--weight", "1", "--weight", "2"]]:
            with self.subTest(args=args):
                self.trial(FIX, *args, status=2)
        for args in [["--weight", "1"], ["--max-trials", "2"], ["--details"],
                     ["--recover-within", "0"], ["--upsets", "x101"], ["--upsets", "0"]]:
            self.command(FIX, *args, status=2)
        self.trial(FIX.replace("0101", "xxxx"), status=2)
        self.trial(FIX.replace("z 0000", "z 0x00"), "--details", status=2)

    def test_budget_boundary_and_convergence_independent(self):
        p = self.trial(FIX, "--recover-within", "0", "--converge", "0000", status=1)
        self.assertIn("upset at 0000 on q[3] gives 1000", p.stderr)
        self.assertIn("expected exact recovery within 0", p.stderr)
        self.trial(FIX, "--recover-within", "1", "--converge", "0000")
        p = self.trial(FIX, "--recover-within", MAX, "--converge", "0010", status=1)
        self.assertIn("does not converge", p.stderr)

    def test_all_combinations_are_distinct_and_ordered(self):
        for weight in range(1, 5):
            p = self.trial(FIX, "--weight", str(weight), "--details", "--recover-within", "1")
            rows = list(csv.DictReader(io.StringIO(p.stdout)))
            expected = list(combinations(range(3, -1, -1), weight))
            self.assertEqual(len(rows), len(expected))
            for row, subset in zip(rows, expected):
                self.assertEqual(row["bit" if weight == 1 else "bits"], "+".join(f"q[{s}]" for s in subset))
                self.assertEqual(int(row["flipped"], 2), sum(1 << i for i in subset))
                self.assertEqual((row["outcome"], row["distance"], row["phase_offset"]), ("exact", "1", "0"))

    def test_mixed_edges_and_ram(self):
        # RAM address 0 is overwritten on the rise, then read on the
        # fall. Addresses 1..3 remain unchanged and produce other cycles.
        net = """clock tick 3/2 first 5
const a 00
const data 1
const wr 1
ram r a a data wr tick init 0 1 0 0
dff q r tick init 0 edge falling
"""
        p = self.trial(net, "--details", "--stats", "--recover-within", MAX, status=1)
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        self.assertIn("edges_per_step=2", p.stderr)
        self.assertEqual([r["bit"] for r in rows], ["r@0", "r@1", "r@2", "r@3", "q"])
        self.assertEqual([r["distance"] for r in rows], ["1", "0", "0", "0", "1"])
        self.assertEqual([r["phase_offset"] for r in rows], ["0", "", "", "", "0"])
        self.assertTrue(all(r["source"] == "11001" for r in rows))
        self.assertIn("different after 0 steps", p.stderr)

    def test_common_corrupted_word_different_histories(self):
        net = """clock clk 2
rom next q 001 011 110 000 100 001 111 101
dff q next clk init 010
"""
        p = self.trial(net, "--details", "--stats")
        self.assertIn("trials=9 exact=2 shifted=6 different=1", p.stderr)
        self.assertIn("max_recovery=4 total_recovery=6", p.stderr)
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        self.assertEqual([(r["source"], r["outcome"]) for r in rows if r["flipped"] == "010"],
                         [("000", "exact"), ("011", "shifted")])

    def test_sixteen_phase_counters(self):
        variants = [("phase4.ew", 0, 64, 0), ("ring.ew", 0, 0, 256),
                    ("ring_reset.ew", 16, 240, 0), ("ring_priority.ew", 121, 135, 0),
                    ("phase7.ew", 112, 0, 0)]
        for name, exact, shifted, different in variants:
            p = self.trial(name, "--stats", "--recover-within", "1", status=int(bool(shifted + different)))
            self.assertIn(f"exact={exact} shifted={shifted} different={different} ", p.stderr)
        p = self.trial("phase7.ew", "--stats", "--weight", "2", "--recover-within", MAX, status=1)
        self.assertIn("trials=336 exact=0 shifted=336 different=0", p.stderr)
        self.assertIn("max_recovery=none total_recovery=0", p.stderr)
        p = self.trial("phase7.ew", "--stats", "--image", "mask=" + str(ROOT / "examples/trust.hex"))
        self.assertIn("trials=112 exact=48 shifted=64 different=0", p.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
