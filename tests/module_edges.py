"""Lexical scope, port validation, recursion, width binding and top-level tools."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
INVERTER = "module invert src -> dst\ngate dst NOT src\nend\n"
NET = """input a 1010
use inst pair a -> result
module pair p -> z
gate temp NOT p
gate z BUF temp
end
"""


class ModuleEdges(unittest.TestCase):
    def cli(self, command, design, *options, status=0):
        result = subprocess.run([EXE, command, "-", *options], input=design, text=True,
                                capture_output=True, timeout=12)
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.strip())
        return result

    def test_invalid_definitions(self):
        bad = [
            "end", "module", "use", "module m a -> y", "module m a -> y\nend extra",
            "module m a y\nend", "module m a[0] -> y\nend", "module m a -> a\nend",
            "module m a a -> y\nend", "module m a -> y y\nend",
            "module m -> y\nend", "module m a ->\nend", "module m a -> y\nend",
            "module m a -> y\nmodule n a -> y\nend\nend",
            "module m a -> y\ngate y NOT exterior\nend",
            "module m a -> y\ngate a BUF y\ngate y NOT a\nend",
            "module m a -> y\ngate y NOT a\ngate y BUF a\nend",
            "module m a -> y\nuse h missing a -> y\nend",
            "module m a -> y\nuse h m a -> y\nend",
            "module m a -> y\nuse h n a -> y\nend\nmodule n a -> y\nuse i m a -> y\nend",
            "module m a -> y\ndff y a a init z\nend",
            "module m a -> y\ndff y a a init 0 reset exterior 1\nend",
            "module m a -> y\nram y a a a a exterior init 0 1\nend",
            "module m a -> y\ngate a__b NOT a\ngate y BUF a__b\nend",
            INVERTER + INVERTER]
        for statement in ["input b 0", "clock clk 3", "probe y", "at 3 a 0", "until 1",
                          "expect 3 y 1", "known 1 2 y", "respond rising a 1 2 y 1"]:
            bad.append(f"module m a -> y\ngate y NOT a\n{statement}\nend")
        for fragment in bad:
            for action in ["check", "run"]:
                with self.subTest(action=action, fragment=fragment):
                    out = self.cli(action, "input exterior 0\n" + fragment + "\n", status=2)
                    self.assertIn("line ", out.stderr)

    def test_bad_instances(self):
        for call in ["use u invert a ->", "use u invert -> y", "use u foo a -> y",
                     "use x__y invert a -> y", "use u invert a a -> y",
                     "use u invert a -> y y2", "use u invert a -> a",
                     "use u invert a -> y[1:0]", "use u invert missing -> y",
                     "use u invert a -> y\nuse u invert a -> z",
                     "use u invert a -> y\nuse v invert a -> y"]:
            with self.subTest(call=call):
                self.cli("check", INVERTER + "input a 01\n" + call, status=2)
        self.cli("check", NET + "input inst__temp 0\n", status=2)

    def test_private_names_are_observational(self):
        for statement in ["gate y BUF inst__temp", "dff y inst__temp a[0] init 0000",
                          "rom y inst__temp[0] 0 1", "use v pair inst__temp -> y",
                          "dff y a a[0] init 0000 enable inst__temp[0]",
                          "ram m a[0] a[1] a inst__temp[2] a[3] init 0000 0001"]:
            with self.subTest(statement=statement):
                result = self.cli("check", NET + statement + "\n", status=2)
                self.assertIn("unknown signal 'inst__temp'", result.stderr)
        observed = NET + "probe inst__temp\nexpect 0 inst__temp 0101\n"
        self.assertIn("0,0101", self.cli("run", observed).stdout)
        self.assertIn("inst__temp[1]", self.cli("timing", NET, "--signals", "inst__temp[1]").stdout)

    def test_nested_slice_boundaries(self):
        design = """input a 10100101
