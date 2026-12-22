"""Scenario isolation, parallel ordering and per-run accounting for 'suite'."""

import csv
import io
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest


DESIGN = """clock tick 2
input addr 0
input data[1:0] 00
input we 0
ram q addr addr data we tick init 10 01
dff head q tick init 11
dff tail head tick init 00
gate valid EQ head head
always 0 0 q 10
known 0 2 tail
respond rising tick 0 0 valid 1
probe q head tail valid
"""
FIELDS = ["until_ns", "slots", "gate_evals", "captures", "ram_samples",
          "triggers", "checks", "failures"]
HEADER = ["index", "scenario", "status", *FIELDS]
STATUSES = ["pass", "fail", "error"]
SHORT = './short, "quoted".csv'
LONG = "long scenario.csv"
BAD_BIT = "wrong bit.csv"
TEMPORAL = "temporal.csv"
INVALID = "bad shape.csv"


def scenario(seed, cycles, mismatch=False):
    """Derive every expected pin from a fresh two-cell memory and pipeline."""
    rng = random.Random(seed)
    memory = [2, 1]
    head, tail = 3, 0
    lines = ["time_ns,addr,data,we,q,head,tail,valid", "0,0,00,0,10,11,00,1"]
    for i in range(cycles):
        addr = 0 if not i else rng.randrange(2)
        data = 3 if not i else rng.randrange(4)
        we = 1 if not i else rng.randrange(2)
        head, tail = memory[addr], head
        if we:
            memory[addr] = data
        q = memory[addr] ^ int(mismatch and i == cycles - 1)
        lines.append(f"{4*i+2},{addr},{data:02b},{we},{q:02b},{head:02b},{tail:02b},1")
    return "\n".join(lines) + "\n"


def counters(stderr):
    return {key: int(value) for key, value in re.findall(r"\b([a-z_]+)=(\d+)\b", stderr)}


class Suite(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="edgeweave suite ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.design = self.root / "pipeline.ew"
        self.design.write_text(DESIGN, encoding="ascii")
        self.scenarios = {
            SHORT: scenario(10, 1),
            LONG: scenario(20, 7),
            BAD_BIT: scenario(30, 1, mismatch=True),
            TEMPORAL: ("time_ns,addr,data,we,q,head,tail,valid\n"
                       "0,0,00,0,10,11,00,1\n"
                       "2,0,xx,1,xx,10,11,1\n"
                       "6,0,00,0,xx,xx,10,x\n"),
            INVALID: "time_ns,addr,data\n2,0,1\n",
        }
        for name, text in self.scenarios.items():
            (self.root / name).write_text(text, encoding="ascii")

    def invoke(self, command, *args):
        return subprocess.run([EXE, command, self.design, *args], cwd=self.root,
                              capture_output=True, text=True, timeout=20)

    def reference(self, files, options):
        expected = [HEADER]
        summary = dict(scenarios=len(files), passed=0, failed=0, errors=0, checks=0, failures=0)
        exit_code = 0
        for i, name in enumerate(files, 1):
            run = self.invoke("run", "--vectors", name, *options, "--quiet", "--stats")
            self.assertIn(run.returncode, (0, 1, 2), run.stderr)
            exit_code = max(exit_code, run.returncode)
            summary[("passed", "failed", "errors")[run.returncode]] += 1
            values = [""] * len(FIELDS)
            if run.returncode != 2:
                stats = counters(run.stderr)
                values = [str(stats[k]) for k in FIELDS]
                summary["checks"] += stats["checks"]
                summary["failures"] += stats["failures"]
            expected.append([str(i), name, STATUSES[run.returncode], *values])
        return exit_code, expected, summary

    def verify(self, files, statuses, options=(), jobs=(None, 1, 4, 32)):
        code, expected, summary = self.reference(files, options)
        self.assertEqual([r[2] for r in expected[1:]], statuses)
        diagnostic = None
        for count in jobs:
            with self.subTest(jobs=count):
                flags = [] if count is None else ["--jobs", str(count)]
                result = self.invoke("suite", *files, *options, *flags)
                self.assertEqual(result.returncode, code, result.stderr)
                rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
                self.assertEqual(rows, expected)
                if diagnostic is None:
                    diagnostic = result.stderr
                self.assertEqual(result.stderr, diagnostic)
                if code:
                    self.assertTrue(result.stderr.strip())

        quiet = self.invoke("suite", *files, *options, "--jobs", "3", "--quiet", "--stats")
        self.assertEqual(quiet.returncode, code, quiet.stderr)
        self.assertEqual(quiet.stdout, "")
        stats = counters(quiet.stderr)
        self.assertEqual({k: stats.get(k) for k in summary}, summary)

    def test_fresh_state_and_repeated_scenarios(self):
        absolute = str(self.root / LONG)
        files = [LONG, SHORT, absolute, SHORT, LONG]
        self.verify(files, ["pass"] * len(files))
        result = self.invoke("suite", *files, "--jobs", "2", "--stats")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        for row, n in zip(rows, [7, 1, 7, 1, 7]):
            self.assertEqual(int(row["until_ns"]), 4 * n - 2)
            self.assertEqual(int(row["triggers"]), n)
            # Each vector row checks seven bits. Every rise adds one response,
            # and the two windows each count exactly once.
            self.assertEqual(int(row["checks"]), (n + 1) * 7 + n + 2)
            self.assertEqual(row["failures"], "0")

    def test_point_and_temporal_failures(self):
        # The temporal scenario's point checks all pass. At t=6 valid is x,
        # so only the last triggered response fails.
        self.verify([TEMPORAL, LONG, BAD_BIT, SHORT], ["fail", "pass", "fail", "pass"])
        for name in (TEMPORAL, BAD_BIT):
            result = self.invoke("run", "--vectors", name, "--stats", "--quiet")
            self.assertEqual(counters(result.stderr)["failures"], 1)

    def test_errors_do_not_abort_later_runs(self):
        files = [INVALID, TEMPORAL, LONG, "missing.csv", SHORT, BAD_BIT, LONG]
        statuses = ["error", "fail", "pass", "error", "pass", "fail", "pass"]
        self.verify(files * 3, statuses * 3, jobs=(None, 1, 7, 7, 32))

    def test_slot_limit_and_horizon_are_per_scenario(self):
        files = [LONG, BAD_BIT, SHORT, TEMPORAL, SHORT]
        statuses = ["error", "fail", "pass", "error", "pass"]
        self.verify(files, statuses, ("--max-slots", "2"), jobs=(1, 3))
        self.verify(files, statuses, ("--until", "2"), jobs=(1, 3))
        self.verify([SHORT, LONG], ["pass", "pass"], ("--until", "30"), jobs=(1, 2))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/suite.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
