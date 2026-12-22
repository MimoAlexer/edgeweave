"""Differential checks for asymmetric gate delays, without a simulation queue."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


def scalar(history, rise, fall, transport):
    """Evaluate each integer time independently using completed source intervals."""
    starts = [t for t, bit in enumerate(history) if t == 0 or bit != history[t - 1]]
    delays = {"1": rise, "0": fall, "x": min(rise, fall)}
    candidates = []
    for start, stop in zip(starts, starts[1:] + [len(history)]):
        bit = history[start]
        due = start + delays[bit]
        if transport or due <= stop:
            candidates.append((due, bit))
    # For a given output time the *latest source interval* whose delay
    # has elapsed wins. A later interval that arrives early permanently
    # hides its overtaken predecessors, including simultaneous arrivals.
    # Initial x and repeated equal values need no special bookkeeping.
    return "".join(next((bit for due, bit in reversed(candidates) if due <= t), "x")
                   for t in range(len(history)))


def network(source, gates):
    """Construct the entire dense trajectory of each bus in dependency order."""
    levels = {"a": source}
    for name, op, pins, rise, fall, transport in gates:
        inputs = [levels[p] for p in pins]
        if op == "NOT":
            wanted = [s.translate(str.maketrans("01", "10")) for s in inputs[0]]
        elif op == "BUF":
            wanted = inputs[0]
        elif op == "XOR":
            wanted = ["".join("x" if "x" in pair else str(int(pair[0] != pair[1]))
                              for pair in zip(left, right)) for left, right in zip(*inputs)]
        else:
            raise AssertionError(op)
        lanes = [scalar(lane, rise, fall, transport) for lane in zip(*wanted)]
        levels[name] = list(map("".join, zip(*lanes)))
    return levels


def rows(levels):
    yield ["time_ns", *levels]
    prior = None
    for t, sample in enumerate(zip(*levels.values())):
        if sample != prior:
            yield [str(t), *sample]
            prior = sample


def circuit(source, gates):
    width = len(source[0])
    ref = "a" if width == 1 else f"a[{width - 1}:0]"
    yield f"input {ref} {source[0]}"
    for name, op, pins, rise, fall, transport in reversed(gates):
        suffix = " transport" if transport else ""
        yield f"gate {name} {op} {' '.join(pins)} after {rise}/{fall}{suffix}"
    # Keep repeated input drives, which must not restart a gate's delay.
    for t, value in enumerate(source[1:], 1):
        yield f"at {t} a {value}"
    yield "probe a " + " ".join(gate[0] for gate in gates)
    yield f"until {len(source) - 1}"


BASIC = [("b", "BUF", ("a",), 3, 4, True),
         ("y", "NOT", ("a",), 5, 2, False),
         ("fast", "BUF", ("a",), 7, 1, True),
         ("slow", "BUF", ("a",), 1, 6, False)]


class Transport(unittest.TestCase):
    def compare(self, source, gates):
        net = "\n".join(circuit(source, gates)) + "\n"
        proc = subprocess.run([EXE, "run", "-"], input=net, text=True,
                              timeout=10, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        levels = network(source, gates)
        suffix = f"[{len(source[0]) - 1}:0]" if len(source[0]) > 1 else ""
        expected = list(rows({k + suffix: v for k, v in levels.items()}))
        actual = list(csv.reader(io.StringIO(proc.stdout)))
        for i, (got, want) in enumerate(itertools.zip_longest(actual, expected)):
            self.assertEqual(got, want, f"trace row {i}, expected {want}, got {got}")
        return levels

    def test_collisions_and_exact_boundaries(self):
        edges = {0: "0", 6: "1", 7: "0", 8: "1", 13: "0", 16: "1", 19: "0",
                 23: "1", 25: "x", 26: "0", 31: "1", 32: "x", 33: "1",
                 39: "0", 45: "x", 47: "1"}
        source = []
        for t in range(52):
            source.append(edges[t] if t in edges else source[-1])
        levels = self.compare(source, BASIC)

        def changes(name):
            return [(t, bit) for t, bit in enumerate(levels[name])
                    if t and levels[name][t - 1] != bit]

        # The low at 7 and high at 8 both arrive at 11, leaving b high.
        self.assertEqual(changes("b"), [(4, "0"), (9, "1"), (17, "0"), (19, "1"),
                                        (23, "0"), (26, "1"), (28, "x"), (30, "0"),
                                        (34, "1"), (35, "x"), (36, "1"), (43, "0"),
                                        (48, "x"), (50, "1")])
        # Exactly five low samples at 26..30 allow the inversion at 31.
        self.assertEqual(changes("y"), [(5, "1"), (10, "0"), (31, "1"), (35, "0"),
                                        (44, "1"), (47, "x"), (49, "0")])

    def test_every_five_sample_ternary_train(self):
        # Pack 27 independent histories per invocation. The two runs at
        # the ends include the initial state and a long final drain.
        all_trains = list(itertools.product("01x", repeat=5))
        for start in range(0, len(all_trains), 27):
            with self.subTest(first=start):
                words = list(map("".join, zip(*all_trains[start:start + 27])))
                self.compare(words + [words[-1]] * 9, BASIC)

    def test_reconvergent_random_pulses(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                rng = random.Random(8051 + seed)
                pins = [("left", "BUF", ("a",)), ("right", "NOT", ("a",)),
                        ("both", "XOR", ("left", "right")), ("chain", "NOT", ("both",)),
                        ("tail", "XOR", ("chain", "left"))]
                gates = [(name, op, args, rng.randint(1, 8), rng.randint(1, 8), (seed + i) % 2)
                         for i, (name, op, args) in enumerate(pins)]
                source = []
                while len(source) < 120:
                    word = "".join(rng.choice("000111x") for _ in range(4))
                    source.extend([word] * rng.choice((1, 1, 1, 2, 3, 4, 7, 9)))
                self.compare(source + [source[-1]] * 32, gates)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/transport.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
