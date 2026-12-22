"""Black-box checks for the native switching report."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
HEADER = "group,bits,pins,rises,falls,to_x,from_x,toggles,pin_toggles,unknown_bits\n"


class Switching(unittest.TestCase):
    def invoke(self, design, *args, status=0):
        path = ROOT / "examples" / design if design.endswith(".ew") else "-"
        p = subprocess.run([EXE, "switching", path, *args], text=True, capture_output=True,
                           input=design if path == "-" else None, timeout=10)
        self.assertEqual(p.returncode, status, p.stderr)
        return p

    def test_sample_phase_and_budget(self):
        p = self.invoke("hidden.ew", "--gates", "--budget", "0")
        self.assertEqual(p.stdout, HEADER + "XOR,1,1,0,0,0,0,0,0,0\n")
        p = self.invoke("hidden.ew", "--gates", "--both-phases", "--budget", "5", status=1)
        self.assertEqual(p.stdout, HEADER + "XOR,1,1,3,3,0,0,6,6,0\n")
        self.assertIn("6 toggles exceed budget 5", p.stderr)
        p = self.invoke("hidden.ew", "--signals", "skew", "--both-phases", "--budget", "4",
                        "--from", "2", "--stats", "--quiet")
        self.assertEqual(p.stdout, "")
        self.assertIn("toggles=4 pin_toggles=4", p.stderr)

    def test_unknown_baseline_and_transport(self):
        net = "input d 0\ngate y BUF d after 5\nat 2 d 1\nat 5 d 0\nuntil 10\n"
        p = self.invoke(net, "--gates", "--reject-x", status=1)
        self.assertEqual(p.stdout, HEADER + "BUF,1,0,0,0,0,1,0,0,1\n")
        self.assertIn("1 selected bit reached x", p.stderr)
        p = self.invoke(net, "--signals", "y", "--from", "3", "--until", "3", "--reject-x", status=1)
        self.assertEqual(p.stdout, HEADER + "BUF,1,0,0,0,0,0,0,0,1\n")
        net = net.replace("after 5", "after 5 transport")
        p = self.invoke(net, "--gates", "--reject-x", "--from", "5")
        self.assertEqual(p.stdout, HEADER + "BUF,1,0,1,1,0,0,2,0,0\n")
        p = self.invoke(net, "--gates", "--delay", "y=5:6", "--case", "1", "--from", "6")
        self.assertEqual(p.stdout, HEADER + "BUF,1,0,1,0,0,0,1,0,0\n")

    def test_many_x_changes_one_bit(self):
        net = "input x1 x\nat 1 x1 1\nat 2 x1 x\nat 3 x1 0\nat 4 x1 1\nat 5 x1 x\n"
        p = self.invoke(net, "--group", "total")
        self.assertEqual(p.stdout, HEADER + "TOTAL,1,0,1,0,2,2,1,0,1\n")
        p = self.invoke(net, "--gates", "--group", "total")
        self.assertEqual(p.stdout, HEADER + "TOTAL,0,0,0,0,0,0,0,0,0\n")

    def test_hidden_ram_and_pin_counts(self):
        net = """input d 1
clock clk 2
input w 0
input r 0
input en 1
ram q r w d en clk init 0 0
at 3 w 1
at 7 r 1
until 8
"""
        p = self.invoke(net, "--group", "node", "--stats")
        records = {r["group"]: r for r in csv.DictReader(io.StringIO(p.stdout))}
        self.assertEqual([records[k]["rises"] for k in ("q@0", "q@1", "q")], ["1"]*3)
        self.assertEqual(records["clk"]["pin_toggles"], "8")
        self.assertEqual(records["d"]["pins"], "2")
        self.assertIn("bits=11 pins=14 groups=11 toggles=12 pin_toggles=16", p.stderr)

    def test_selection_tie_order_and_top(self):
        net = "input bus 0000\ngate a XOR bus[3] bus[3]\nat 1 bus 1111\n"
        p = self.invoke(net, "--group", "node", "--signals", "bus[3:2],bus[0]")
        self.assertEqual(p.stdout, HEADER + "bus[0],1,0,1,0,0,0,1,0,0\n"
                         "bus[2],1,0,1,0,0,0,1,0,0\nbus[3],1,2,1,0,0,0,1,2,0\n")
        p = self.invoke(net, "--group", "node", "--top", "1", "--budget", "3", status=1)
        self.assertIn("4 toggles exceed budget 3", p.stderr)
        self.assertEqual(len(p.stdout.splitlines()), 2)
        quiet = self.invoke(net, "--group", "node", "--quiet", "--stats")
        self.assertEqual(quiet.stdout, "")
        self.assertIn("bits=5 pins=2 groups=5 toggles=4 pin_toggles=2", quiet.stderr)

    def test_mask_layouts(self):
        for source, expected in (("mask_output.ew", (18012, 18062)), ("mask_inputs.ew", (15076, 20106))):
            for suffix, toggles in zip(("bursts", "shifted"), expected):
                p = self.invoke(source, "--vectors", ROOT / f"examples/mask_{suffix}.csv",
                                "--gates", "--reject-x", "--group", "total", "--stats")
                self.assertIn(f"toggles={toggles} ", p.stderr)
                self.assertIn("checks=4112 failures=0", p.stderr)
                row, = csv.DictReader(io.StringIO(p.stdout))
                self.assertEqual(int(row["bits"]), 385)
                self.assertEqual(int(row["toggles"]), toggles)

    def test_checks_and_maximum_time(self):
        end = 2**64 - 1
        net = f"input a 0\nat {end} a 1\nexpect {end} a 0\n"
        p = self.invoke(net, "--from", str(end - 1), "--stats", status=1)
        self.assertIn("checks=1 failures=1", p.stderr)
        self.assertEqual(p.stdout, HEADER + "INPUT,1,0,1,0,0,0,1,0,0\n")
        self.invoke(net, "--max-slots", "1", status=2)

    def test_invalid_options(self):
        net = "input a 0\n"
        for args in (["--groups"], ["--group", "unknown"], ["--group", "node", "--group", "kind"],
                     ["--both-phases", "--both-phases"], ["--gates", "--signals", "a"],
                     ["--signals", "a,a"], ["--signals", "b"], ["--from", "1"], ["--budget", "-1"],
                     ["--max-slots", "0"], ["--top", "0"], ["--vectors", "-"], ["--case", "1"]):
            with self.subTest(args=args):
                self.assertEqual(self.invoke(net, *args, status=2).stdout, "")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
