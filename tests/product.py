"""Multiplier structure, timing, diagnostics and ternary invariants."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

OPS = ("MUL", "MULH", "SMULH", "UMUL", "SMUL")
ROOT = Path(__file__).resolve().parents[1]


class Multiply(unittest.TestCase):
    def invoke(self, net, *args, command="run", status=0):
        p = subprocess.run([EXE, command, "-", *args], input=net, capture_output=True,
                           text=True, timeout=40)
        self.assertEqual(p.returncode, status, p.stderr)
        return p

    def test_commutative_unknown_bits(self):
        net = ["input a 0000", "input b 0000"]
        for op in OPS:
            net += [f"gate {op}_ab {op} a b", f"gate {op}_ba {op} b a"]
        net.append("probe " + " ".join(f"{op}_{order}" for op in OPS for order in ("ab", "ba")))
        p = self.invoke("\n".join(net) + "\n", "--ternary", command="truth")
        data = list(csv.reader(io.StringIO(p.stdout)))[1:]
        self.assertEqual(len(data), 9**4)
        for row in data:
            self.assertEqual(row[3::2], row[4::2], row[:3])

    def test_sign_boundary_and_slices(self):
        net = """module multiply a b -> u s
gate u UMUL a b
gate s SMUL a b
end
use pair multiply bus[8:5] bus[3:0] -> unsigned signed
input bus 1101x0101
expect 0 unsigned 01000001
expect 0 signed 11110001
at 1 bus 1000x1000
expect 1 unsigned 01000000
expect 1 signed 01000000
"""
        self.assertIn("checks=32 failures=0", self.invoke(net, "--stats").stderr)

    def test_bit_level_feedback(self):
        legal = """input lo 1
input b 11
gate a CAT p[0] lo
gate p MUL a b
probe p
"""
        self.assertEqual(self.invoke(legal).stdout, "time_ns,p[1:0]\n0,01\n")
        for op in ("MULH", "SMULH"):
            self.assertEqual(self.invoke(f"gate p {op} p p\nprobe p\n").stdout, "time_ns,p\n0,0\n")
        for op in ("MUL", "MULH", "SMULH"):
            bad = f"input b 11\ngate p {op} p b after 1\n"
            self.assertIn("cycle", self.invoke(bad, command="check", status=2).stderr)
        for op in ("SMUL", "UMUL"):
            bad = f"input b 11\ngate p {op} p[1:0] b\n"
            self.assertIn("cycle", self.invoke(bad, command="check", status=2).stderr)

    def test_timed_visible_output_only(self):
        net = """input a 00
input b 11
gate widening UMUL a b after 2/4 transport
gate upper MULH a b after 2/4 transport
gate low MUL a b after 2/4 transport
gate pair CAT upper low
probe widening pair
at 5 a 11
at 10 a 00
"""
        self.assertEqual(self.invoke(net, "--until", "16").stdout,
                         "time_ns,widening[3:0],pair[3:0]\n"
                         "0,xxxx,xxxx\n4,0000,0000\n7,1001,1001\n14,0000,0000\n")

    def test_malformed(self):
        prefix = "input a 01\ninput b 111\n"
        for op in OPS:
            for expr in (f"p {op} a b", f"p[2:0] {op} a a", f"p {op} a", f"p {op} a a b"):
                with self.subTest(expr=expr):
                    self.invoke(prefix + "gate " + expr + "\n", command="check", status=2)
        for op in ("SMUL", "UMUL"):
            net = f"gate p {op} p p\n"
            self.assertIn("circular product", self.invoke(net, command="check", status=2).stderr)

    def test_preflight_capacity(self):
        for op in OPS:
            net = f"input a {'0' * 3000}\ngate p {op} a a\n"
            p = self.invoke(net, command="check", status=2)
            self.assertIn("2000000 primitive nodes", p.stderr)
        long_word = "0" * 32769
        p = self.invoke(f"input a {long_word}\ngate p SMUL a a\n", command="check", status=2)
        self.assertIn("65536 bits", p.stderr)

    def test_serial_multiplier_all_binary_histories(self):
        net = (ROOT / "examples/serial_mul.ew").read_text()
        p = self.invoke(net, "--stats", command="verify")
        self.assertIn("result=verified", p.stderr)
        self.assertIn("states=1472 transitions=753664", p.stderr)
        self.assertIn("rules=3 covered=3", p.stderr)
        p = self.invoke(net, "--vectors", ROOT / "examples/serial_mul.csv", "--stats")
        self.assertIn("checks=171 failures=0", p.stderr)
        self.assertIn("45,0,0000,0000,1,000,10001111,1\n", p.stdout)
        self.assertIn("95,0,0101,1101,1,000,11100001,1\n", p.stdout)

    def test_wrong_multiplier_bit_has_shortest_witness(self):
        net = (ROOT / "examples/serial_mul.ew").read_text()
        wrong = net.replace("MUX multiplier[0]", "MUX multiplier[1]")
        p = self.invoke(wrong, "--stats", command="verify", status=1)
        self.assertIn("result=violation depth=6 time_ns=55", p.stderr)
        self.assertIn("5,1,0001,0001,0\n", p.stdout)
        for circuit, status in ((wrong, 1), (net, 0)):
            with tempfile.TemporaryDirectory() as root:
                design = Path(root) / "serial.ew"
                design.write_text(circuit)
                replay = subprocess.run([EXE, "run", design, "--vectors", "-", "--until", "55"],
                                        input=p.stdout, capture_output=True, text=True, timeout=10)
                self.assertEqual(replay.returncode, status, replay.stderr)
                if status:
                    self.assertIn("expected matches=1, got 0", replay.stderr)

    def test_halves_use_only_the_needed_gates(self):
        for op, gates in zip(OPS, (151, 361, 365, 369, 373)):
            net = f"input a 00000000\ninput b 00000000\ngate p {op} a b\nprobe p\n"
            p = self.invoke(net, "--quiet", "--stats", command="truth")
            self.assertIn(f"cases=65536 batches=1024 gates={gates}", p.stderr)

    def test_qproduct_demo(self):
        net = (ROOT / "examples/qproduct.ew").read_text()
        p = self.invoke(net, "--vectors", ROOT / "examples/qproduct.csv", "--stats")
        self.assertIn("checks=528 failures=0", p.stderr)
        data = list(csv.reader(io.StringIO(p.stdout)))[1:]
        self.assertEqual(data[0][-4:], ["10000000", "01111111", "01111111", "01111111"])
        self.assertEqual(data[3][-4:], ["00000000", "00000000", "00000001", "00000000"])


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
