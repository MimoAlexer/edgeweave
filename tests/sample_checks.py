"""Register-edge checks through all simulator entry points."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = (1 << 64) - 1
BASE = """clock tick 2
input a 10
input g 1
dff q a tick init 00
until 6
"""


class SampleRules(unittest.TestCase):
    def cli(self, design, *opts, command="run", status=0):
        p = subprocess.run([EXE, command, "-", *opts], text=True, input=design,
                           capture_output=True, timeout=15)
        self.assertEqual(p.returncode, status, p.stderr)
        return p

    def test_word_anchor_and_forward_references(self):
        circuit = """sampled q a ?0 when g
sample_known q[1] q[0] when g
sampled q[1:0] a[1] 1
""" + BASE
        self.assertIn("3 sample rules", self.cli(circuit, command="check").stdout)
        p = self.cli(circuit, "--quiet", "--stats")
        self.assertIn("checks=6 failures=0", p.stderr)
        self.assertEqual(p.stdout, "")

    def test_per_rule_and_edge(self):
        p = self.cli(BASE + "sampled q q 10\nsampled q a 00\n", "--stats", status=1)
        self.assertIn("checks=4 failures=3", p.stderr)
        self.assertIn("line 6: at 2 ns, sampling q[1:0], expected q[1:0]=10, got 00", p.stderr)
        self.assertIn("line 7: at 6 ns, sampling q[1:0], expected a[1:0]=00, got 10", p.stderr)
        self.assertEqual(self.cli(BASE).stdout, p.stdout)

    def test_malformed(self):
        for spec in ("sampled", "sample_known", "sampled q a", "sample_known q a 10",
                     "sampled q a 1", "sampled q a z?", "sampled q a ?? if g",
                     "sample_known q a when", "sampled q a 10 when g extra",
                     "sampled q a 10 when a", "sampled q a 10 when bad", "sample_known g q",
                     "sampled tick a 10", "sampled q[2] a 10", "sample_known q bad",
                     "sampled q a[4] 0", "sample_known missing a", "sampled q g 1 when a[9]"):
            for cmd in ("check", "run"):
                with self.subTest(spec=spec, cmd=cmd):
                    p = self.cli(BASE + spec + "\n", command=cmd, status=2)
                    self.assertIn("line 6", p.stderr)
                    self.assertEqual(p.stdout, "")

    def test_guard_and_no_edge(self):
        design = BASE + "sample_known q a when g\n"
        m = self.cli(design, "--until", "1", "--max-slots", "1", "--stats", status=1)
        self.assertIn("at 1 ns, no qualifying sample on q[1:0] when g=1", m.stderr)
        self.assertIn("slots=1 ", m.stderr)
        self.assertIn("checks=1 failures=1", m.stderr)
        x = self.cli(design + "at 2 g x\nat 6 g 0\n", "--stats", status=1)
        self.assertIn("at 2 ns, sampling q[1:0], guard g is x", x.stderr)
        self.assertIn("checks=1 failures=1", x.stderr)
        self.assertNotIn("no qualifying", x.stderr)
        t0 = self.cli("input c 0\ndff q c c init x\nat 0 c 1\nsample_known q c\n",
                      "--stats", status=1)
        self.assertIn("at 0 ns, no qualifying sample on q", t0.stderr)

    def test_horizon_at_uint64_limit(self):
        circuit = f"""input c 0
dff q c c init x
at {MAX} c 1
sampled q q x
sampled q c 1
expect {MAX} q 1
"""
        p = self.cli(circuit, "--stats", "--max-slots", "2")
        self.assertIn("checks=3 failures=0", p.stderr)
        self.assertIn(f"until_ns={MAX} slots=2 ", p.stderr)

    def test_source_order_across_simultaneous_clocks(self):
        p = self.cli("""clock slow 5
clock fast 3 first 5
dff a slow slow init 0
dff b fast fast init 1
sampled b b 0
sampled a a 1
sampled b slow 0
until 5
""", status=1)
        lines = [line for line in p.stderr.splitlines() if "sampling " in line]
        self.assertEqual([line.split(":line ")[1].split(":")[0] for line in lines], ["5", "6", "7"])

    def test_diagnostic_cap_and_hidden_values(self):
        text = (ROOT / "examples/hidden.ew").read_text()
        fails = self.cli(text + "sampled seen skew 0\n", "--stats", status=1)
        self.assertIn("checks=9 failures=3", fails.stderr)
        self.assertEqual(fails.stdout, self.cli(text).stdout)
        p = self.cli(BASE + "sampled q a 11\n", "--until", "402", "--stats", status=1)
        self.assertEqual(p.stderr.count("sampling q[1:0],"), 20)
        self.assertIn("checks=101 failures=101", p.stderr)

    def test_ram_read_before_write(self):
        text = """clock tick 5
