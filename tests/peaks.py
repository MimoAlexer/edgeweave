"""Rolling limits, event boundaries and joint peak diagnostics."""
from pathlib import Path
import subprocess
import sys
import unittest


class PeakTests(unittest.TestCase):
    def invoke(self, net, *args, status=0):
        p = subprocess.run([EXE, "switching", "-", *args], text=True, input=net,
                           capture_output=True, timeout=10)
        self.assertEqual(p.returncode, status, p.stderr)
        return p

    def test_peak_is_joint_even_if_top_prints_one(self):
        net = """input a 0
input b 0
input c 0
at 1 a 1
at 1 b 1
at 2 a 0
at 4 b 0
at 5 c 1
at 6 c 0
until 10
"""
        p = self.invoke(net, "--group", "node", "--window", "2", "--top", "1",
                        "--peak-budget", "2", "--stats", status=1)
        self.assertEqual(p.stdout.splitlines()[1:], ["a,1,0,1,1,0,0,2,0,0,2,0,2"])
        self.assertIn("peak_toggles=3 peak_start_ns=0 peak_end_ns=2", p.stderr)
        self.assertIn("peak 3 exceeds budget 2 in (0, 2] ns", p.stderr)
        p = self.invoke(net, "--group", "node", "--quiet", "--stats", "--window", "2",
                        "--peak-budget", "3", "--budget", "6")
        self.assertIn("peak_toggles=3 peak_start_ns=0 peak_end_ns=2", p.stderr)
        self.assertEqual(p.stdout, "")

    def test_peak_sort_precedes_total(self):
        net = """input a 0
input b 0
at 1 a 1
at 4 a 0
at 7 a 1
at 8 b 1
at 9 b 0
"""
        p = self.invoke(net, "--group", "node", "--window", "2")
        self.assertEqual(p.stdout.splitlines()[1:], ["b,1,0,1,1,0,0,2,0,0,2,7,9",
                                                    "a,1,0,2,1,0,0,3,0,0,1,0,1"])

    def test_slot_and_window_limits(self):
        net = "input v 00\nat 1 v 11\nat 3 v 00\nuntil 8\n"
        for width in ("1", "8", str(2**64 - 1)):
            self.invoke(net, "--group", "node", "--window", width, "--max-window-entries", "1")
        p = self.invoke(net, "--window", "5", "--group", "node", "--max-window-entries", "1", status=2)
        self.assertIn("history exceeds", p.stderr)
        self.assertEqual(p.stdout, "")
        # At 3 ns the events at 1 ns are exactly on the excluded boundary.
        p = self.invoke(net, "--window", "2", "--group", "node", "--max-window-entries", "2")
        self.assertIn(",1,0,1\n", p.stdout)
        for args in (["--window", "0"], ["--window", "2", "--window", "2"],
                     ["--peak-budget", "1"], ["--max-window-entries", "10"],
                     ["--window", "4", "--max-window-entries", "0"]):
            self.assertEqual(self.invoke(net, *args, status=2).stdout, "")

    def test_zero_and_unknowns(self):
        p = self.invoke("input a x\nat 10 a 0\n", "--window", "100", "--from", "6",
                        "--group", "total", "--peak-budget", "0")
        self.assertTrue(p.stdout.endswith("TOTAL,1,0,0,0,0,1,0,0,1,0,6,6\n"))

    def test_gray_code_masks(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        for design, count, peak, end, status in (("output", 35084, 106, 82, 0), ("inputs", 18384, 329, 171, 1)):
            net = (examples / f"mask_{design}.ew").read_text()
            p = self.invoke(net, "--vectors", examples / "mask_gray.csv", "--gates", "--group", "total",
                            "--window", "1", "--peak-budget", "200", "--stats", status=status)
            self.assertIn("checks=8208 failures=0", p.stderr)
            self.assertIn(f"toggles={count} ", p.stderr)
            self.assertTrue(p.stdout.endswith(f",{peak},{end-1},{end}\n"))
            if status:
                self.assertIn("peak 329 exceeds budget 200 in (170, 171] ns", p.stderr)

    def test_same_timestamp_both_phases(self):
        source = (Path(__file__).resolve().parents[1] / "examples/hidden.ew").read_text()
        p = self.invoke(source, "--gates", "--window", "1", "--both-phases", "--peak-budget", "1", status=1)
        self.assertTrue(p.stdout.endswith("XOR,1,1,3,3,0,0,6,6,0,2,1,2\n"))
        p = self.invoke(source, "--window", "5", "--signals", "skew", "--both-phases")
        self.assertTrue(p.stdout.endswith("XOR,1,1,3,3,0,0,6,6,0,4,1,6\n"))


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
