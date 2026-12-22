"""Bit precision, binary preconditions and real replay errors."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SMALL = ROOT / "examples/unknown_carry.ew"


class XpropReports(unittest.TestCase):
    def cli(self, *args, net="", code=0):
        result = subprocess.run([EXE, *args], input=net, capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, code, (args, result.stdout[:180], result.stderr))
        if code == 2:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr)
        return result

    def test_completions_and_replay(self):
        result = self.cli("xprop", SMALL, "--stats", "--fail-on-loss", code=1)
        self.assertTrue(result.stdout.endswith("out_xor,81,42,40,0,2,39\nout_or,81,42,42,0,0,39\n"))
        self.assertIn("loss_patterns=2", result.stderr)
        self.assertIn("table_bytes=62", result.stderr)
        replay = self.cli("xprop", SMALL, "--replay").stdout
        self.assertTrue(replay.endswith("43,11,x1,1,1\n67,x1,11,1,1\n"))
        run = self.cli("run", SMALL, "--vectors", "-", "--quiet", "--stats", net=replay, code=1)
        self.assertIn("checks=4 failures=2", run.stderr)
        self.assertIn("at 67 ns, expected out_xor=1, got x", run.stderr)
        precise = self.cli("xprop", SMALL, "--signals", "out_or", "--fail-on-loss", "--replay")
        self.assertEqual(precise.stdout, "time_ns,drive.left[1:0],drive.right[1:0],expect.out_or\n")

    def test_zero_variables_and_incomplete_assignments(self):
        net = "const a 0\ngate b NOT a\nprobe b\n"
        result = self.cli("xprop", "-", "--stats", net=net)
        self.assertIn("binary=1 patterns=1", result.stderr)
        self.assertIn("table_bytes=1", result.stderr)
        self.assertTrue(result.stdout.endswith("b,1,1,1,0,0,0\n"))
        net = "input a 0\ninput b x\ngate y AND a b\nprobe y\n"
        report = self.cli("xprop", "-", "--examples", "--inputs", "a", net=net, code=2)
        self.assertIn("binary assignment 1", report.stderr)
        self.cli("xprop", "-", net="const bad x\n", code=2)
        masked = "const a 0\nconst b x\ngate y AND a b\nprobe y\n"
        self.assertTrue(self.cli("xprop", "-", net=masked).stdout.endswith("y,1,1,1,0,0,0\n"))

    def test_rom_and_size_bounds(self):
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / "mux.hex"
            image.write_text("0 1\n")
            net = "input a 0\nrom y a fill 2 x\nprobe y\n"
            self.cli("xprop", "-", net=net, code=2)
            ok = self.cli("xprop", "-", "--image", f"y={image}", net=net)
            self.assertTrue(ok.stdout.endswith("y,3,2,2,0,0,1\n"))
        large = "input a "+"0"*20+"\nconst y "+"0"*64+"\nprobe y\n"
        sized = self.cli("xprop", "-", "--max-cases", str(3**20), net=large, code=2)
        self.assertIn("64 MiB", sized.stderr)
        huge = "input a "+"0"*41+"\nconst y 1\nprobe y\n"
        self.cli("xprop", "-", "--max-cases", str(2**64-1), net=huge, code=2)

    def test_flag_errors(self):
        for opts in (("--max-cases", "80"), ("--limit", "2"), ("--limit", "0", "--examples"),
                     ("--replay", "--examples"), ("--fail-on-loss", "--fail-on-loss"),
                     ("--inputs", "out_or"), ("--signals", "out_or,out_or"),
                     ("--inputs", "left,left[0]"), ("--ternary",)):
            self.cli("xprop", SMALL, *opts, code=2)
        self.cli("xprop", ROOT / "examples/counter.ew", code=2)
        self.cli("xprop", "-", net="input x 1\ngate y BUF x after 1\n", code=2)

    def test_recreate_small_study(self):
        proc = subprocess.run([sys.executable, ROOT / "tools/carry_study.py", EXE, "--quick"],
                              text=True, capture_output=True, timeout=35)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Independent counts", proc.stdout)
        self.assertIn("6.55%", proc.stdout)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