module outer p -> y
use u inner p[3:1] -> y
end
module inner q -> y
gate y BUF q[1:0]
end
use t outer a[6:3] -> z
probe z
"""
        self.assertEqual(self.cli("run", design).stdout, "time_ns,z[1:0]\n0,10\n")
        self.assertIn("exceeds binding",
                      self.cli("check", design.replace("a[6:3]", "a[5:3]"), status=2).stderr)
        # The callee only reads the lower bits of the slice. Its original
        # upper bound must still be checked against the caller's full bus.
        for net in ["module s x -> y\ngate y BUF x[0]\nend\n",
                    "module s x -> y\nconst y 0\nend\n"]:
            self.cli("check", net + "input a 0000\nuse u s a[6:1] -> y\n", status=2)

    def test_cycles_and_state(self):
        loop = INVERTER + "use first invert y -> x\nuse second invert x -> y\n"
        self.assertIn("cycle", self.cli("check", loop, status=2).stderr)
        register = """module reg data clk -> q
dff q data clk init 0
end
clock tick 3
use state reg x tick -> y
probe tick y
until 9
"""
        net = INVERTER + "use comb invert y -> x\n" + register
        result = self.cli("run", net)
        self.assertEqual(result.stdout, "time_ns,tick,y\n0,0,0\n3,1,1\n6,0,1\n9,1,0\n")
        bad = net.replace("reg x tick", "reg x x")
        self.assertIn("clock source", self.cli("check", bad, status=2).stderr)

    def test_expansion_preflight(self):
        leaf = "module m0 a -> y\ngate y BUF a\nend\n"
        def chain(n, fork):
            lines = ["input x 1", leaf]
            for i in range(1, n):
                lines.append(f"module m{i} a -> y")
                if fork:
                    lines.append(f"use l m{i-1} a -> tmp")
                lines.extend([f"use r m{i-1} a -> y", "end"])
            lines.append(f"use top m{n-1} x -> result")
            return "\n".join(lines)
        self.cli("check", chain(64, False))
        self.assertIn("64 levels", self.cli("check", chain(65, False), status=2).stderr)
        self.assertIn("100000 instances", self.cli("check", chain(35, True), status=2).stderr)
        self.assertIn("1024 bytes", self.cli("check", chain(2, False).replace(
            "use top", "use " + "p"*1024), status=2).stderr)

    def test_internals_and_constants(self):
        plain = self.cli("run", NET)
        self.assertEqual(plain.stdout, "time_ns,a[3:0],result[3:0]\n0,1010,0101\n")
        debug = self.cli("run", NET + "probe inst__temp[1:0]\n")
        self.assertEqual(debug.stdout, "time_ns,inst__temp[1:0]\n0,01\n")
        net = "const c 1\ninput a 0\ngate y XOR a c\nprobe y\n"
        result = self.cli("truth", net)
        self.assertEqual(result.stdout, "time_ns,drive.a,expect.y\n0,0,1\n1,1,0\n")
        self.cli("truth", net, "--inputs", "c", status=2)
        self.cli("check", net + "at 9 c 0\n", status=2)
        self.cli("check", net + "dff q a c init 0\n", status=2)
        with tempfile.TemporaryDirectory() as folder:
            vectors = Path(folder) / "fixed.csv"
            vectors.write_text("time_ns,drive.c\n0,0\n")
            self.cli("check", net, "--vectors", vectors, status=2)

    def test_shipped_arithmetic(self):
        for flags, count in [([], 65536), (["--ternary", "--inputs", "left[3:0],right[3:0]"], 6561)]:
            result = self.cli("equiv", (EXAMPLES / "ripple8.ew").read_text(), EXAMPLES / "add8.ew",
                              *flags, "--stats", "--quiet")
            self.assertIn(f"cases={count} differing_cases=0", result.stderr)
        a = self.cli("run", (EXAMPLES / "ripple8.ew").read_text(), "--vectors", EXAMPLES / "ripple.csv")
        b = self.cli("run", (EXAMPLES / "add8.ew").read_text(), "--vectors", EXAMPLES / "ripple.csv")
        self.assertEqual(a.stdout, b.stdout)
        self.assertIn("3,11111111,11111111,111111110\n", a.stdout)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
