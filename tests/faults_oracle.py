"""Compare single stuck-at faults with full scalar circuit reevaluation."""

import csv
from functools import lru_cache
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


LOGIC = {
    "BUF": lambda a: a,
    "NOT": lambda a: not a,
    "AND": lambda a, b: a and b,
    "OR": lambda a, b: a or b,
    "NAND": lambda a, b: not (a and b),
    "NOR": lambda a, b: not (a or b),
    "XOR": lambda a, b: a != b,
    "XNOR": lambda a, b: a == b,
    "MUX": lambda s, a, b: b if s else a,
}
HEADER = ["site", "stuck_at", "detecting_cases", "first_case"]


@lru_cache(None)
def gate(op, *pins):
    # Resolve unknowns locally at the gate, independently at each input pin.
    possibilities = [(0, 1) if value == "x" else (int(value),) for value in pins]
    values = {int(LOGIC[op](*bits)) for bits in itertools.product(*possibilities)}
    return str(values.pop()) if len(values) == 1 else "x"


def evaluate(gates, drive, outputs, site=None, stuck=None):
    state = drive.copy()
    if site is not None:
        state[site] = stuck
    for name, op, pins in gates:
        if name != site:
            state[name] = gate(op, *(state[pin] for pin in pins))
    return [state[out] for out in outputs]


def reference(defaults, gates, inputs, outputs, sites, ternary):
    truth = [["time_ns", *("drive." + name for name in inputs),
              *("expect." + name for name in outputs)]]
    detected = {(site, bit): set() for site in sites for bit in "01"}
    choices = itertools.product("01x" if ternary else "01", repeat=len(inputs))
    for i, bits in enumerate(choices):
        drive = defaults.copy()
        drive.update(zip(inputs, bits))
        good = evaluate(gates, drive, outputs)
        truth.append([str(i), *bits, *good])
        for fault, cases in detected.items():
            bad = evaluate(gates, drive, outputs, *fault)
            if any(a + b in ("01", "10") for a, b in zip(good, bad)):
                cases.add(i)
    return truth, detected


def design(defaults, gates, seed):
    lines = [f"input {key} {value}" for key, value in defaults.items()]
    lines.extend(f"gate {name} {op} {' '.join(pins)}" for name, op, pins in gates)
    random.Random(seed).shuffle(lines)
    return "\n".join(lines) + "\n"


def dag(seed, ternary):
    rng = random.Random(8470 + seed)
    defaults = {key: rng.choice("01") for key in "abcdefgh"}
    inputs = rng.sample(list(defaults), 5 if ternary else 7)
    defaults["fixed"] = "x"
    a, b, c, d = inputs[:4]
    gates = [("fork", "XOR", [a, b]), ("opposite", "NOT", ["fork"]),
             ("hi", "AND", ["fork", c]), ("lo", "AND", ["opposite", d]),
             ("merge", "OR", ["hi", "lo"]), ("same", "XOR", ["fork", "fork"]),
             ("maybe", "MUX", ["fixed", "merge", "hi"])]
    names = list(defaults) + [g[0] for g in gates]
    ops = list(LOGIC)
    rng.shuffle(ops)
    for i, op in enumerate(ops):
        pins = rng.choices(names, k=LOGIC[op].__code__.co_argcount)
        if i % 2 == 1:
            pins[0] = names[-1]
        if i % 3 == 0 and len(pins) > 1:
            pins[1] = pins[0]
        name = f"g{i}"
        gates.append((name, op, pins))
        names.append(name)
    outputs = ["g8", a, "same", "merge", "maybe", *rng.sample(names[-8:-1], 3)]
    rng.shuffle(outputs)
    gates.append(("unused", "AND", ["g8", a]))
    sites = names + ["unused"]
    rng.shuffle(sites)
    return defaults, gates, inputs, outputs, sites


