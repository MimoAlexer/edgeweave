"""Check timing --edges by exhaustively sensitizing individual gate arcs."""

import csv
from functools import lru_cache
import io
from itertools import accumulate, product
from operator import xor
from pathlib import Path
import random
import subprocess
import sys
import unittest


HEADER = "type,endpoint,edge,source,source_edge,launch_clock,capture_clock,delay_ns,stages,path".split(",")
EDGES = ("rise", "fall")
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


@lru_cache(None)
def polarities(op, pin):
    """Toggle one pin under every local side-input assignment, even on constants."""
    fn = LOGIC[op]
    inverted = set()
    for others in product((False, True), repeat=fn.__code__.co_argcount - 1):
        low, high = (fn(*others[:pin], bit, *others[pin:]) for bit in (False, True))
        if low != high:
            inverted.add(int(low))
    return sorted(inverted)


def routes(node, gates):
    """Yield every source-to-node path and its gate pin indices, without pruning."""
    if node not in gates:
        yield [node], []
        return
    for i, parent in enumerate(gates[node][1]):
        for path, pins in routes(parent, gates):
            yield path + [node], pins + [i]


def alternatives(node, gates, flops):
    for path, pins in routes(node, gates):
        inputs = [polarities(gates[name][0], pin) for name, pin in zip(path[1:], pins)]
        start = flops[path[0]][2] if path[0] in flops else 0
        for steps in product((0, 1), *inputs):
            edges = list(accumulate(steps, xor))
            delay = start + sum(gates[name][2][edge] for name, edge in zip(path[1:], edges[1:]))
            # Compare the closest pin first, then the direction at that pin,
            # and only then move to the next gate toward the source.
            tie = tuple(zip(pins, edges))[::-1]
            yield edges[-1], -delay, tie, path, edges[0]


def report(gates, flops, endpoints, captures=False):
    rows = []
    for endpoint in endpoints:
        target, capture = flops[endpoint][:2] if captures else (endpoint, "")
        candidates = list(alternatives(target, gates, flops))
        for edge in (0, 1):
            _, delay, _, path, start = min(item for item in candidates if item[0] == edge)
            source = path[0]
            launch = flops[source][1] if source in flops else ""
            display = path + ([endpoint + ".D"] if captures else [])
            rows.append(["capture" if captures else "probe", endpoint, EDGES[edge], source,
                         EDGES[start], launch, capture, str(-delay), str(len(path) - 1),
                         " -> ".join(display)])
    return sorted(rows, key=lambda row: (-int(row[7]), row[1], EDGES.index(row[2])))


def network(seed):
    rng = random.Random(4400 + seed)
    lines = ["clock clk 2", "clock slow 5", "const zero 0", "input a x", "input b 1"]
    flops = {"q": ("g10", "clk", seed % 4), "hold": ("g9", "slow", 3)}
    names = ["clk", "slow", "zero", "a", "b", *flops]
    gates = {}
    ops = list(LOGIC)
    rng.shuffle(ops)
    for i, op in enumerate(ops + ["MUX", "XOR"]):
        name = f"g{i}"
        pins = rng.sample(names, LOGIC[op].__code__.co_argcount)
        if i and i % 3:
            pins[0] = names[-1]
        delay = rng.choice([(0, 0), (2, 2), (1, 5), (5, 1), (4, 6), (6, 4)])
        gates[name] = op, pins, delay
        mode = " transport" if i % 2 and delay[0] else ""
        lines.append(f"gate {name} {op} {' '.join(pins)} after {delay[0]}/{delay[1]}{mode}")
        names.append(name)
    for q, (data, clock, delay) in flops.items():
        lines.append(f"dff {q} {data} {clock} init 0 after {delay}")
    rng.shuffle(lines)
    probes = rng.sample(names, 8)
    lines.extend(["probe " + " ".join(probes), "until 20"])
    return "\n".join(lines) + "\n", gates, flops, names, probes


class EdgeTiming(unittest.TestCase):
    def verify(self, net, expected, *opts):
        result = subprocess.run([EXE, "timing", "-", "--edges", *opts], input=net,
                                text=True, capture_output=True, timeout=10)
        limit = int(opts[opts.index("--top") + 1]) if "--top" in opts else 10
        violations = 0
        if "--budget" in opts:
            budget = int(opts[opts.index("--budget") + 1])
            violations = sum(int(row[7]) > budget for row in expected)
        self.assertEqual(result.returncode, int(violations > 0), f"{opts}\n{result.stderr}")
        if "--quiet" in opts:
            self.assertEqual(result.stdout, "")
        else:
            got = list(csv.reader(io.StringIO(result.stdout), strict=True))
            self.assertEqual(got, [HEADER, *expected[:limit]])
        if "--stats" in opts:
            self.assertRegex(result.stderr, rf"\bviolations={violations}\b")

    def test_local_ties_and_non_unate_branches(self):
        net = """clock clk 2
input z 0
const zero 0
gate red BUF z after 2/7
gate blue NOT red after 3/1
gate cold BUF zero after 7/3
gate tie XOR red cold after 1/1
gate sel MUX blue red cold after 2/4
gate data MUX zero red cold after 2/4
dff q sel clk init 0 after 4
gate dup XNOR q z after 3/3
probe tie data sel dup
until 10
"""
        # red.fall and cold.rise tie at 7. XOR prefers pin 0 even when
        # it falls. At dup, either direction of q costs 4, so rise wins.
        # The constant select at data does not prune the cold arm.
        expected = [
            ["probe", "sel", "fall", "z", "fall", "", "", "14", "3", "z -> red -> blue -> sel"],
            ["probe", "sel", "rise", "z", "fall", "", "", "12", "3", "z -> red -> blue -> sel"],
            ["probe", "data", "fall", "z", "fall", "", "", "11", "2", "z -> red -> data"],
            ["probe", "data", "rise", "zero", "rise", "", "", "9", "2", "zero -> cold -> data"],
            ["probe", "tie", "rise", "z", "fall", "", "", "8", "2", "z -> red -> tie"],
            ["probe", "tie", "fall", "z", "fall", "", "", "8", "2", "z -> red -> tie"],
            ["probe", "dup", "rise", "q", "rise", "clk", "", "7", "1", "q -> dup"],
            ["probe", "dup", "fall", "q", "rise", "clk", "", "7", "1", "q -> dup"],
        ]
        self.verify(net, expected, "--budget", "14")
        self.verify(net, expected, "--budget", "7", "--top", "1", "--stats")
        self.verify(net, expected, "--budget", "8", "--quiet", "--stats")

    def test_all_paths_and_polarities(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                net, gates, flops, names, probes = network(seed)
                self.verify(net, report(gates, flops, probes))
                self.verify(net, report(gates, flops, names), "--signals", ",".join(reversed(names)),
                            "--top", "64", "--budget", "8")
                self.verify(net, report(gates, flops, flops, True), "--captures",
                            "--top", "3", "--budget", "10")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/edge_timing.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
