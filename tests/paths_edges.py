"""Path analysis beyond scalar random circuits."""

import csv
from pathlib import Path
import subprocess
import sys
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class PathEdges(unittest.TestCase):
    def timing(self, net, *args, status=0):
        p = subprocess.run([EXE, "timing", "-", *args], input=net, text=True,
                           capture_output=True, timeout=10)
        self.assertEqual(p.returncode, status, p.stderr)
        if status:
            self.assertTrue(p.stderr)
        return list(csv.DictReader(p.stdout.splitlines())), p.stderr

    def test_pipeline_budget_and_observed_time(self):
        design = (EXAMPLES / "pipeline.ew").read_text()
        rows, errors = self.timing(design, "--captures", "--signals", "out",
                                   "--top", "1", "--budget", "8", "--stats", status=1)
        self.assertIn("endpoints=4 reported=1 worst_ns=9 violations=3", errors)
        self.assertEqual(rows, [{
            "type": "capture", "endpoint": "out[1]", "source": "source[0]",
            "launch_clock": "clk", "capture_clock": "clk", "delay_ns": "9", "stages": "3",
            "path": "source[0] -> sum[0] -> shifted[1] -> next[1] -> out[1].D",
        }])
        self.timing(design, "--captures", "--budget", "9")
        packed, _ = self.timing(design, "--signals", "out[1:0]")
        self.assertEqual([r["delay_ns"] for r in packed], ["3", "3"])
        run = subprocess.run([EXE, "run", "-"], input=design, text=True,
                             timeout=10, capture_output=True, check=True)
        states = {r["time_ns"]: r for r in csv.DictReader(run.stdout.splitlines())}
        self.assertEqual(states["19"]["next[3:0]"], "0110")
        self.assertEqual(states["33"]["out[3:0]"], "0110")

    def test_path_sums_do_not_wrap(self):
        maximum = 2**64 - 1
        design = "input a 0\n"
        previous = "a"
        for i in range(13):
            design += f"gate g{i} NOT {previous} after {maximum}\n"
            previous = f"g{i}"
        rows, stats = self.timing(design, "--signals", previous, "--stats",
                                  "--budget", str(maximum), status=1)
        self.assertEqual(rows[0]["delay_ns"], str(maximum * 13))
        self.assertEqual(rows[0]["stages"], "13")
        self.assertIn(f"worst_ns={maximum * 13}", stats)

    def test_hidden_carry_and_ground(self):
        design = """input a 0000
input b 0000
gate delayed BUF a[0] after 7
gate combined CAT a[3:1] delayed
gate sum ADD combined b after 2
gate clear SHR a 4 after 3
"""
        rows, _ = self.timing(design, "--signals", "sum[3],clear[0]")
        self.assertEqual(rows[0]["path"], "a[0] -> delayed -> combined[0] -> sum[3]")
        self.assertEqual(rows[0]["delay_ns"], "9")
        self.assertEqual(rows[0]["stages"], "3")
        self.assertEqual(rows[1]["path"], "0 -> clear[0]")

    def test_invalid_request(self):
        net = "input a 00\n"
        for flags in [("--captures",), ("--captures", "--signals", "a"),
                      ("--signals", "a,a[0]"), ("--signals", "a[2]"),
                      ("--signals", "missing"), ("--budget", "-1"), ("--top", "0"),
                      ("--stats", "--stats"), ("--until", "2"), ("--top",)]:
            with self.subTest(flags=flags):
                self.timing(net, *flags, status=2)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
