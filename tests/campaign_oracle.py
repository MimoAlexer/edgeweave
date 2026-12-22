"""Differential single-bit campaigns against independently replayed run traces."""

import csv
import io
from pathlib import Path
import random
import re
import subprocess
import sys
import unittest


HEADER = ("injection_ns,bit,first_diff_ns,latency_ns,first_known_ns,intervals,"
          "diff_samples,last_diff_ns,different_at_end,unknown_flip,late,failures").split(",")


def pipeline(seed):
    rng = random.Random(6400 + seed)
    lines = ["clock tick 3/2 first 2", "clock slow 5/4 first 4",
             "input data 010", "input en 1", "input rst 0",
             "gate pair CAT head r", "gate merged CAT q[2] pair",
             "gate bus XOR data merged", "gate filtered BUF bus after 4/2 inertial",
             "gate sent BUF bus after 1/5 transport",
             "dff q sent tick init 10x enable en reset rst 000 after 5",
             "dff r filtered[1] slow init 1 edge falling enable en after 8",
             "dff head q[0] tick init 0 edge falling",
             "probe q r head filtered sent"]
    for t in range(1, 31):
        if t % 3 != 0:
            lines.append(f"at {t} data {''.join(rng.choices('0011x', k=3))}")
        if t % 5 == 2:
            lines.append(f"at {t} en {rng.choice('0011x')}")
            lines.append(f"at {t} rst {rng.choice('0001x')}")
    return "\n".join(lines) + "\n"


RAM = """clock clk 2/3 first 2
input read 0
input write 1
input data 11
input en 1
ram bank read write data en clk init 00 1x after 3/1 transport
dff held bank clk init 10 edge falling after 4
gate changed XOR held bank
at 2 read 1
at 3 en 0
at 4 read 0
at 6 read x
at 8 read 1
at 11 write 0
at 12 data 01
at 12 en x
at 13 read 0
at 15 en 0
at 17 read 1
at 18 read 0
at 22 read 1
at 23 read 0
probe bank held changed
"""

MASKED = """clock tick 3
const zero 0
input value x
dff q q tick init 0
gate visible MUX q zero value
at 3 value 0
at 6 value 1
at 7 value 0
at 10 value x
at 12 value 1
at 16 value 0
probe visible
expect 0 visible 0
expect 6 visible 0
expect 10 visible 0
always 12 15 visible 0
"""


def dense(text, until):
    reader = csv.reader(io.StringIO(text), strict=True)
    next(reader)
    frames = {int(row[0]): "".join(row[1:]) for row in reader}
    current = frames[0]
    samples = []
    for t in range(until + 1):
        current = frames.get(t, current)
        samples.append(current)
    return samples


def measure(clean, trial, t, bit, delay, stats):
    changed = [a != b for a, b in zip(clean, trial)]
    times = [i for i, flag in enumerate(changed) if flag]
    known = [i for i in times if any(a + b in ("01", "10")
                                     for a, b in zip(clean[i], trial[i]))]
    intervals = sum(i == 0 or not changed[i - 1] for i in times)
    horizon = len(clean) - 1
    return list(map(str, [t, bit, times[0] if times else "", times[0] - t if times else "",
                          known[0] if known else "", intervals, len(times), times[-1] if times else "",
                          int(changed[-1]), stats["unknown_flips"], int(delay > horizon - t),
                          stats["failures"]]))


class Campaign(unittest.TestCase):
    def invoke(self, net, command, *flags, code=0):
        p = subprocess.run([EXE, command, "-", *flags], input=net,
                           text=True, capture_output=True, timeout=12)
        if code is None:
            self.assertIn(p.returncode, (0, 1), p.stderr)
        else:
            self.assertEqual(p.returncode, code, f"{command} {flags}\n{p.stderr}")
        return p

    def check_report(self, net, flags, expected):
        p = self.invoke(net, "campaign", *flags)
        actual = list(csv.reader(io.StringIO(p.stdout), strict=True))
        self.assertEqual(actual[0], HEADER)
        self.assertEqual(len(actual), len(expected))
        for got, want in zip(actual[1:], expected[1:]):
            self.assertEqual(got, want, f"injection {want[:2]} with {flags}")

    def compare(self, net, times, until, delays, bits=None, signals=None):
        metadata = self.invoke(net, "check", "--storage")
        storage = [row["bit"] for row in csv.DictReader(io.StringIO(metadata.stdout))]
        self.assertEqual(set(storage), set(delays))
        selected = [name for name in storage if bits is None or name in bits]
        flags = ["--until", str(until)]
        if signals:
            flags += ["--signals", signals]
        clean = dense(self.invoke(net, "run", *flags).stdout, until)
        start, stop, *stride = map(int, times.split(":"))
        expected = [HEADER]
        for t in range(start, stop + 1, stride[0] if stride else 1):
            for bit in selected:
                result = self.invoke(net, "run", *flags, "--stats", "--flip", f"{t}:{bit}", code=None)
                stats = dict(re.findall(r"\b(unknown_flips|failures)=(\d+)\b", result.stderr))
                self.assertEqual(result.returncode, int(int(stats["failures"]) > 0))
                trial = dense(result.stdout, until)
                self.assertEqual(clean[:t], trial[:t])
                expected.append(measure(clean, trial, t, bit, delays[bit], stats))
        opts = ["--times", times, *flags]
        if bits is not None:
            opts += ["--bits", ",".join(bits)]
        self.check_report(net, opts, expected)
        return expected

    def test_asymmetric_pipeline_and_order(self):
        delays = {"q[2]": 5, "q[1]": 5, "q[0]": 5, "r": 8, "head": 0}
        for seed in (19, 42):
            with self.subTest(seed=seed):
                self.compare(pipeline(seed), "0:30:3", 30, delays)
        self.compare(pipeline(19), "1:24:4", 26, delays, ("head", "q[1]", "r"),
                     "sent[2],filtered[1:0],bus")

    def test_memory_cells_and_reads(self):
        # Read propagation latency does not delay the physical RAM flip.
        delays = {"bank@0[1]": 0, "bank@0[0]": 0, "bank@1[1]": 0, "bank@1[0]": 0,
                  "held[1]": 4, "held[0]": 4}
        self.compare(RAM, "0:25:5", 25, delays)
        self.compare(RAM, "1:25:4", 25, delays, ("bank@1[1]", "bank@0[0]"), "bank,changed[0]")

    def test_masked_gaps_and_check_failures(self):
        table = self.compare(MASKED, "0:16", 16, {"q": 0})
        # Literal differences at 0..2, 6, and 10..15. The initial 0 vs x
        # counts as a difference but the first known opposite is at 6.
        self.assertEqual(table[1], "0,q,0,0,6,3,10,15,0,0,0,4".split(","))
        self.assertEqual(table[-1], "16,q,,,,0,0,,0,0,0,0".split(","))
        broken = MASKED.replace("expect 0 visible 0", "expect 0 visible 1")
        result = self.invoke(broken, "campaign", "--times", "1:3", "--until", "16", code=1)
        self.assertEqual(result.stdout, "")

    def test_latency_at_horizon_and_unknown_storage(self):
        net = """clock tick 5
const off 0
dff q q tick init x enable off after 4
dff r r tick init 0 enable off after 4
probe q r
"""
        table = self.compare(net, "4:9", 9, {"q": 4, "r": 4})
        self.assertIn("5,r,9,4,9,1,1,9,1,0,0,0".split(","), table)
        self.assertIn("6,q,,,,0,0,,0,1,1,0".split(","), table)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/campaign_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
