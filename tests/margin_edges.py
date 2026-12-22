"""Boundary, integration and whole-command coverage for the capture monitor."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/margins.ew"
MAX = 2**64-1


class Boundaries(unittest.TestCase):
    def audit(self, *args, text=None, path=DEMO, code=0):
        p = subprocess.run([EXE, "margins", path, *args], input=text, capture_output=True,
                           text=True, timeout=20)
        self.assertEqual(p.returncode, code, f"{args} {p.stderr}")
        if code:
            self.assertTrue(p.stderr.strip())
        if code == 2 or "--quiet" in args:
            self.assertEqual(p.stdout, "")
        return list(csv.DictReader(io.StringIO(p.stdout))), p.stderr

    def test_two_phase_example_and_filter(self):
        rows, stats = self.audit("--setup", "3", "--hold", "4", "--stats", code=1)
        self.assertIn("registers=6 pins=6 samples=29 setup_violations=13 hold_violations=11", stats)
        self.assertIn("setup_incomplete=0 hold_incomplete=2", stats)
        self.assertIn("checks=4 failures=0", stats)
        self.assertEqual([r["register"] for r in rows],
                         ["launch", "queued", "direct", "guarded", "early", "flag"])
        self.assertEqual([(r["setup_min_ns"], r["hold_min_ns"]) for r in rows],
                         [("0", "2"), ("0", "2"), ("12", "0"), ("8", "4"), ("2", "10"), ("0", "0")])
        failures, _ = self.audit("--setup", "3", "--hold", "4", "--only-failures",
                                 "--allow-incomplete", code=1)
        self.assertEqual([r["register"] for r in failures], ["launch", "queued", "direct", "early", "flag"])
        rows, _ = self.audit("--setup", "3", "--hold", "4", "--signals", "guarded", "--until", "58")
        self.assertEqual((rows[0]["hold_incomplete"], rows[0]["status"]), ("0", "pass"))
        _, stats = self.audit("--setup", "3", "--hold", "4", "--signals", "direct", "--until", "58",
                              "--delay", "launch=2:6", "--case", "2", "--stats", "--quiet", code=1)
        self.assertIn("failed_pins=0 reported=0 checks=4 failures=2", stats)
        self.assertIn("expected skew=0, got 1", stats)

    def test_aggregating_many_overlapping_periodic_holds(self):
        net = """clock tick 1
input shared 0
dff a shared tick init 0 enable shared reset shared 0
dff b shared tick init 0 edge falling
at 100000 shared 1
until 100000
"""
        rows, _ = self.audit("--hold", str(MAX), "--allow-incomplete", text=net, path="-", code=1)
        self.assertEqual([r["pin"] for r in rows], ["D", "EN", "RESET", "D"])
        self.assertEqual([r["samples"] for r in rows], ["50000"] * 4)
        self.assertEqual([r["hold_violations"] for r in rows], ["50000"]*3 + ["49999"])
        self.assertEqual([r["hold_incomplete"] for r in rows], ["0"]*3 + ["1"])
        self.assertEqual([r["hold_min_ns"] for r in rows], ["1"]*3 + ["2"])

    def test_irregular_clock_overlap(self):
        net = """input tick 0
input d 0
dff q d tick init 0
at 4 tick 1
at 5 tick 0
at 7 tick 1
at 8 tick 0
at 11 tick 1
at 12 tick 0
at 14 tick 1
at 14 d 1
at 15 tick 0
at 17 tick 1
until 19
"""
        rows, _ = self.audit("--setup", "5", "--hold", "10", text=net, path="-", code=1)
        self.assertEqual([(r["setup_violations"], r["hold_violations"], r["setup_incomplete"],
                           r["hold_incomplete"], r["hold_edge_ns"], r["hold_min_ns"]) for r in rows],
                         [("2", "2", "1", "2", "11", "3")])

    def test_maximum_time_and_same_tick_feedback(self):
        net = f"""input a 0
clock c {MAX}
dff launched a c init 0
dff sink launched c init 0
at {MAX} a 1
until {MAX}
"""
        rows, _ = self.audit("--setup", str(MAX), "--hold", str(MAX), text=net, path="-", code=1)
        self.assertEqual(rows[0]["setup_min_ns"], "0")
        self.assertEqual(rows[0]["setup_edge_ns"], str(MAX))
        self.assertEqual(rows[0]["hold_incomplete"], "1")
        self.assertEqual(rows[1]["hold_min_ns"], "0")
        self.assertEqual(rows[1]["hold_violations"], "1")
        self.assertEqual(rows[1]["setup_incomplete"], "0")

    def test_netlist_assertions_are_independent(self):
        net = "input a 0\nclock c 1\ndff q a c init 0\nexpect 1 q 1\nuntil 2\n"
        rows, info = self.audit("--stats", text=net, path="-", code=1)
        self.assertEqual(rows[0]["status"], "pass")
        self.assertIn("checks=1 failures=1", info)
        self.assertIn("expected q=1, got 0", info)
        self.audit("--only-failures", "--quiet", text=net, path="-", code=1)

    def test_vectors_and_images(self):
        rows, info = self.audit("--vectors", "-", "--image", f"instruction={ROOT / 'examples/skip.hex'}",
                                "--signals", "pc[2:1]", "--stats", path=ROOT / "examples/cpu.ew",
                                text=(ROOT / "examples/skip.csv").read_text())
        self.assertEqual([r["register"] for r in rows if r["pin"] == "D"], ["pc[2]", "pc[1]"])
        self.assertIn("failures=0", info)

    def test_invalid_arguments(self):
        for args in (("--signals", "missing"), ("--signals", "skew"), ("--signals", "d,launch"),
                     ("--signals", "direct,direct"), ("--setup", "-1"), ("--hold", str(MAX+1)),
                     ("--hold", "0", "--hold", "1"), ("--setup", "1", "--setup", "0"),
                     ("--allow-incomplete", "--allow-incomplete"), ("--stats", "--stats"),
                     ("--unknown", "a"), ("--until", "1"), ("--max-slots", "1"),
                     ("--max-slots", "0"), ("--vectors", "not-present.csv"), ("--case", "0")):
            with self.subTest(args=args):
                self.audit(*args, code=2)
        self.audit("--vectors", "-", text=DEMO.read_text(), path="-", code=2)
        self.audit(text="input a 0\ngate b NOT a\n", path="-", code=2)
        self.audit(text="clock c 1\ninput a 0\nram m a a a a c init 0 1\nuntil 5\n", path="-", code=2)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