class Faults(unittest.TestCase):
    def invoke(self, net, command, opts, expected=0):
        proc = subprocess.run([EXE, command, "-", *opts], input=net, text=True,
                              capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, expected, f"{command} {opts}\n{proc.stderr}")
        if "--stats" in opts:
            self.assertTrue(proc.stderr.strip())
        return list(csv.reader(io.StringIO(proc.stdout), strict=True))

    def compact(self, table, truth, detected):
        self.assertTrue(table)
        self.assertEqual(table[0], truth[0])
        chosen = [int(row[0]) for row in table[1:]]
        self.assertEqual(chosen, sorted(set(chosen)))
        for index, row in zip(chosen, table[1:]):
            self.assertTrue(0 <= index < len(truth) - 1)
            self.assertEqual(row, truth[index + 1])
        # A selected vector is necessary iff it is the sole witness for some
        # fault. No assumption about a smallest or uniquely preferred cover.
        necessary = set()
        for fault, cases in detected.items():
            covered = cases.intersection(chosen)
            self.assertEqual(bool(covered), bool(cases), f"coverage mismatch for {fault}")
            if len(covered) == 1:
                necessary.update(covered)
        self.assertEqual(necessary, set(chosen), "compact CSV contains a redundant vector")

    def exercise(self, defaults, gates, inputs, outputs, sites, ternary, seed=0):
        net = design(defaults, gates, seed)
        truth, detected = reference(defaults, gates, inputs, outputs, sites, ternary)
        summary = [HEADER, *[[name, bit, str(len(cases)), str(min(cases, default=""))]
                             for (name, bit), cases in detected.items()]]
        args = ["--inputs", ",".join(inputs), "--signals", ",".join(outputs)]
        if ternary:
            args.append("--ternary")
        self.assertEqual(self.invoke(net, "truth", args), truth)
        opts = [*args, "--sites", ",".join(sites), "--stats"]
        self.assertEqual(self.invoke(net, "faults", opts), summary)
        code = int(not all(detected.values()))
        self.assertEqual(self.invoke(net, "faults", [*opts, "--fail-on-undetected"], code), summary)
        selected = self.invoke(net, "faults", [*opts, "--compact", "--fail-on-undetected"], code)
        self.compact(selected, truth, detected)
        return detected

    def test_reconvergence_unknowns_and_direct_observers(self):
        defaults = {"a": "0", "fixed": "x", "b": "1"}
        gates = [("repeat", "XOR", ["a", "a"]), ("complement", "NOT", ["a"]),
                 ("taut", "OR", ["a", "complement"]), ("partial", "AND", ["fixed", "b"]),
                 ("unused", "OR", ["a", "fixed"])]
        outputs = ["repeat", "taut", "partial"]
        masked = ["fixed", "unused", "a", "b"]
        sites = [*masked, "taut", "complement", "partial", "repeat"]
        hits = self.exercise(defaults, gates, ["b", "a"], outputs, sites, True)
        self.assertEqual({k: v for k, v in hits.items() if v}, {
            ("complement", "0"): {0, 3, 6}, ("partial", "1"): {0, 1, 2},
            ("repeat", "1"): {0, 1, 3, 4, 6, 7}, ("taut", "0"): {0, 1, 3, 4, 6, 7}})
        # No witness exists for these stems, including b which can toggle
        # partial between a known zero and an unknown but never to a one.
        none = self.exercise(defaults, gates, ["b", "a"], outputs, masked, False)
        self.assertFalse(any(none.values()))
        visible = ["complement", "b", "a"]
        direct = self.exercise(defaults, gates, ["a", "b"], visible, visible[::-1], True)
        self.assertTrue(all(direct.values()))

    def test_shuffled_dags(self):
        # 128 binary or 243 ternary cases span several machine-word batches.
        for seed, ternary in itertools.product(range(4), (False, True)):
            with self.subTest(seed=seed, ternary=ternary):
                self.exercise(*dag(seed, ternary), ternary, seed)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/faults_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
