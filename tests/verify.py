"""Check verification limits, sample phases, fault injection and replay."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/debounce.ew"
IMAGE = f"freeze={ROOT / 'examples/wrap.hex'}"
BASIC = "clock tick 5\ninput a 0\ndff q a tick init 0\nsampled q a 0\n"
MAX = (1 << 64) - 1


class Verify(unittest.TestCase):
    def run_cli(self, design=BASIC, *opts, status=0):
        p = subprocess.run([EXE, "verify", "-", "--stats", *opts], input=design,
                           text=True, capture_output=True, timeout=12)
        self.assertEqual(p.returncode, status, p.stderr)
        return p

    def test_debounce(self):
        net = EXAMPLE.read_text()
        good = self.run_cli(net)
        self.assertIn("result=verified depth=32 time_ns=315 states=32 transitions=64", good.stderr)
        self.assertEqual(good.stdout, "")
        short = self.run_cli(net, "--image", IMAGE, "--depth", "31")
        self.assertIn("result=bounded depth=31 time_ns=305", short.stderr)
        p = self.run_cli(net, "--image", IMAGE, status=1)
        self.assertIn("result=violation depth=32 time_ns=315 states=32 transitions=64", p.stderr)
        self.assertIn("sampling count[4:0], expected drop=0, got 1", p.stderr)
        rows = list(csv.reader(io.StringIO(p.stdout)))
        self.assertEqual(rows[:2], [["time_ns", "drive.button", "expect.count[4:0]"], ["0", "0", "00000"]])
        self.assertEqual(rows[2:], [[str(10*i-5), "1", f"{i%32:05b}"] for i in range(1, 33)])
        with tempfile.TemporaryDirectory() as tmp:
            vcd = Path(tmp) / "failure.vcd"
            run = subprocess.run([EXE, "run", EXAMPLE, "--image", IMAGE, "--vectors", "-",
                                  "--until", "315", "--stats", "--vcd", vcd],
                                 input=p.stdout, text=True, capture_output=True, timeout=12)
            self.assertEqual(run.returncode, 1, run.stderr)
            self.assertIn("at 315 ns, sampling count[4:0], expected drop=0, got 1", run.stderr)
            self.assertIn("checks=197 failures=1", run.stderr)
            self.assertTrue(run.stdout.endswith("305,1,11111,1,1\n315,1,00000,0,0\n"))
            self.assertIn("#315\n", vcd.read_text())

    def test_no_sample_rule_or_incompatible_netlists(self):
        for net in (BASIC.split("sampled")[0], BASIC + "at 1 a 1\n", BASIC + "expect 3 q 0\n",
                    BASIC + "known 3 8 a\n", BASIC + "respond rising q 0 1 a 1\n",
                    BASIC.replace("init 0", "init 0 after 2"), BASIC + "clock extra 3\n",
                    BASIC.replace("clock tick 5", "input tick 0")):
            with self.subTest(net=net):
                self.assertEqual(self.run_cli(net, status=2).stdout, "")
        for args in (["--target", "q=0"], ["--signals", "q"], ["--fixed", "--inputs", "a"],
                     ["--depth", "-1"], ["--max-states", "0"], ["--max-cases", "0"],
                     ["--max-transitions", "0"], ["--clocked"], ["--replay"], ["--stats"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(BASIC, *args, status=2).stdout, "")

    def test_unknown_guard_and_fixed_replay(self):
        net = BASIC.replace("a 0\n", "a x\n").replace("sampled q a x", "sampled q a ? when a")
        fixed = self.run_cli(net, "--fixed", status=1)
        self.assertIn("guard a is x", fixed.stderr)
        self.assertEqual(fixed.stdout, "time_ns,expect.q\n0,0\n5,x\n")
        p = self.run_cli(net, "--ternary", status=1)
        self.assertIn("transitions=3 ", p.stderr)
        self.assertIn("guard a is x", p.stderr)
        self.assertIn("rules=1 covered=1", p.stderr)
        self.assertTrue(p.stdout.endswith("5,x,x\n"))

    def test_coverage_across_paths_and_partial_batches(self):
        net = """clock tick 2
input a 0
gate b NOT a
dff q q tick init 0
sampled q b 0 when a
sampled q a 0 when b
probe a
"""
        p = self.run_cli(net)
        self.assertIn("result=verified depth=1", p.stderr)
        self.assertIn("rules=2 covered=2", p.stderr)
        p = self.run_cli(net, "--fixed", status=1)
        self.assertIn("result=uncovered", p.stderr)
        self.assertIn("no qualifying sample on q when a=1", p.stderr)
        self.assertIn("rules=2 covered=1", p.stderr)
        self.assertEqual(p.stdout, "")
        p = self.run_cli(net.replace("q a 0", "q a 1"), status=1)
        self.assertIn("transitions=1 ", p.stderr)
        self.assertIn("rules=2 covered=1", p.stderr)

    def test_first_failing_lane_precedes_source_order(self):
        net = """clock tick 1