const addr 0
const en 1
input data 11
ram word addr addr data en tick init 00 xx
dff got word tick init xx
sampled got word 00
expect 5 word 11
expect 5 got 00
until 5
"""
        self.assertIn("checks=5 failures=0", self.cli(text, "--stats").stderr)
        self.cli(text.replace("sampled got", "sampled word"), command="check", status=2)

    def test_module_and_delayed_arrival(self):
        text = """module cell data clk -> out
dff stage data clk init 0 after 4
dff out stage clk init 0
end
input d 1
clock tick 2
input active 0
use dut cell d tick -> y
at 6 active 1
sampled dut__stage dut__stage 1 when active
sampled y y 0
expect 6 y 1
until 6
"""
        self.assertIn("checks=4 failures=0", self.cli(text, "--stats").stderr)

    def test_sweep_and_audits(self):
        net = BASE + "at 3 a 11\nsampled q a 10\n"
        report = self.cli(net, "--delay", "tick.first=1:7", "--signals", "g",
                          command="sweep", status=1)
        rows = list(csv.DictReader(io.StringIO(report.stdout)))
        self.assertEqual([(r["checks"], r["failures"]) for r in rows],
                         [("2", "1"), ("2", "1")] + [("1", "1")] * 5)
        for cmd, opts in (("capture", ["--register", "q"]), ("margins", ["--signals", "q"])):
            p = self.cli(net, *opts, "--stats", command=cmd, status=1)
            self.assertIn("sampling q[1:0], expected a[1:0]=10, got 11", p.stderr)
            self.assertIn("checks=2 failures=1", p.stderr)

    def test_parallel_scenarios(self):
        net = BASE + "sample_known q a when g\n"
        with tempfile.TemporaryDirectory() as folder:
            design = Path(folder) / "circuit.ew"
            design.write_text(net)
            paths = [Path(folder) / f"scenario {i}.csv" for i in range(4)]
            for path, cell in zip(paths, ["11,1", "0x,1", "00,0", "11,1"]):
                path.write_text(f"time_ns,a,g\n0,{cell}\n")
            results = []
            for jobs in [1, 4]:
                p = subprocess.run([EXE, "suite", design, *paths, "--jobs", str(jobs)],
                                   text=True, capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 1, p.stderr)
                results.append((p.stdout, p.stderr))
            self.assertEqual(*results)
            rows = list(csv.DictReader(io.StringIO(p.stdout)))
            self.assertEqual([r["status"] for r in rows], ["pass", "fail", "fail", "pass"])
            self.assertEqual([r["failures"] for r in rows], ["0", "2", "1", "0"])

    def test_transaction(self):
        design = (ROOT / "examples/transaction.ew").read_text()
        self.assertIn("checks=7 failures=0", self.cli(design, "--stats").stderr)
        hidden = self.cli(design, "--register", "word", "--only-hidden", command="capture")
        self.assertIn("5,sample,1,0,1,10,00\n", hidden.stdout)
        mutant = design.replace("at 5 payload 10", "at 5 payload 1x")
        failure = self.cli(mutant, "--stats", status=1)
        self.assertIn("sampling word[1:0], expected payload[1:0] to be known, got 1x", failure.stderr)
        self.assertIn("checks=7 failures=1", failure.stderr)
        late = self.cli(design, "--delay", "arrived=3", "--stats", status=1)
        self.assertIn("at 6 ns, take must stay 0", late.stderr)
        self.assertIn("at 15 ns, sampling word[1:0], expected payload[1:0] to be known, got xx", late.stderr)
        self.assertIn("checks=6 failures=4", late.stderr)

    def test_idle_looking_transfers(self):
        design = (ROOT / "examples/transaction.ew").read_text()
        axes = ["--delay", "tick.first=4:6", "--delay", "arrived=1:3"]
        report = self.cli(design, *axes, "--signals", "take", "--from", "3", command="sweep", status=1)
        rows = list(csv.DictReader(io.StringIO(report.stdout)))
        self.assertEqual([r["case"] for r in rows if r["status"] == "pass"], ["4"])
        idle = [r for r in rows if r["changes"] == "0"]
        self.assertEqual([r["case"] for r in idle], ["0", "4", "8"])
        self.assertTrue(all(r["low_samples"] == "23" for r in idle))
        for case, value in ((0, "xx"), (4, "10"), (8, "xx")):
            p = self.cli(design, "--register", "word", "--only-hidden", *axes, "--case", str(case),
                         command="capture", status=int(case != 4))
            self.assertIn(f",sample,1,0,1,{value},00", p.stdout)

    def test_search_refuses_stimulus(self):
        p = self.cli(BASE + "sampled q a 10\n", "--target", "a=10", command="reach", status=2)
        self.assertIn("without timed drives or checks", p.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
