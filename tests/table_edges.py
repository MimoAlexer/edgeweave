"""Native truth-table interface, bounds, masks, formatting and replay."""

import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
DESIGN = "input a 00\ninput b 1\ngate y MUX b a a\nprobe a b y\n"


class TableEdges(unittest.TestCase):
    def invoke(self, net, *options, status=0):
        result = subprocess.run([EXE, "truth", "-", *options], text=True, input=net,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertTrue(result.stderr.strip())
            self.assertEqual(result.stdout, "")
        return result

    def test_majority(self):
        output = self.invoke((EXAMPLES / "majority.ew").read_text(), "--ternary", "--stats")
        rows = list(csv.reader(io.StringIO(output.stdout)))
        self.assertEqual(rows[0], ["time_ns", "drive.a", "drive.b", "drive.c", "expect.vote"])
        for index, (t, a, b, c, y) in enumerate(rows[1:]):
            self.assertEqual(index, int(t))
            self.assertEqual(y, next((v for v in "01" if (a+b+c).count(v) >= 2), "x"))
        self.assertIn("cases=27 batches=1 gates=5", output.stderr)

    def test_slices_and_cone_pruning(self):
        net = """input w 1101
gate high NOT w
gate ignored XOR high w
probe ignored
"""
        output = self.invoke(net, "--inputs", "w[0],w[2:1]", "--signals", "high[1],w", "--stats")
        self.assertIn("gates=1", output.stderr)
        rows = list(csv.reader(io.StringIO(output.stdout)))
        self.assertEqual(rows[0], ["time_ns", "drive.w[0]", "drive.w[2:1]",
                                   "expect.high[1]", "expect.w[3:0]"])
        for i, row in enumerate(rows[1:]):
            a, b = str(i // 4), f"{i % 4:02b}"
            self.assertEqual(row, [str(i), a, b, str(int(b[-1]) ^ 1), "1" + b + a])

    def test_last_batch_and_large_case_limits(self):
        for width in (1, 5, 6, 7, 10, 16):
            net = "input a " + "0" * width + "\ngate y NOT a\n"
            result = self.invoke(net, "--quiet", "--stats")
            self.assertEqual(result.stdout, "")
            cases = 1 << width
            self.assertIn(f"cases={cases} batches={(cases + 63)//64}", result.stderr)
        for width in (17, 64, 1024):
            net = "input a " + "0" * width + "\ngate y NOT a\n"
            options = [] if width == 17 else ["--max-cases", str(2**64 - 1)]
            result = self.invoke(net, *options, status=2)
            self.assertIn("exceeds --max-cases", result.stderr)
        net = "input a " + "0" * 41 + "\ngate y NOT a"
        self.invoke(net, "--ternary", "--max-cases", str(2**64 - 1), status=2)
        self.invoke(DESIGN, "--ternary", "--max-cases", "26", status=2)
        self.invoke(DESIGN, "--ternary", "--max-cases", "27")

    def test_no_variables(self):
        result = self.invoke("gate q[3:0] SHR q 1\n", "--stats")
        self.assertEqual(result.stdout, "time_ns,expect.q[3:0]\n0,0000\n")
        self.assertIn("input_bits=0", result.stderr)
        self.invoke("input x 0\nprobe x\n", status=2)
        self.assertEqual(self.invoke("input x 0\n", "--signals", "x").stdout,
                         "time_ns,drive.x,expect.x\n0,0,0\n1,1,1\n")

    def test_duplicate_selection_diagnostic(self):
        result = self.invoke(DESIGN, "--inputs", "a,a", status=2)
        self.assertIn("--inputs", result.stderr)
        self.assertNotIn("--signals", result.stderr)

    def test_bad_circuits_and_switches(self):
        for net in ["input a 0\nclock c 2\ngate g NOT a\n", "input a 0\ndff q a a init 0\n",
                    "input a 0\ngate g NOT a after 1\n", "input a 0\nrom q a 1 0 after 5\n",
                    "input a 1\nram q a a a a a init 1 0\n"]:
            self.invoke(net, status=2)
        for flags in ["--inputs y", "--inputs", "--inputs a,a[0]", "--signals y[1],y",
                      "--max-cases -1", "--max-cases 0", "--stats --stats", "--signals fake",
                      "--ternary --ternary", "--inputs a --inputs b", "--until 5",
                      "--signals", "--max-cases 8 --max-cases 9", "--limit 2"]:
            with self.subTest(flags=flags):
                self.invoke(DESIGN, *flags.split(), status=2)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
