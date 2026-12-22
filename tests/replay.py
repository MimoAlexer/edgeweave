"""Differential delay-case replay against independently parameterized designs."""

import csv
import io
import itertools
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


PIPELINE = """clock tick {period}
input d 0000
gate delayed NOT d after {inertial}
dff word delayed tick init 0110 after {transport}
gate folded XOR word d
gate match EQ word delayed
at 8 d 1010
at 10 d 1111
at 11 d 0x01
at 14 d 0011
at 18 d 0100
at 23 d 1000
probe {probes}
expect 0 word 0110
expect 7 word 1111
known 18 26 match
until 27
"""
BASE = PIPELINE.format(period=4, inertial=1, transport=7, probes="d")
AXES = ["--delay", "word=0:5:2", "--delay", "tick=2:6:3", "--delay", "delayed=0:6:3"]
PROBES = "word tick folded[2:1] delayed[3] delayed[1:0]"


def slices(probes, split=None):
    # The middle lane is deliberately excluded from every override.
    if split is None:
        gates = """gate lane NOT data after 5
dff held lane clk init 10110 after 6"""
    else:
        high, low, arrival = split
        gates = f"""gate hi NOT data[4:3] after {high}
gate mid NOT data[2] after 5
gate lo NOT data[1:0] after {low}
gate upper CAT hi mid
gate lane CAT upper lo
dff qhi hi clk init 10 after {arrival}
dff qmid mid clk init 1 after 6
dff qlo lo clk init 10 after 0
gate qprefix CAT qhi qmid
gate held CAT qprefix qlo"""
    return f"""clock clk 3
input data 01010
{gates}
gate visible XOR lane held
at 2 data 11001
at 5 data 00000
at 9 data 01101
at 10 data 10010
at 12 data 11110
at 18 data 00111
at 24 data 01010
probe {probes}
expect 0 held 10110
known 16 31 held
until 35
"""


class Replay(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="edgeweave case replay ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_design(self, net, file, *opts):
        result = subprocess.run([EXE, "run", "-", *opts, "--vcd", file, "--stats"], input=net,
                                capture_output=True, text=True, timeout=12)
        self.assertIn(result.returncode, (0, 1), f"{opts!r}\n{result.stderr}")
        stats = dict(re.findall(r"\b([a-z_]+)=(\d+)\b", result.stderr))
        self.assertEqual(result.returncode, int(int(stats["failures"]) != 0))
        stamps = re.findall(r"^#(\d+)$", file.read_text(encoding="ascii"), re.MULTILINE)
        self.assertEqual(stamps[-1], stats["until_ns"])
        return result, [stats[k] for k in ("until_ns", "checks", "failures")]

    def verify(self, original, explicit, flags, *, common=(), inspect=False):
        baseline, replay = self.root / "explicit trace.vcd", self.root / "case trace.vcd"
        expected, stats = self.run_design(explicit, baseline, *common)
        actual, case_stats = self.run_design(original, replay, *common, *flags)
        self.assertEqual(actual.returncode, expected.returncode)
        self.assertEqual(case_stats, stats)
        self.assertEqual(actual.stdout, "" if "--quiet" in flags else expected.stdout)
        self.assertEqual(replay.read_bytes(), baseline.read_bytes())
        if inspect:
            # Read the generated VCD through the independent trace tools.
            result = subprocess.run([EXE, "compare", "-", replay, "--until", stats[0]],
                                    input=expected.stdout, capture_output=True, text=True, timeout=12)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            reports = []
            for path in [baseline, replay]:
                report = subprocess.run([EXE, "activity", path, "--stats"], text=True,
                                        capture_output=True, timeout=12)
                self.assertEqual(report.returncode, 0, report.stderr)
                reports.append((report.stdout, report.stderr))
            self.assertEqual(reports[0], reports[1])
        return expected.returncode, next(csv.reader(io.StringIO(expected.stdout)))

    def test_mixed_radix_case_order_and_hidden_probes(self):
        outcomes = set()
        for i, (transport, period, inertial) in enumerate(itertools.product((0, 2, 4), (2, 5), (0, 3, 6))):
            with self.subTest(case=i):
                explicit = PIPELINE.format(period=period, transport=transport, inertial=inertial,
                                           probes=PROBES)
                flags = [*AXES, "--case", str(i), "--signals", PROBES.replace(" ", ",")]
                code, header = self.verify(BASE, explicit, flags, common=("--until", "29"),
                                           inspect=i in (0, 8, 17))
                outcomes.add(code)
                self.assertEqual(header, ["time_ns", "word[3:0]", "tick", "folded[2:1]",
                                          "delayed[3]", "delayed[1:0]"])
        self.assertEqual(outcomes, {0, 1})

    def test_disjoint_delay_slices(self):
        probes = "held[4:3] held[1:0] lane visible"
        axes = ["--delay", "lane[4:3]=0:2:2", "--delay", "lane[1:0]=1:4:3",
                "--delay", "held[4:3]=1:4:3", "--delay", "held[1:0]=0"]
        for i, values in enumerate(itertools.product((0, 2), (1, 4), (1, 4))):
            with self.subTest(case=i):
                flags = [*axes, "--case", str(i), "--signals", probes.replace(" ", ",")]
                _, header = self.verify(slices("data"), slices(probes, values), flags, inspect=i == 3)
                self.assertEqual(header, ["time_ns", "held[4:3]", "held[1:0]", "lane[4:0]", "visible[4:0]"])

    def test_fixed_delays_and_independent_probe_selection(self):
        fixed = ["--delay", "delayed=0", "--delay", "word=1", "--delay", "tick=3"]
        explicit = PIPELINE.format(period=3, transport=1, inertial=0, probes="d")
        self.verify(BASE, explicit, fixed)
        self.verify(BASE, BASE.replace("probe d\n", "probe match word\n"),
                    ["--signals", "match,word"], inspect=True)
        self.verify(BASE, explicit.replace("probe d\n", "probe match word\n"),
                    [*fixed, "--signals", "match,word", "--quiet"], inspect=True)

    def test_fixed_memory_delays(self):
        design = """clock clk 2
input addr 00
input we 1
rom payload addr 11 10 01 00 after {rom}
ram cell addr addr payload we clk init 00 01 10 11 after {ram}
at 3 addr 10
at 8 addr 01
at 15 addr 00
at 19 we 0
at 20 addr 10
probe {probes}
until 26
"""
        original = design.format(rom=4, ram=7, probes="addr")
        explicit = design.format(rom=1, ram=2, probes="cell payload clk")
        self.verify(original, explicit, ["--delay", "cell=2", "--delay", "payload=1",
                                         "--signals", "cell,payload,clk"], inspect=True)

    def test_invalid_selection(self):
        for flags in [AXES, [*AXES, "--case", "18"], [*AXES, "--case", "-1"],
                      ["--delay", "tick=0"], ["--signals", "word[2],word[3:1]"],
                      ["--signals", "missing"]]:
            with self.subTest(flags=flags):
                result = subprocess.run([EXE, "run", "-", *flags], input=BASE, capture_output=True,
                                        text=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.strip())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/replay.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
