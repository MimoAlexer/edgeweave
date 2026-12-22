"""Black-box timing checks by enumerating every upstream path in small DAGs."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


HEADER = "type,endpoint,source,launch_clock,capture_clock,delay_ns,stages,path".split(",")


def paths(node, gates):
    # Keep all alternatives, including reconvergent paths. Ordered depth-first
    # traversal visits the first pin first at every fork, resolving ties.
    if node not in gates:
        yield [node]
        return
    for pin in gates[node][0]:
        for route in paths(pin, gates):
            yield route + [node]


def enumerate_rows(gates, flops, endpoints, capture=False):
    def latency(route):
        launch = flops[route[0]][2] if route[0] in flops else 0
        return launch + sum(gates[name][1] for name in route[1:])

    rows = []
    for endpoint in endpoints:
        target = flops[endpoint][0] if capture else endpoint
        route = max(paths(target, gates), key=latency)
        source = route[0]
        launch_clk = flops[source][1] if source in flops else ""
        capture_clk = flops[endpoint][1] if capture else ""
        display = route + ([endpoint + ".D"] if capture else [])
        rows.append(["capture" if capture else "probe", endpoint, source, launch_clk, capture_clk,
                     str(latency(route)), str(len(route) - 1), " -> ".join(display)])
    return sorted(rows, key=lambda row: (-int(row[5]), row[1]))


def network(seed):
    rng = random.Random(seed)
    lines = ["clock fast 3", "clock slow 7", "input ext 0", "input a 1", "input b x"]
    names = ["fast", "slow", "ext", "a", "b", "q0", "q1", "q2", "q3"]
    gates = {}
    for i in range(16):
        name = f"g{i}"
        op = rng.choice(["MUX", "XOR", "OR", "AND", "NAND", "NOT"])
        arity = {"MUX": 3, "NOT": 1}.get(op, 2)
        pins = rng.sample(names, arity)
        if i and i % 3:
            pins[0] = names[-1]
        delay = rng.choice([0, 0, 1, 2, 3, 5])
        lines.append(f"gate {name} {op} {' '.join(pins)} after {delay}")
        gates[name] = (pins, delay)
        names.append(name)
    flops = {}
    for i, clock in enumerate(["fast", "slow", "ext", "fast"]):
        q, data, delay = f"q{i}", f"g{15 - i}", rng.randrange(6)
        flops[q] = (data, clock, delay)
        lines.append(f"dff {q} {data} {clock} init 0 after {delay}")
    rng.shuffle(lines)
    probes = names if seed % 2 == 0 else rng.sample(names, 12)
    if seed % 2:
        lines.append("probe " + " ".join(probes))
    lines.append("until 20")
    return "\n".join(lines) + "\n", gates, flops, names, probes


class Paths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave paths ")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "timing input.ew"

    def verify(self, net, rows, *options):
        self.path.write_text(net, encoding="ascii")
        result = subprocess.run([EXE, "timing", self.path, *options], text=True,
                                capture_output=True, timeout=10)
        code = 0
        if "--budget" in options:
            budget = int(options[options.index("--budget") + 1])
            code = int(any(int(row[5]) > budget for row in rows))
        self.assertEqual(result.returncode, code, f"{options!r}\n{result.stderr}")
        if "--quiet" in options:
            self.assertEqual(result.stdout, "")
        else:
            top = int(options[options.index("--top") + 1]) if "--top" in options else 10
            actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
            self.assertEqual(actual, [HEADER, *rows[:top]])
        if "--stats" in options:
            self.assertRegex(result.stderr, r"\d+")

    def test_all_upstream_paths(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                net, gates, flops, names, probes = network(seed)
                self.verify(net, enumerate_rows(gates, flops, probes))
                self.verify(net, enumerate_rows(gates, flops, names),
                            "--signals", ",".join(reversed(names)), "--top", "50")
                self.verify(net, enumerate_rows(gates, flops, flops, True), "--captures")
                chosen = ["q3", "q1"]
                self.verify(net, enumerate_rows(gates, flops, chosen, True),
                            "--captures", "--signals", ",".join(chosen), "--top", "1", "--budget", "7")

    def test_ties_follow_pin_order_then_sort_endpoints(self):
        # Equal delay despite different stage counts. The chosen source also
        # changes when only the order of the two data pins is reversed.
        net = """input a 0
input z 1
gate late BUF z after 4
gate mid NOT a after 1
gate early NOT mid after 3
gate out2 AND late early after 2
gate out10 AND early late after 2
gate Z MUX late early mid after 2
probe out2 out10 Z
"""
        rows = [
            ["probe", "Z", "z", "", "", "6", "2", "z -> late -> Z"],
            ["probe", "out10", "a", "", "", "6", "3", "a -> mid -> early -> out10"],
            ["probe", "out2", "z", "", "", "6", "2", "z -> late -> out2"],
        ]
        self.verify(net, rows, "--budget", "6", "--stats")
        self.verify(net, rows, "--budget", "5", "--top", "2")
        self.verify(net, rows, "--budget", "5", "--quiet", "--stats")

    def test_launch_and_capture_boundaries(self):
        net = """clock launch 2
clock receive 7
input pad 0
gate from_pad BUF pad after 20
dff route from_pad launch init 0 after 5
gate link NOT route after 4
dff hold link receive init 1 after 7
dff direct hold receive init 0 after 2
dff feedback feedback launch init 1 after 4
probe pad
until 12
"""
        rows = [
            ["capture", "route", "pad", "", "launch", "20", "1", "pad -> from_pad -> route.D"],
            ["capture", "hold", "route", "launch", "receive", "9", "1", "route -> link -> hold.D"],
            ["capture", "direct", "hold", "receive", "receive", "7", "0", "hold -> direct.D"],
            ["capture", "feedback", "feedback", "launch", "launch", "4", "0", "feedback -> feedback.D"],
        ]
        self.verify(net, rows, "--captures", "--budget", "19")
        self.verify(net, rows[1:3], "--captures", "--signals", "direct,hold", "--budget", "9")
        self.verify(net, rows[1:3], "--captures", "--signals", "hold,direct", "--budget", "8", "--quiet")
        self.verify(net, [["probe", "pad", "pad", "", "", "0", "0", "pad"]])
        self.verify(net, [["probe", "route", "route", "launch", "", "5", "0", "route"]],
                    "--signals", "route", "--budget", "5")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/paths.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
