"""Stuck-at coverage limits, word indexing and vector replay from the CLI."""
import csv
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
PAIR = """input a 0
input b 0
gate y AND a b
gate z XOR a a
probe y
"""
HEADER = "site,stuck_at,detecting_cases,first_case\n"
FIELDS = """a,0,1,3
a,1,1,1
b,0,1,3
b,1,1,2
y,0,1,3
y,1,3,0
z,0,0,
z,1,0,
"""
COMPACT = """time_ns,drive.a,drive.b,expect.y
1,0,1,0
2,1,0,0
3,1,1,1
"""


def invoke(*args, stdin=None):
    return subprocess.run([EXE, *args], input=stdin, text=True, capture_output=True, timeout=20)


class FaultsCLI(unittest.TestCase):
    def check(self, *args, design=PAIR, code=0):
        p = invoke("faults", "-", *args, stdin=design)
        self.assertEqual(p.returncode, code, p.stderr)
        if code == 2:
            self.assertFalse(p.stdout)
        return p

    def test_two_input_and_disconnected_wire(self):
        p = self.check("--stats")
        self.assertEqual(p.stdout, HEADER + FIELDS)
        self.assertIn("cases=4 sites=4 faults=8 detected=6 undetected=2", p.stderr)
        missed = self.check("--only-undetected", "--fail-on-undetected", code=1)
        self.assertEqual(missed.stdout, HEADER + "z,0,0,\nz,1,0,\n")
        self.assertIn("2 of 8 faults undetected", missed.stderr)
        self.assertEqual(self.check("--compact").stdout, COMPACT)
        self.assertEqual(self.check("--compact", "--fail-on-undetected", code=1).stdout, COMPACT)
        self.assertEqual(self.check("--quiet", "--stats", "--compact").stdout, "")
        full = self.check("--sites", "a,b,y", "--only-undetected", "--fail-on-undetected")
        self.assertEqual(full.stdout, HEADER)

    def test_bus_selections_and_msb_first(self):
        body = "input b 01010101\ngate q NOT b\nprobe q\n"
        args = ["--inputs", "b[1:0],b[7:6]", "--sites", "q[1:0],b[7],q[4:3]",
                "--signals", "q[1:0],q[7],q[4]"]
        rows = list(csv.reader(io.StringIO(self.check(*args, design=body).stdout)))
        self.assertEqual([r[0] for r in rows[1::2]], ["q[1]", "q[0]", "b[7]", "q[4]", "q[3]"])
        self.assertEqual([r[2:] for r in rows[1:]], [
            ["8", "0"], ["8", "8"], ["8", "0"], ["8", "4"],
            ["8", "2"], ["8", "0"], ["0", ""], ["16", "0"], ["0", ""], ["0", ""]])
        vectors = self.check(*args, "--compact", design=body).stdout
        self.assertTrue(vectors.startswith("time_ns,drive.b[1:0],drive.b[7:6],expect.q[1:0],expect.q[7],expect.q[4]\n"))

    def test_lane_boundary(self):
        body = """input a 0000000
const low 0111111
const high 1000000
gate l EQ a low
gate h EQ a high
probe l h
"""
        p = self.check("--sites", "l,h", design=body)
        self.assertEqual(p.stdout, HEADER + "l,0,1,63\nl,1,127,0\nh,0,1,64\nh,1,127,0\n")
        suite = self.check("--compact", "--sites", "l,h", design=body)
        self.assertEqual(suite.stdout.splitlines()[1:], ["63,0111111,1,0", "64,1000000,0,1"])

    def test_constant_unknown_and_no_input(self):
        body = "const k 1\ngate y BUF k\nprobe y\n"
        p = self.check(design=body)
        self.assertEqual(p.stdout, HEADER + "y,0,1,0\ny,1,0,\n")
        self.assertEqual(self.check("--sites", "k", "--compact", design=body).stdout,
                         "time_ns,expect.y\n0,1\n")
        self.assertEqual(self.check("--sites", "k", design="const k 1").stdout,
                         HEADER + "k,0,1,0\nk,1,0,\n")
        p = self.check("--compact", "--stats", design=body.replace("k 1", "k x"))
        self.assertEqual(p.stdout, "time_ns,expect.y\n")
        self.assertIn("replay_cases=0", p.stderr)
        self.assertIn("no detectable faults", p.stderr)

    def test_budgets_and_no_partial_reports(self):
        for extra in [[], ["--compact"]]:
            good = self.check(*extra, "--stats")
            budget = int(dict(pair.split("=") for pair in good.stderr.split())["work"])
            same = self.check(*extra, "--max-work", str(budget))
            self.assertEqual(same.stdout, good.stdout)
            self.assertIn("max-work", self.check(*extra, "--max-work", str(budget - 1), code=2).stderr)
        body = "input a " + "0" * 26 + "\ngate y BUF a[0]\nprobe y\n"
        p = self.check("--compact", "--max-cases", str(2 ** 26), design=body, code=2)
        self.assertIn("128 MiB", p.stderr)
        p = self.check("--max-cases", "3", code=2)
        self.assertIn("assignment count", p.stderr)

    def test_bad_options_and_designs(self):
        for args in (["--sites"], ["--sites", ""], ["--sites", "a,a"],
                     ["--sites", "a", "--sites", "b"], ["--sites", "unknown"],
                     ["--inputs", "y"], ["--signals", "a,a"], ["--compact", "--compact"],
                     ["--compact", "--only-undetected"], ["--fail-on-undetected"] * 2,
                     ["--only-undetected"] * 2, ["--max-work", "0"], ["--max-work", "1"] * 2,
                     ["--quiet"] * 2, ["--clocked"], ["--vectors", "-"]):
            with self.subTest(args=args):
                self.check(*args, code=2)
        self.check(design="const k 1", code=2)
        self.check(design=PAIR + "clock tick 1\ndff q y tick init 0\n", code=2)
        self.check(design=PAIR.replace("AND a b", "AND a b after 1"), code=2)
        for end in ("at 1 a 1", "expect 1 y 1", "always 1 4 y 0", "respond change a 0 2 y 0", "until 1"):
            with self.subTest(end=end):
                self.check("--compact", design=PAIR + end, code=2)
                self.assertEqual(self.check(design=PAIR + end).stdout, HEADER + FIELDS)

    def test_hierarchical_replay_is_deterministic(self):
        top = ROOT / "examples/library_adder.ew"
        lib = ROOT / "examples/lib"
        libs = ["--library", lib / "word.ew", "--library", lib / "cell_or.ew"]
        opts = ["--compact", "--sites", "dut__bit0__partial,dut__s1,cout,result[3:0]", "--stats"]
        for mode in ([], ["--ternary"]):
            p = invoke("faults", top, *opts, *mode, *libs)
            self.assertEqual(p.returncode, 0, p.stderr)
            alternate = invoke("faults", top, *libs, *opts, *mode)
            self.assertEqual((p.stdout, p.stderr), (alternate.stdout, alternate.stderr))
            self.assertIn("faults=14 detected=14 undetected=0", p.stderr)
            replay = invoke("run", top, "--vectors", "-", "--quiet", *libs, stdin=p.stdout)
            self.assertEqual(replay.returncode, 0, replay.stderr)

    def test_example_library_and_image_overlays(self):
        body = "input a 0\nrom y a 0 0\nprobe y\n"
        self.assertEqual(self.check("--sites", "a", design=body).stdout,
                         HEADER + "a,0,0,\na,1,0,\n")
        with TemporaryDirectory() as folder:
            image = Path(folder) / "table.hex"
            image.write_text("0\n1\n")
            changed = self.check("--sites", "a", "--image", f"y={image}", design=body)
            self.assertEqual(changed.stdout, HEADER + "a,0,1,1\na,1,1,0\n")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
