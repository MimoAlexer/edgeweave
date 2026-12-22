"""Checks for word ordering, arithmetic shift, modules and timed edges."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = (1 << 64) - 1


class Order(unittest.TestCase):
    def invoke(self, net, *args, command="run", status=0):
        p = subprocess.run([EXE, command, "-", *args], input=net, capture_output=True,
                           text=True, timeout=40)
        self.assertEqual(p.returncode, status, p.stderr)
        return p

    def test_timed_mixed_signs(self):
        text = """input a 1111
input b 0000
gate u LT a b after 2/5
gate s SLT a b after 3/4
gate ueq LE b a
gate seq SLE b a
gate half ASR a 1 after 2
probe u s ueq seq half
at 8 a 0011
at 8 b 1101
"""
        p = self.invoke(text, "--until", "14")
        self.assertEqual(p.stdout, "time_ns,u,s,ueq,seq,half[3:0]\n"
                                   "0,x,x,1,0,xxxx\n2,x,x,1,0,1111\n3,x,1,1,0,1111\n"
                                   "5,0,1,1,0,1111\n8,0,1,0,1,1111\n10,1,1,0,1,0001\n"
                                   "12,1,0,0,1,0001\n")

    def test_aliases_follow_local_x_rules(self):
        net = """input bus x0
gate a LT bus bus
gate b SLE bus bus
gate c ASR bus 8
probe a b c
"""
        self.assertTrue(self.invoke(net).stdout.endswith("0,x,x,xx\n"))

    def test_forward_module(self):
        net = """module order a b -> flag half
gate flag SLE a b
gate half ASR b 1
end
use dut order a[5:3] b[4:2] -> ok mid
input b 011000
input a 101001
expect 0 ok 1
expect 0 mid 111
"""
        self.assertIn("checks=4 failures=0", self.invoke(net, "--stats").stderr)

    def test_maximum_shift(self):
        net = f"""input value x10
gate a ASR value {MAX}
gate b ASR value 0
gate c SHR value {MAX}
probe a b c
"""
        self.assertTrue(self.invoke(net).stdout.endswith("0,xxx,x10,000\n"))

    def test_reject_bad_widths_shifts_and_cycles(self):
        data = "input a 10\ninput b 110\n"
        for op in ("LT", "LE", "SLT", "SLE"):
            for spec in (f"x {op} a b", f"x[2:0] {op} a a", f"x {op} a", f"x {op} a a b"):
                with self.subTest(spec=spec):
                    self.invoke(data + "gate " + spec + "\n", command="check", status=2)
            net = f"gate q {op} q a\ninput a 1\n"
            self.assertIn("cycle", self.invoke(net, command="check", status=2).stderr)
        for count in ("", "-3", "b", str(MAX+1), "1 2"):
            self.invoke(data + f"gate mid ASR a {count}\n", command="check", status=2)
        p = self.invoke("gate q[3:0] ASR q 1 after 1\n", command="check", status=2)
        self.assertIn("cycle", p.stderr)

    def test_unconstrained_unknowns_are_lossless_for_order(self):
        source = """input a 0000
input b 0000
gate lt LT a b
gate le LE a b
gate slt SLT a b
gate sle SLE a b
probe lt le slt sle
"""
        p = self.invoke(source, "--stats", "--fail-on-loss", command="xprop")
        self.assertIn("loss_patterns=0", p.stderr)
        for row in csv.DictReader(io.StringIO(p.stdout)):
            self.assertEqual(row["patterns"], "6561")
            self.assertEqual(row["exact_known"], row["sim_known"])

    def test_thermostat(self):
        net = (ROOT / "examples/thermostat.ew").read_text()
        p = self.invoke(net, "--stats", command="verify")
        self.assertIn("result=verified", p.stderr)
        self.assertIn("rules=2 covered=2", p.stderr)
        p = self.invoke(net, "--cover", "--stats", command="verify")
        self.assertIn("result=covered depth=2", p.stderr)
        self.assertIn("rules=2 best_covered=2", p.stderr)
        rows = self.invoke(net, "--depth", "2", command="histories")
        self.assertTrue(rows.stdout.endswith("2,15,256,50,206,0,0\n"))
        self.invoke(net + "at 1 temp 1100\nat 10 temp 0001\nat 20 temp 0011\n"
                          "expect 5 heat 1\nexpect 15 heat 1\nexpect 25 heat 0\nuntil 25\n")

    def test_signed_midpoint(self):
        net = (ROOT / "examples/midpoint.ew").read_text()
        p = self.invoke(net + "at 1 left 01111111\nat 1 right 01111111\n"
                              "at 2 left 10000000\nat 2 right 10000000\n"
                              "at 3 left 11111111\nat 3 right 00000001\n")
        rows = [r[2:] for r in list(csv.reader(io.StringIO(p.stdout)))[2:]]
        self.assertEqual(rows, [["01111111", "11111111", "01111110", "01111111", "01111111", "01111111", "1"],
                                ["10000000", "00000000", "10000000", "10000000", "10000000", "10000000", "1"],
                                ["00000001", "00000000", "11111111", "00000000", "00000000", "00000000", "0"]])


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
