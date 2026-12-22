"""Check histories with unmerged input sequences and independent closed forms."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


HEADER = "depth,time_ns,total,passing,uncovered,failed,new_failures".split(",")


def row(depth, t, total, passing, uncovered, failed, new_failures):
    return list(map(str, (depth, t, total, passing, uncovered, failed, new_failures)))


def mux(select, a, b):
    if select == "x":
        return "".join(x if x == y else "x" for x, y in zip(a, b))
    return a if select == "0" else b


def xor(a, b):
    return "x" if "x" in (a, b) else str(int(a != b))


class Circuit:
    def __init__(self, seed):
        rng = random.Random(5500 + seed)
        self.first = rng.randint(1, 15)
        self.low, self.high = rng.sample(range(1, 8), 2)
        self.q_edge, self.r_edge = ("11", "00", "10", "01")[seed % 4]
        self.initial = ("00", "10", "01", "x0")[(seed // 4 + seed) % 4]
        self.want = rng.choice("01x")
        sense = {"1": "rising", "0": "falling"}
        self.net = f"""clock tick {self.low}/{self.high} first {self.first}
input u 10
input en 1
gate pushed CAT q[0] u[0]
gate flip XOR q[0] u[0]
gate permit XOR r u[1]
gate joined CAT q r
dff q pushed tick init {self.initial} edge {sense[self.q_edge]} enable en reset u[1] 01
dff r q[1] tick init 0 edge {sense[self.r_edge]}
sampled q pushed ?1 when u[0]
sampled q[1] r 0 when u[1]
sample_known r joined when en
sampled r flip {self.want} when permit
"""

    def edges(self, depth):
        events = []
        for period in range(depth):
            rise = self.first + period * (self.low + self.high)
            for time, level in ((rise, "1"), (rise + self.high, "0")):
                if level in (self.q_edge, self.r_edge):
                    events.append((time, level))
        return events[:depth]

    def classify(self, sequence, edges):
        # Restart at power-up for every full input sequence. Never merge histories.
        q, r = self.initial, "0"
        qualified = set()
        for i, ((reset, data, enable), (_, level)) in enumerate(zip(sequence, edges), 1):
            checks = []
            if self.q_edge == level:
                checks += [(0, data, data == "1"), (1, reset, r == "0")]
            if self.r_edge == level:
                checks += [(2, enable, "x" not in q + r),
                           (3, xor(r, reset), xor(q[1], data) == self.want)]
            for rule, guard, matches in checks:
                if guard == "0":
                    continue
                if guard == "x" or not matches:
                    return "failed", i
                qualified.add(rule)
            candidate = mux(enable, q, q[1] + data)
            new_q = mux(reset, candidate, "01") if level == self.q_edge else q
            new_r = q[0] if level == self.r_edge else r
            q, r = new_q, new_r
        return ("passing" if len(qualified) == 4 else "uncovered"), None

    def counts(self, choices, depth):
        events = self.edges(depth)
        expected = [HEADER]
        for n in range(depth + 1):
            counts = dict(passing=0, uncovered=0, failed=0)
            fresh = 0
            for sequence in itertools.product(choices, repeat=n):
                status, first_failure = self.classify(sequence, events)
                counts[status] += 1
                fresh += first_failure == n
            t = events[n - 1][0] if n else 0
            expected.append(row(n, t, len(choices) ** n, counts["passing"], counts["uncovered"],
                                counts["failed"], fresh))
        return expected


class Histories(unittest.TestCase):
    def compare(self, net, expected, *options):
        depth = len(expected) - 2
        p = subprocess.run([EXE, "histories", "-", "--depth", str(depth), "--stats", *options],
                           input=net, text=True, capture_output=True, timeout=12)
        self.assertEqual(p.returncode, 0, f"{net}\n{options}\n{p.stderr}")
        self.assertTrue(p.stderr.strip())
        if "--quiet" in options:
            self.assertEqual(p.stdout, "")
        else:
            actual = list(csv.reader(io.StringIO(p.stdout), strict=True))
            for n, (got, want) in enumerate(itertools.zip_longest(actual, expected)):
                self.assertEqual(got, want, f"CSV row {n}")

    def test_exhaustive_short_histories(self):
        for seed in range(8):
            with self.subTest(seed=seed):
                circuit = Circuit(seed)
                binary = list(itertools.product("01", repeat=3))
                self.compare(circuit.net, circuit.counts(binary, 4))
                ternary = [(a, b, "1") for a, b in itertools.product("01x", repeat=2)]
                self.compare(circuit.net, circuit.counts(ternary, 4), "--inputs", "u", "--ternary")
                subset = [(a, "0", e) for e, a in itertools.product("01", repeat=2)]
                self.compare(circuit.net, circuit.counts(subset, 5), "--inputs", "en,u[1]")
                self.compare(circuit.net, circuit.counts([("1", "0", "1")], 9), "--fixed")

    def test_exact_integers_with_masked_and_failing_inputs(self):
        net = """clock tick 7/3 first 13
