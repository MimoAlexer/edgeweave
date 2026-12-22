"""Check pairwise diagnosis schedules by exhaustively testing timestamp subsets."""

import csv
import io
import itertools
from pathlib import Path
import random
import re
import subprocess
import sys
import unittest


def frames(csv_text, end):
    rows = csv.reader(io.StringIO(csv_text), strict=True)
    names = next(rows)[1:]
    changes = {int(t): values for t, *values in rows}
    samples = []
    for t in range(end + 1):
        if t in changes:
            current = changes[t]
        samples.append(current)
    return names, samples


def separations(traces):
    # Compare all pairs directly. An x cannot establish either equality
    # or inequality, so these observations do not form equivalence classes.
    for left, right in itertools.combinations(traces, 2):
        yield {t for t, (a, b) in enumerate(zip(left, right))
               if any(x + y in ("01", "10") for x, y in zip("".join(a), "".join(b)))}


def optimum(sets, end):
    return min(len(choice)
               for size in range(end + 2)
               for choice in itertools.combinations(range(end + 1), size)
               if all(not s or not s.isdisjoint(choice) for s in sets))


def coded(rows):
    # Each five-character row gives the clean response followed by the
    # single-flip responses of q[0] through q[3] at this observation time.
    lines = ["input idle 0", "input code 00000", "dff q q idle init 0000"]
    previous = "code[0]"
    for i in range(4):
        lines.append(f"gate y{i} MUX q[{i}] {previous} code[{i + 1}]")
        previous = f"y{i}"
    lines.append("probe y3")
    lines.extend(f"at {t} code {bits[::-1]}" for t, bits in enumerate(rows))
    return "\n".join(lines) + "\n"


class Distinguish(unittest.TestCase):
    def call(self, net, command, *opts, status=0):
        p = subprocess.run([EXE, command, "-", *opts], input=net, text=True,
                           capture_output=True, timeout=12)
        self.assertEqual(p.returncode, status, f"{command} {opts}\n{p.stderr}")
        return p

    def check_plan(self, net, args, header, baseline, pairs, cases, scope=None):
        count = optimum(pairs, len(baseline) - 1)
        missing = pairs.count(set())
        for require in (False, True):
            flags = ["--pair-scope", scope] if scope else []
            if require:
                flags.append("--require-unique")
            p = self.call(net, "campaign", *args, "--distinguish", "--stats", *flags,
                          status=int(require and missing > 0))
            stats = dict(re.findall(r"\b([a-z_]+)=(\d+)\b", p.stderr))
            for key, expected in (("cases", cases), ("pairs", len(pairs)),
                                  ("separable_pairs", len(pairs) - missing),
                                  ("unresolved_pairs", missing), ("samples", count)):
                self.assertEqual(stats.get(key), str(expected), p.stderr)
            table = list(csv.reader(io.StringIO(p.stdout), strict=True))
            self.assertEqual(table[0], ["time_ns", *("expect." + name for name in header)])
            selected = [int(row[0]) for row in table[1:]]
            self.assertEqual(selected, sorted(set(selected)))
            self.assertEqual(len(selected), count)
            for t, row in zip(selected, table[1:]):
                self.assertTrue(0 <= t < len(baseline))
                self.assertEqual(row, [str(t), *baseline[t]])
            for times in pairs:
                if times:
                    self.assertFalse(times.isdisjoint(selected), f"lost pair visible at {times}")
        return count, missing

    def observations(self, net, bits, times, end, signals=None):
        opts = ["--until", str(end)]
        if signals:
            opts += ["--signals", signals]
        header, clean = frames(self.call(net, "run", *opts).stdout, end)
        traces = [clean]
        for t in times:
            for bit in bits:
                p = self.call(net, "run", *opts, "--flip", f"{t}:{bit}")
                names, trial = frames(p.stdout, end)
                self.assertEqual(names, header)
                self.assertEqual(trial[:t], clean[:t])
                traces.append(trial)
        schedule = f"{times[0]}:{times[-1]}:{times.step}"
        return ["--times", schedule, *opts], header, traces

    def experiment(self, net, bits, times, end, signals=None):
        args, header, traces = self.observations(net, bits, times, end, signals)
        return self.check_plan(net, args, header, traces[0], list(separations(traces)), len(traces))

    def test_pair_scopes(self):
        # Flipping either bit at the same instant produces identical parity.
        # Two distinct injection times can be told apart only in between.
        net = "input idle 0\ndff q q idle init 00\ngate parity XOR q[1] q[0]\nprobe parity\n"
        bits, times = ["q[0]", "q[1]"], range(1, 6, 2)
        args, header, traces = self.observations(net, bits, times, 7)
        labels = [None, *itertools.product(times, bits)]
        comparisons = list(zip(itertools.combinations(labels, 2), separations(traces)))
        scopes = {
            "bit": lambda a, b: a[1] != b[1],
            "time": lambda a, b: a[0] != b[0],
            "known-bit": lambda a, b: a[1] == b[1],
            "known-time": lambda a, b: a[0] == b[0],
            "all": lambda a, b: True,
        }
        for scope, selected in scopes.items():
            with self.subTest(scope=scope):
                pairs = [windows for (a, b), windows in comparisons if a is None or selected(a, b)]
                self.check_plan(net, args, header, traces[0], pairs, len(traces), scope)

    def test_only_differences_before_the_later_flip(self):
        # Clean output stays at zero. After the second flip time, the
        # first two damaged runs agree forever, so an earlier sample is vital.
        net = "clock tick 2\ndff q q tick init 0\nprobe q\n"
        self.assertEqual(self.experiment(net, ["q"], range(1, 6, 2), 7), (3, 0))

    def test_inconclusive_nontransitive_and_empty(self):
        net = """input idle 0
const low 0
const high 1
const unknown x
dff q q idle init 00
gate partial MUX q[0] unknown high
gate y MUX q[1] partial low
probe y
"""
        # x vs 1 and x vs 0 are unresolved. The two faults alone separate.
        bits = ["q[0]", "q[1]"]
        self.assertEqual(self.experiment(net, bits, range(1), 4), (1, 2))
        silent = net.replace("const high 1", "const high x")
        self.assertEqual(self.experiment(silent, bits, range(1), 4), (0, 3))

    def test_coded_observations(self):
        bits = [f"q[{i}]" for i in range(4)]
        # The first sample alone detects every fault against the clean run.
        # Two more are necessary to tell the four damaged cases apart.
        codes = ["01111", "xxxxx", "00011", "01111", "00101"]
        self.assertEqual(self.experiment(coded(codes), bits, range(1), len(codes) - 1), (3, 0))
        for seed in (31, 82, 107):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                codes = ["".join(rng.choices("0011xxx", k=5)) for _ in range(9)]
                self.experiment(coded(codes), bits, range(1), 8)

    def test_clocked_slices(self):
        net = """clock clk 2/3 first 1
input d 1
gate pushed CAT q[1:0] d
dff q pushed clk init 001
dff r q[2] clk init 0 edge falling after 2
gate wire BUF q after 2/1 transport
gate diff XOR q[1] r
at 3 d x
at 8 d 0
probe q
"""
        bits = ["q[2]", "q[1]", "q[0]", "r"]
        self.experiment(net, bits, range(0, 9, 4), 11, "wire[1:0],diff,q[2]")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/distinguish_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
