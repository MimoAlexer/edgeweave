"""Directed tests for bus crossings and the two-way handshake."""

import csv
from pathlib import Path
import subprocess
import sys
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

BUS = """input clk 00
input data 000
dff tx data clk[1] init 000
gate combined ADD tx data
dff rx combined clk[0] init 000
dff rx2 rx clk[0] init 000
"""


class CrossingEdges(unittest.TestCase):
    def crossings(self, net, *args, code=0):
        r = subprocess.run([EXE, "crossings", "-", *args], input=net, text=True,
                           capture_output=True, timeout=10)
        self.assertEqual(r.returncode, code, r.stderr)
        if code:
            self.assertTrue(r.stderr)
        return list(csv.DictReader(r.stdout.splitlines())), r.stderr

    def test_packed_carries(self):
        rows, err = self.crossings(BUS, "--from", "clk[1]", "--to", "clk[0]",
                                   "--min-stages", "2", "--stats")
        self.assertIn("receivers=3 crossings=6 violations=0", err)
        pairs = [(r["source"], r["capture"]) for r in rows]
        self.assertEqual(pairs, [(f"tx[{j}]", f"rx[{i}]") for i in range(3) for j in range(i + 1)])
        for row in rows:
            self.assertEqual(row["logic_stages"], "1")
            self.assertEqual(row["sample_stages"], "2")
            self.assertNotIn("$", row["path"])
        filtered, _ = self.crossings(BUS, "--signals", "rx[1:0]")
        self.assertEqual(filtered, rows[:3])

    def test_shorter_crossing_than_critical_path(self):
        net = """clock a 1
clock b 2
input pad 1
dff external pad a init 0
dff local pad b init 0 after 10
gate mix XOR local external
dff target mix b init 0
"""
        timed = subprocess.run([EXE, "timing", "-", "--captures", "--signals", "target"],
                               input=net, text=True, capture_output=True, timeout=10, check=True)
        self.assertIn("capture,target,local,b,b,10,", timed.stdout)
        rows, _ = self.crossings(net, "--fail-on-crossing", code=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["path"], "external -> mix -> target.D")

    def test_round_trip_example(self):
        net = (EXAMPLES / "handshake.ew").read_text()
        rows, _ = self.crossings(net, "--min-stages", "2")
        self.assertEqual([r["path"] for r in rows], ["rx2 -> ack1.D", "req -> rx1.D"])
        self.assertEqual([r["sample_stages"] for r in rows], ["2", "2"])
        result = subprocess.run([EXE, "run", "-"], input=net, text=True, capture_output=True,
                                check=True, timeout=10)
        previous = None
        changes = []
        for row in csv.DictReader(result.stdout.splitlines()):
            if previous != row["accepted"]:
                changes.append((int(row["time_ns"]), row["accepted"]))
            previous = row["accepted"]
        self.assertEqual(changes, [(0, "0"), (15, "1"), (25, "0"), (45, "1"), (55, "0")])

    def test_bad_selectors(self):
        for flags in [("--from", "data"), ("--from", "data[0]"), ("--to", "clk"),
                      ("--signals", "data"), ("--signals", "rx,rx[1]"), ("--from", "bad"),
                      ("--min-stages", "0"), ("--from", "clk[0]", "--from", "clk[1]"),
                      ("--quiet", "--quiet"), ("--top", "1")]:
            with self.subTest(flags=flags):
                self.crossings(BUS, *flags, code=2)

    def test_no_registers(self):
        rows, err = self.crossings("input a 1\ngate b NOT a\n", "--fail-on-crossing", "--stats")
        self.assertEqual(rows, [])
        self.assertIn("crossings=0", err)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