input data 0000000
const last 1111111
const earlier 1000000
gate end_hit EQ data last
gate middle_hit EQ data earlier
dff q data tick init 0000000
sampled q end_hit 0
sampled q[2] middle_hit 0
"""
        p = self.run_cli(net, status=1)
        self.assertIn("transitions=65 ", p.stderr)
        self.assertIn("line 9: at 1 ns, sampling q[2]", p.stderr)
        self.assertTrue(p.stdout.endswith("1,1000000,0\n"))
        self.assertEqual(self.run_cli(net, "--max-transitions", "64", status=2).stdout, "")
        p = self.run_cli(net.replace("1000000", "1111111"), status=1)
        self.assertIn("transitions=128 ", p.stderr)
        self.assertIn("line 8: at 1 ns, sampling q[6:0]", p.stderr)

    def test_no_phantom_assignment_in_partial_batch(self):
        base = "clock tick 2\ninput data 000\ndff q data tick init 000\n"
        p = self.run_cli(base + "sample_known q data\n")
        self.assertIn("result=verified", p.stderr)
        self.assertIn("transitions=64 ", p.stderr)
        p = self.run_cli(base + "sampled q data ???\n", "--ternary")
        self.assertIn("transitions=729 ", p.stderr)

    def test_exercise_only_applicable_clock_polarity(self):
        net = """clock tick 7/3 first 11
input d 0
dff r d tick init 0
dff f d tick init 0 edge falling
sampled r tick 1
sampled f tick 0
"""
        self.assertIn("result=verified", self.run_cli(net).stderr)
        p = self.run_cli(net + "until 13\n", status=1)
        self.assertIn("result=uncovered depth=1 time_ns=11", p.stderr)
        self.assertIn("bounded", p.stderr)
        p = self.run_cli(net.replace("f tick 0", "f tick 1"), status=1)
        self.assertIn("depth=2 time_ns=14", p.stderr)

    def test_maximum_horizon(self):
        net = BASIC.replace("tick 5", f"tick 2 first {MAX}")
        p = self.run_cli(net, status=1)
        self.assertIn(f"time_ns={MAX} ", p.stderr)
        self.assertTrue(p.stdout.endswith(f"{MAX},1,1\n"))
        p = self.run_cli(net + f"until {MAX-1}\n", status=1)
        self.assertIn("result=uncovered depth=0 time_ns=0", p.stderr)

    def test_read_before_write_and_sample_only_transient(self):
        ram = """clock tick 1
input d 0
const on 1
const addr 0
ram word addr addr d on tick init x x
dff q word tick init x
sample_known q word
"""
        self.assertIn("expected word to be known, got x", self.run_cli(ram, status=1).stderr)
        transient = """clock tick 2
input d 0
dff launch d tick init 0
gate skew XOR d launch
dff seen skew tick init 0
sampled seen skew 0
"""
        p = self.run_cli(transient, status=1)
        self.assertIn("at 2 ns, sampling seen, expected skew=0, got 1", p.stderr)
        self.assertTrue(p.stdout.endswith("2,1,1\n"))

    def test_violation_preempts_uncovered(self):
        p = self.run_cli(BASIC + "sampled q a 1 when q\n", "--quiet", status=1)
        self.assertEqual(p.stdout, "")
        self.assertIn("result=violation", p.stderr)
        self.assertIn("rules=2 covered=1", p.stderr)

    def test_coverage_can_require_two_paths(self):
        design = ROOT / "examples/one_shot.ew"
        p = self.run_cli(design.read_text())
        self.assertIn("result=verified", p.stderr)
        self.assertIn("rules=2 covered=2", p.stderr)
        for bit in "01":
            run = subprocess.run([EXE, "run", design, "--vectors", "-", "--until", "15",
                                  "--quiet", "--stats"], input=f"time_ns,choice\n5,{bit}\n",
                                 text=True, capture_output=True, timeout=10)
            self.assertEqual(run.returncode, 1, run.stderr)
            self.assertIn("checks=2 failures=1", run.stderr)
            self.assertIn("no qualifying sample", run.stderr)

    def test_library_and_input_only_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "cells.ew"
            lib.write_text("module saved d c -> o\ndff o d c init 0\nend\n")
            net = BASIC.replace("dff q a tick init 0", "use part saved a tick -> q\nprobe a")
            p = self.run_cli(net, "--library", str(lib), status=1)
            self.assertTrue(p.stdout.endswith("5,1,1\n"))


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
