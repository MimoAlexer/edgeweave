"""Independent damaged/clean trajectories and event-level state replays."""

from collections import namedtuple
import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import unittest


Machine = namedtuple("Machine", "net registers first period edges")


def rom_machine(table, falling):
    width = (len(table) - 1).bit_length()
    words = [format(n, f"0{width}b") for n in table]
    net = f"""clock tick 3/5 first 11
input load 1
rom lookup q {" ".join(words)}
dff q lookup tick init {"x" * width} edge {"falling" if falling else "rising"} enable load
probe q
"""
    return Machine(net, [("q", width)], 11, 8, [(5 if falling else 0, lambda word: words[int(word, 2)])])


def mixed_machine():
    # The first declared register samples last. Both rising-edge destinations
    # read the old registers simultaneously, then z reads the updated a.
    net = """clock tick 6/2 first 9
input on 1
input clear 0
gate update CAT z[0] a
gate next_a XOR z[1] b
gate next_b XOR z[0] a
dff z update tick init xx edge falling enable on
dff a next_a tick init x
dff b next_b tick init x reset clear 0
probe z a b
"""

    def rise(state):
        high, low, a, b = map(int, state)
        return f"{high}{low}{high ^ b}{low ^ a}"

    def fall(state):
        return state[1:3] + state[2:]

    return Machine(net, [("z", 2), ("a", 1), ("b", 1)], 9, 8, [(0, rise), (2, fall)])


def trace(machine, start):
    seen = {}
    state = start
    while state not in seen:
        seen[state] = len(seen)
        for _, transition in machine.edges:
            state = transition(state)
    return state, seen[state], len(seen) - seen[state]


def event_rows(machine, start, steps):
    labels = [name if w == 1 else f"{name}[{w - 1}:0]" for name, w in machine.registers]

    def row(t, state):
        result = [str(t)]
        for _, width in machine.registers:
            result.append(state[:width])
            state = state[width:]
        return result

    state = start
    events = [["time_ns", *labels], row(0, state)]
    boundaries = [(0, state)]
    for period in range(steps):
        for offset, transition in machine.edges:
            time = machine.first + period * machine.period + offset
            after = transition(state)
            if after != state:
                events.append(row(time, after))
            state = after
        boundaries.append((time, state))
    return events, boundaries


def pair(machine, source, flipped):
    _, source_delay, clean_period = trace(machine, source)
    _, distance, damaged_period = trace(machine, flipped)
    assert source_delay == 0 and source != flipped
    steps = distance + max(clean_period, damaged_period)
    clean, left = event_rows(machine, source, steps)
    disturbed, right = event_rows(machine, flipped, steps)
    rows = [["step", "time_ns", "clean", "disturbed", "differing_bits"]]
    recovery = None
    for i, ((t, a), (_, b)) in enumerate(zip(left, right)):
        differing = sum(x != y for x, y in zip(a, b))
        if differing == 0 and recovery is None:
            recovery = i
        rows.append([str(i), str(t), a, b, str(differing)])
    return rows, clean, disturbed, recovery


class Pair(unittest.TestCase):
    def invoke(self, net, *args, code=0):
        p = subprocess.run([EXE, *args], input=net, text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, code, f"{args}\n{net}\n{p.stderr}")
        if "--quiet" in args:
            self.assertEqual(p.stdout, "")
        return list(csv.reader(io.StringIO(p.stdout), strict=True))

    def compare(self, machine, source, flipped, boundary=False):
        rows, clean, disturbed, recovery = pair(machine, source, flipped)
        opts = ["basins", "-", "--replay-upset", f"{source}:{flipped}"]
        self.assertEqual(self.invoke(machine.net, *opts), rows)
        for state, expected in ((source, clean), (flipped, disturbed)):
            got = self.invoke(machine.net, "run", "-", "--state", state, "--until", rows[-1][1])
            self.assertEqual(got, expected)
        # Equality at the limit passes. Even a generous deadline cannot
        # rescue a phase shift or a trajectory in another component.
        limit = recovery if recovery is not None else len(rows) + 5
        self.assertEqual(self.invoke(machine.net, *opts, "--recover-within", str(limit),
                                     code=int(recovery is None)), rows)
        if boundary:
            smaller = 0 if recovery is None else recovery - 1
            self.invoke(machine.net, *opts, "--recover-within", str(smaller), "--quiet", code=1)
        return recovery

    def test_random_rom_maps(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                rng = random.Random(6200 + seed)
                width = 2 + seed % 5
                size = 1 << width
                machine = rom_machine([rng.randrange(size) for _ in range(size)], seed % 2 == 1)
                fmt = f"0{width}b"
                source, _, _ = trace(machine, format(rng.randrange(size), fmt))
                mask = rng.randrange(1, size)
                self.compare(machine, source, format(int(source, 2) ^ mask, fmt))

    def test_stationary_periods_alignment_and_long_transients(self):
        unequal = [1, 2, 0, 3, 5, 6, 7, 4]
        aligning = [1, 2, 0, 4, 2, 5, 6, 7]
        examples = [
            ([0, 1], "0", "1", None),
            (unequal, "011", "100", None),
            (unequal, "000", "011", None),
            (unequal, "000", "001", None),
            (aligning, "000", "011", 2),
            (aligning, "001", "011", None),
            (list(range(1, 32)) + [31], "11111", "00000", 31),
        ]
        for table, source, flipped, expected in examples:
            with self.subTest(source=source, flipped=flipped, recovery=expected):
                self.assertEqual(self.compare(rom_machine(table, True), source, flipped, True),
                                 expected)
        self.invoke(rom_machine(aligning, True).net, "basins", "-", "--replay-upset", "000:011",
                    "--recover-within", "2", "--quiet")

    def test_mixed_polarity_and_declaration_order(self):
        machine = mixed_machine()
        for start, mask in (("1000", 3), ("1011", 5), ("0011", 15)):
            source, _, _ = trace(machine, start)
            flipped = format(int(source, 2) ^ mask, "04b")
            with self.subTest(source=source, flipped=flipped):
                self.compare(machine, source, flipped, boundary=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/pair_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