input word 000
dff q q tick init 0 edge falling
sampled q word[1] 0 when word[2]
sample_known q word[0] when word[2]
"""
        for radix in (2, 3):
            # A low guard skips both rules for radix**2 words. Exactly two
            # words qualify and pass both. Every other word kills the path.
            choices, skipped = radix**3, radix**2
            safe = skipped + 2
            expected = [HEADER]
            for n in range(161):
                t = 16 + 10 * (n - 1) if n else 0
                fresh = safe ** (n - 1) * (choices - safe) if n else 0
                expected.append(row(n, t, choices**n, safe**n - skipped**n, skipped**n,
                                    choices**n - safe**n, fresh))
            self.compare(net, expected, *(["--ternary"] if radix == 3 else []))
        self.compare(net, expected, "--ternary", "--quiet")

    def test_mixed_edge_coverage_multiplicity(self):
        net = """clock tick 11/7 first 31
input a 1
gate na NOT a
dff up up tick init 0
dff down down tick init 0 edge falling
sampled up a 1 when a
sampled down a 0 when na
"""
        for radix in (2, 3):
            expected = [HEADER]
            for n in range(132):
                rises, falls = (n + 1) // 2, n // 2
                t = 31 + (rises - 1) * 18 + (7 if n % 2 == 0 else 0) if n else 0
                # Among binary histories, at least one 1 on a rise and one
                # 0 on a fall are required. Any x immediately fails its guard.
                passing = (2**rises - 1) * (2**falls - 1)
                fresh = 2 ** (n - 1) * (radix - 2) if n else 0
                expected.append(row(n, t, radix**n, passing, 2**n - passing,
                                    radix**n - 2**n, fresh))
            self.compare(net, expected, *(["--ternary"] if radix == 3 else []))

    def test_all_prefixes_dead(self):
        net = """clock tick 3/5 first 4
input a 0
dff q a tick init 0
sampled q tick 0
sampled q tick x
"""
        # Two failures on the same edge still kill just one history.
        expected = [HEADER, row(0, 0, 1, 0, 1, 0, 0)]
        for n in range(1, 43):
            expected.append(row(n, 4 + 8 * (n - 1), 3**n, 0, 0, 3**n, 3 if n == 1 else 0))
        self.compare(net, expected, "--ternary")

    def test_errors_never_emit_partial_tables(self):
        net = """clock tick 2
input d 0
gate pushed CAT q[0] d
dff q pushed tick init 00
sample_known q d
"""
        for options in (["--max-cases", "1"], ["--max-states", "3"],
                        ["--max-transitions", "4"], ["--fixed", "--inputs", "d"]):
            with self.subTest(options=options):
                p = subprocess.run([EXE, "histories", "-", "--depth", "7", *options],
                                   input=net, text=True, capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertEqual(p.stdout, "")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/histories_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
