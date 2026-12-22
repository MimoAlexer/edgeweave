#!/usr/bin/env python3
"""Black-box reference tests. Run with python3 tests/oracle.py ./edgeweave."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import tempfile


# Interpret each unknown *pin* as both Boolean possibilities. This is local
# ternary logic, so XOR(x,x) is x even for two pins of the same source.
BOOL = {
    "BUF": lambda a: a,
    "NOT": lambda a: 1 - a,
    "AND": lambda a, b: a & b,
    "NAND": lambda a, b: 1 - (a & b),
    "OR": lambda a, b: a | b,
    "NOR": lambda a, b: 1 - (a | b),
    "XOR": lambda a, b: a ^ b,
    "XNOR": lambda a, b: int(a == b),
    "MUX": lambda s, a, b: (a, b)[s],
}
PINS = {"0": (0,), "1": (1,), "x": (0, 1)}
OPS = tuple(BOOL)


def evaluate(op, inputs):
    results = {BOOL[op](*bits) for bits in itertools.product(*(PINS[v] for v in inputs))}
    return str(next(iter(results))) if len(results) == 1 else "x"


def observe(rows, time, state):
    state = tuple(map(str, state))
    if not rows or rows[-1][1:] != state:
        rows.append((str(time), *state))


def check(binary, folder, name, lines, names, end, expected):
    path = folder / (name + ".ew")
    lines = lines + ["probe " + " ".join(names), "until " + str(end)]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    result = subprocess.run([binary, "run", str(path)], capture_output=True,
                            text=True, timeout=15)
    if result.returncode:
        raise AssertionError(f"{name}: exit {result.returncode}\n{result.stderr}")
    actual = [tuple(row) for row in csv.reader(io.StringIO(result.stdout), strict=True)]
    want = [("time_ns", *names)] + expected
    for i, (ref, got) in enumerate(itertools.zip_longest(want, actual), 1):
        if ref != got:
            if ref and got and len(ref) == len(got) and i > 1:
                j = next(j for j, (a, b) in enumerate(zip(ref, got)) if a != b)
                raise AssertionError(f"{name}: row {i} at expected t={ref[0]}, "
                                     f"{want[0][j]} expected {ref[j]!r}, got {got[j]!r}")
            raise AssertionError(f"{name}: row {i} expected {ref!r}, got {got!r}")


def truth_tables():
    # All 27 triples exercise every possible pin combination of every gate.
    lines = ["input a 0", "input b 0", "input c 0"]
    gates = [("out_" + op, op, "abc"[:BOOL[op].__code__.co_argcount]) for op in OPS]
    lines += [f"gate {name} {op} {' '.join(pins)}" for name, op, pins in gates]
    expected = []
    for t, values in enumerate(itertools.product("01x", repeat=3)):
        if t:
            lines += [f"at {t} {pin} {bit}" for pin, bit in zip("abc", values)]
        outputs = [evaluate(op, values[:len(pins)]) for _, op, pins in gates]
        observe(expected, t, [*values, *outputs])
    return "truth", lines, list("abc") + [g[0] for g in gates], 26, expected


def random_dag(seed):
    # Build in topological order, serialize in a different order, and evaluate
    # the entire circuit at each integer time even when the inputs do not move.
    rng = random.Random(seed)
    inputs = [f"i{i}" for i in range(8)]
    state = {pin: rng.choice("01x") for pin in inputs}
    lines = [f"input {pin} {bit}" for pin, bit in state.items()]
    nodes = inputs.copy()
    gates = []
    for i in range(48):
        op = rng.choice(OPS)
        pins = rng.choices(nodes, k=BOOL[op].__code__.co_argcount)
        name = f"g{i}"
        gates.append((name, op, pins))
        nodes.append(name)
        lines.append(f"gate {name} {op} {' '.join(pins)}")
    rng.shuffle(lines)
    rng.shuffle(nodes)
    expected = []
    for t in range(96):
        if t:
            for pin in rng.sample(inputs, rng.randrange(5)):
                state[pin] = rng.choice("01x")
                lines.append(f"at {t} {pin} {state[pin]}")
        for name, op, pins in gates:
            state[name] = evaluate(op, [state[p] for p in pins])
        observe(expected, t, [state[n] for n in nodes])
    return f"dag_seed_{seed}", lines, nodes, 95, expected


def crossed_clocks():
    # A modulo-16 counter and a two-stage sampler. At 15, 45, ... both
    # clocks rise. The sampler must see the old counter and old first stage.
    lines = ["clock fast 3", "clock slow 5", "input en 0",
             "dff stage2 stage1 slow init 0", "dff stage1 q0 slow init 0"]
    carry = "en"
    for i in range(4):
        lines += [f"dff q{i} next{i} fast init 0", f"gate next{i} XOR q{i} {carry}"]
        if i < 3:
            lines.append(f"gate carry{i} AND q{i} {carry}")
            carry = f"carry{i}"
    updates = {3: 1, 21: 0, 27: 1, 42: 0, 45: 1, 95: 0, 112: 1, 159: 0}
    lines += [f"at {t} en {value}" for t, value in updates.items()]
    names = ["fast", "slow", "en", "q3", "q2", "q1", "q0", "stage1", "stage2"]
    expected = []
    count = stage1 = stage2 = en = 0
    for t in range(181):
        en = updates.get(t, en)
        if t % 10 == 5:
            stage1, stage2 = count & 1, stage1
        if t % 6 == 3:
            count = (count + en) % 16
        observe(expected, t, [(t // 3) % 2, (t // 5) % 2, en,
                              *format(count, "04b"), stage1, stage2])
    return "crossed_clocks", lines, names, 180, expected


def manual_clock():
    # No edge on initialization, 0->x or x->1. A data input at the exact
    # timestamp of a real rising edge is visible through combinational logic.
    lines = """input clk 0
input data 0
gate inv NOT data
dff q inv clk init 0
dff r q clk init 1
at 0 clk 1
at 1 clk 0
at 2 clk x
at 3 clk 1
at 4 clk 0
at 5 data 1
at 5 clk 1
at 6 clk 0
at 7 clk 1
at 7 data 0
at 8 clk 0
at 9 data x
at 9 clk 1
at 10 clk 0
at 11 clk 1""".splitlines()
    expected = [("0", "0", "1"), ("5", "0", "0"), ("7", "1", "0"),
                ("9", "x", "1"), ("11", "x", "x")]
    return "manual_clock", lines, ["q", "r"], 11, expected


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 tests/oracle.py PATH_TO_EDGEWEAVE")
    binary = str(Path(sys.argv[1]).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="edgeweave-oracle-") as directory:
        folder = Path(directory)
        check(binary, folder, *truth_tables())
        for seed in range(12):
            check(binary, folder, *random_dag(seed))
        check(binary, folder, *crossed_clocks())
        check(binary, folder, *manual_clock())
    print("oracle passed: 27 ternary triples, 12 shuffled DAGs, 2 clocked circuits")


if __name__ == "__main__":
    main()
