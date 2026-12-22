#!/usr/bin/env python3
"""Differential delay tests. Run python3 tests/delay_oracle.py ./edgeweave."""

from collections import namedtuple
from pathlib import Path
import random
import sys
import tempfile

from oracle import BOOL, OPS, check, evaluate, observe


Gate = namedtuple("Gate", "out op pins delay")
Dff = namedtuple("Dff", "out data clk init delay")


def reference(inputs, clocks, gates, flops, drives, names, end):
    """Full nanosecond-by-nanosecond simulation using histories, no event queue."""
    state = dict(inputs)
    state.update({c: "0" for c in clocks})
    state.update({g.out: "x" for g in gates})
    state.update({f.out: f.init for f in flops})
    desired = {g.out: [] for g in gates if g.delay}
    samples = {f.out: [] for f in flops}
    rows = []

    def value(g):
        return evaluate(g.op, [state[p] for p in g.pins])

    def settle():
        for g in gates:  # Generator supplies topological order.
            if not g.delay:
                state[g.out] = value(g)

    for t in range(end + 1):
        previous = state.copy()
        state.update(drives.get(t, {}))
        for clk, half in clocks.items():
            state[clk] = str((t // half) % 2)

        # A delayed gate adopts the value held throughout [t-delay, t).
        # A change at exactly t cannot suppress a pulse of width delay.
        for g in gates:
            if 0 < g.delay <= t:
                window = desired[g.out][-g.delay:]
                if len(set(window)) == 1:
                    state[g.out] = window[0]
        for f in flops:
            if 0 < f.delay <= t:
                past = samples[f.out][t - f.delay]
                if past is not None:
                    state[f.out] = past
        settle()

        for f in flops:
            rising = t and previous[f.clk] == "0" and state[f.clk] == "1"
            samples[f.out].append(state[f.data] if rising else None)
        for f in flops:
            if not f.delay and samples[f.out][-1] is not None:
                state[f.out] = samples[f.out][-1]
        settle()
        for g in gates:
            if g.delay:
                desired[g.out].append(value(g))
        observe(rows, t, [state[n] for n in names])
    return rows


def circuit(seed):
    rng = random.Random(seed)
    inputs = {f"a{i}": rng.choice("0011x") for i in range(5)}
    clocks = {"fast": rng.choice((1, 2)), "slow": rng.choice((3, 5))}
    outputs = [f"q{i}" for i in range(6)]
    names = [*inputs, *clocks, *outputs]
    gates = []
    for i in range(22):
        op = rng.choice(OPS)
        pins = rng.choices(names, k=BOOL[op].__code__.co_argcount)
        gates.append(Gate(f"g{i}", op, pins, rng.choice((0, 0, 0, 1, 2, 3, 5))))
        names.append(f"g{i}")
    flops = [Dff(q, rng.choice(names), clk, rng.choice("0011x"), delay)
             for q, clk, delay in zip(outputs, ("fast", "fast", "fast", "slow", "slow", "a0"),
                                      (0, 2, 7, 0, 3, 4))]
    end = 96
    drives = {t: {a: rng.choice("0011x") for a in rng.sample(list(inputs), rng.randrange(4))}
              for t in range(end + 1)}
    lines = [f"input {a} {v}" for a, v in inputs.items()]
    lines += [f"clock {c} {half}" for c, half in clocks.items()]
    lines += [f"gate {g.out} {g.op} {' '.join(g.pins)} after {g.delay}" for g in gates]
    lines += [f"dff {f.out} {f.data} {f.clk} init {f.init} after {f.delay}" for f in flops]
    rng.shuffle(lines)
    rng.shuffle(names)
    lines += [f"at {t} {a} {v}" for t, changes in drives.items() for a, v in changes.items()]
    rows = reference(inputs, clocks, gates, flops, drives, names, end)
    return f"delay_seed_{seed}", lines, names, end, rows


def boundaries():
    # p has pulses of widths 2 and 3. Only the latter survives a delay of 3.
    # At t=2, a falls as q rises, so held's in-flight transition survives.
    # At t=6, late samples 0 while still 0, behind a pending 1 due at t=9.
    lines = """clock clk 2
input p 0
input d 1
input a 1
gate filtered BUF p after 3
dff q d clk init 0
gate held OR a q after 4
dff late d clk init 0 after 7
at 2 a 0
at 4 d 0
at 4 p 1
at 6 p 0
at 8 p 1
at 11 p 0""".splitlines()
    rows = [("0", "x", "x", "0"), ("3", "0", "x", "0"), ("4", "0", "1", "0"),
            ("9", "0", "1", "1"), ("10", "0", "0", "1"), ("11", "1", "0", "1"),
            ("13", "1", "0", "0"), ("14", "0", "0", "0")]
    return "boundaries", lines, ["filtered", "held", "late"], 14, rows


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 tests/delay_oracle.py PATH_TO_EDGEWEAVE")
    binary = str(Path(sys.argv[1]).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="edgeweave-delay-") as directory:
        folder = Path(directory)
        check(binary, folder, *boundaries())
        for seed in range(24):
            check(binary, folder, *circuit(seed))
    print("delay oracle passed: pulse and sample boundaries, 24 timed circuits")


if __name__ == "__main__":
    main()
