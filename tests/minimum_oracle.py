"""Prove small fault-test minima by enumerating every subset of candidate rows."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


def minimum_size(covers):
    target = set().union(*covers)
    indices = range(len(covers))
    return min(len(group)
               for size in range(len(covers) + 1)
               for group in itertools.combinations(indices, size)
               if set().union(*(covers[i] for i in group)) == target)


def encode(rows):
    output = io.StringIO()
    csv.writer(output, lineterminator="\n").writerows(rows)
    return output.getvalue()


def circuit(seed, ternary):
    rng = random.Random(927 + seed)
    logic = {"XOR": lambda a, b: a != b, "AND": lambda a, b: a and b,
             "OR": lambda a, b: a or b, "NAND": lambda a, b: not (a and b)}
    net = ["input a 1", "input b 0", "input c x"]
    names = ["a", "b", "c"]
    gates = []
    for i in range(6):
        op = rng.choice(list(logic))
        left = rng.choice(names) if i % 2 == 0 else names[-1]
        right = rng.choice(names)
        gates.append((f"g{i}", op, left, right))
        net.append("gate " + " ".join(gates[-1]))
        names.append(f"g{i}")
    inputs = ["b", "a"] if ternary else ["b", "c", "a"]
    outputs = ["g5", "g3", "g1"]

    def evaluate(bits, site=None, stuck=None):
        values = {"c": "x"}
        values.update(zip(inputs, bits))
        if site is not None:
            values[site] = stuck
        for name, op, left, right in gates:
            if name == site:
                continue
            pins = ["01" if values[p] == "x" else values[p] for p in (left, right)]
            choices = {int(logic[op](int(x), int(y))) for x, y in itertools.product(*pins)}
            values[name] = str(choices.pop()) if len(choices) == 1 else "x"
        return [values[y] for y in outputs]

    rows = [["time_ns", *("drive." + n for n in inputs), *("expect." + n for n in outputs)]]
    covers = []
    for i, bits in enumerate(itertools.product("01x" if ternary else "01", repeat=len(inputs))):
        good = evaluate(bits)
        rows.append([str(i), *bits, *good])
        detected = set()
        for fault in itertools.product(names, "01"):
            bad = evaluate(bits, *fault)
            if any(x + y in ("01", "10") for x, y in zip(good, bad)):
                detected.add(fault)
        covers.append(detected)
    args = ["--inputs", ",".join(inputs), "--signals", ",".join(outputs),
            "--sites", ",".join(names)]
    if ternary:
        args.append("--ternary")
    return "\n".join(net) + "\n", rows, covers, args


class Minimum(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave minimum ")
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name) / "test matrix.csv"

    def invoke(self, net, *args, code=0):
        result = subprocess.run([EXE, *args], input=net, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, f"{args}\n{result.stderr}")
        return result

    def verify(self, net, rows, covers, args, code=0):
        optimum = minimum_size(covers)
        result = self.invoke(net, "faults", "-", "--minimum", "--stats", *args, code=code)
        self.assertRegex(result.stderr, rf"\bminimum_tests={optimum}\b")
        actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
        self.assertEqual(actual[0], rows[0])
        self.assertEqual(len(actual) - 1, optimum)
        source = {row[0]: (row, coverage) for row, coverage in zip(rows[1:], covers)}
        chosen = [int(row[0]) for row in actual[1:]]
        self.assertEqual(chosen, sorted(set(chosen)))
        observed = set()
        for row in actual[1:]:
            original, coverage = source[row[0]]
            self.assertEqual(row, original)
            observed.update(coverage)
        self.assertEqual(observed, set().union(*covers))
        if chosen:
            self.csv.write_text(result.stdout, encoding="ascii")
            self.invoke(net, "run", "-", "--vectors", self.csv, "--quiet")
        return optimum

    def matrix(self, covers, fail=False):
        # Each constant has only one detectable fault. Checking that wire in
        # a row puts its stuck-at-1 fault in the corresponding set.
        columns = sorted(set().union(*covers))
        names = [f"wire{i}" for i in columns]
        net = "".join(f"const {name} 0\n" for name in names)
        rows = [["time_ns", *("expect." + name for name in names)]]
        for i, group in enumerate(covers):
            rows.append([str(7 + 13 * i), *("0" if j in group else "" for j in columns)])
        self.csv.write_text(encode([rows[0], *reversed(rows[1:])]), encoding="ascii")
        args = ["--vectors", self.csv, "--sites", ",".join(reversed(names))]
        if fail:
            args.append("--fail-on-undetected")
        return self.verify(net, rows, covers, args, int(fail))

    def test_greedy_trap(self):
        # The unique largest set leaves 4, 5, 10, 11. The second set then
        # covers three of them. Neither can be dropped after adding 11.
        # Only the two six-element sets together finish in two tests.
        covers = [{0, 1, 2, 3, 6, 7, 8, 9}, {4, 5, 10}, {0, 11},
                  set(range(6)), set(range(6, 12))]
        self.assertEqual(self.matrix(covers), 2)

    def test_duplicates_components_and_competing_choices(self):
        covers = [{0, 1}, {1, 2}, {0, 2}, {1, 2}, {0}, {3}, {4, 5}, {4, 5}, {5}]
        self.assertEqual(self.matrix(covers, fail=True), 4)
        for seed in range(16):
            with self.subTest(seed=seed):
                rng = random.Random(820 + seed)
                width = rng.randint(5, 12)
                covers = [set(rng.sample(range(width), rng.randint(2, width // 2 + 1)))
                          for _ in range(7 + seed % 4)]
                covers.append(covers[0].copy())
                self.matrix(covers)

    def test_independent_gate_models(self):
        for seed, ternary in itertools.product(range(5), (False, True)):
            with self.subTest(seed=seed, ternary=ternary):
                self.verify(*circuit(seed, ternary))

    def test_incompatible_polarities_and_empty_cover(self):
        header = ["time_ns", "drive.a", "expect.y"]
        rows = [header, ["0", "0", "0"], ["1", "1", "1"], ["2", "x", "x"]]
        net = "input a 0\ngate y BUF a\nprobe y\n"
        self.assertEqual(self.verify(net, rows, [{1}, {0}, set()],
                                     ["--sites", "y", "--ternary", "--fail-on-undetected"]), 2)
        masked = "input a 0\ngate y XOR a a\nprobe y\n"
        masked_rows = [header, ["0", "0", "0"], ["1", "1", "0"]]
        self.assertEqual(self.verify(masked, masked_rows, [set(), set()], ["--sites", "a"]), 0)
        for flags in (("--minimum", "--compact"), ("--compact", "--minimum")):
            self.invoke(net, "faults", "-", *flags, code=2)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/minimum_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
