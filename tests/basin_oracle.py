"""Enumerate basins by walking each state independently to its first repeat."""

from collections import defaultdict
import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


def walk(successors, start):
    path = []
    state = start
    while state not in path:
        path.append(state)
        state = successors[state]
    distance = path.index(state)
    loop = path[distance:]
    return min(loop), distance, state, loop, path + [state]


class Graph:
    def __init__(self, successors, initial, first, period):
        self.successors = successors
        self.initial = initial
        self.first = first
        self.period = period
        self.paths = {start: walk(successors, start) for start in successors}
        self.basins = defaultdict(dict)
        for start, (cycle, distance, _, _, _) in self.paths.items():
            self.basins[cycle][start] = distance

    def summary(self):
        yield "cycle,period,basin,max_distance,total_distance,initial_distance".split(",")
        for cycle, distances in sorted(self.basins.items()):
            length = len(self.paths[cycle][3])
            yield [cycle, length, len(distances), max(distances.values()),
                   sum(distances.values()), distances.get(self.initial, "")]

    def states(self):
        yield ["state", "next", "cycle", "distance", "entry"]
        for state, following in sorted(self.successors.items()):
            cycle, distance, entry, _, _ = self.paths[state]
            yield [state, following, cycle, distance, entry]

    def cycles(self):
        yield ["cycle", "offset", "state", "next"]
        for cycle in sorted(self.basins):
            for i, state in enumerate(self.paths[cycle][3]):
                yield [cycle, i, state, self.successors[state]]

    def orbit(self, start):
        yield ["step", "time_ns", "state", "distance", "entry"]
        for i, state in enumerate(self.paths[start][4]):
            time = self.first + (i - 1) * self.period if i else 0
            _, distance, entry, _, _ = self.paths[state]
            yield [i, time, state, distance, entry]


def rom_graph(table, init, falling):
    width = (len(table) - 1).bit_length()
    assert 1 << width == len(table)
    words = [format(i, f"0{width}b") for i in range(len(table))]
    outputs = [words[i] for i in table]
    direction = "falling" if falling else "rising"
    net = f"""clock tick 3/5 first 11
input load 1
rom following state {' '.join(outputs)}
dff state following tick init {init} edge {direction} enable load
probe state
"""
    return net, Graph(dict(zip(words, outputs)), init, 16 if falling else 11, 8)


def mixed_graph():
    # z is declared first but samples last. Both rising registers read
    # their old inputs together. Only then does the falling word update.
    net = """clock tick 7/2 first 3
input write_en 1
input clear 0
gate az XOR b z[1]
gate bz XOR a z[0]
gate tail XOR a z[0]
gate zz CAT z[0] tail
dff z zz tick init 10 edge falling enable write_en
dff a az tick init 1 reset clear 0
dff b bz tick init 0
probe z a b
"""
    successors = {}
    for high, low, a, b in itertools.product(range(2), repeat=4):
        before = f"{high}{low}{a}{b}"
        a, b = b ^ high, a ^ low
        successors[before] = f"{low}{a ^ low}{a}{b}"
    return net, Graph(successors, "1010", 5, 9)


class Basins(unittest.TestCase):
    def check(self, net, rows, *flags, code=0):
        p = subprocess.run([EXE, "basins", "-", *flags, "--stats"], input=net,
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, code, f"{flags}\n{net}\n{p.stderr}")
        self.assertTrue(p.stderr.strip())
        if "--quiet" in flags:
            self.assertEqual(p.stdout, "")
        else:
            actual = list(csv.reader(io.StringIO(p.stdout), strict=True))
            self.assertEqual(actual, [list(map(str, row)) for row in rows])

    def compare(self, net, graph):
        self.check(net, graph.summary())
        self.check(net, graph.states(), "--states")
        self.check(net, graph.cycles(), "--cycles")
        if "x" not in graph.initial:
            self.check(net, graph.orbit(graph.initial), "--orbit", "initial")
        # Select a longest transient even if its component is unreachable
        # from the declared initial state.
        start = max(graph.paths, key=lambda s: graph.paths[s][1])
        self.check(net, graph.orbit(start), "--orbit", start)

    def test_random_functional_graphs(self):
        for seed in range(10):
            width = 1 + seed % 5
            rng = random.Random(600 + seed)
            table = [rng.randrange(1 << width) for _ in range(1 << width)]
            init = format(rng.randrange(len(table)), f"0{width}b")
            with self.subTest(seed=seed, width=width):
                self.compare(*rom_graph(table, init, seed % 2 == 1))

    def test_noncanonical_entry_and_unknown_initial_state(self):
        # 0 -> 5 -> 6 -> 2 -> 7 -> 6. Entry 6 differs from cycle ID 2.
        # Other states reach self-loop 1 or the 3 <-> 4 component.
        table = [5, 1, 7, 4, 3, 6, 2, 6]
        for initial in ("000", "111", "1x0"):
            with self.subTest(initial=initial):
                net, graph = rom_graph(table, initial, True)
                self.compare(net, graph)
                self.check(net, graph.orbit("111"), "--orbit", "111")
                self.check(net, graph.summary(), "--converge", "001", code=1)

    def test_mixed_clock_cycle(self):
        net, graph = mixed_graph()
        self.compare(net, graph)
        for start in ("0000", "0110", "1101", "1111"):
            self.check(net, graph.orbit(start), "--orbit", start)

    def test_universal_convergence_and_limits(self):
        # State 6 is the only fixed point and the end of every chain.
        net, graph = rom_graph([1, 2, 3, 6, 3, 7, 6, 2], "101", False)
        self.compare(net, graph)
        self.check(net, graph.summary(), "--converge", "110")
        self.check(net, graph.summary(), "--converge", "010", "--quiet", code=1)
        # A single global basin with period > 1 is not convergence.
        ring, cycle = rom_graph([1, 3, 0, 2], "10", False)
        self.check(ring, cycle.summary(), "--converge", "00", code=1)
        for flag in ("--max-states", "--max-work"):
            with self.subTest(flag=flag):
                self.check(net, [], flag, "1", code=2)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/basin_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
