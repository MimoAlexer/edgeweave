"""Black-box crossing tests using forward enumeration from every register."""

from collections import defaultdict
import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


HEADER = "launch_clock,capture_clock,source,capture,logic_stages,sample_stages,path".split(",")


def enumerate_rows(gates, flops):
    """Follow every combinational route; rank ties by pins in reverse order."""
    fanout, receivers = defaultdict(list), defaultdict(list)
    for gate, pins in gates.items():
        for position, pin in enumerate(pins):
            fanout[pin].append((gate, position))
    for capture, (data, _) in flops.items():
        receivers[data].append(capture)

    candidates = defaultdict(list)
    for source, (_, launch) in flops.items():
        stack = [([source], [])]
        while stack:
            route, positions = stack.pop()
            tail = route[-1]
            for capture in receivers[tail]:
                if launch != flops[capture][1]:
                    candidates[capture, source].append((len(positions), positions[::-1], route))
            for gate, pin in fanout[tail]:
                stack.append((route + [gate], positions + [pin]))

    rows = []
    for (capture, source), alternatives in sorted(candidates.items()):
        logic, _, path = min(alternatives)
        clock = flops[capture][1]
        chain = [capture]
        while not fanout[chain[-1]] and len(receivers[chain[-1]]) == 1:
            following = receivers[chain[-1]][0]
            if following in chain or flops[following][1] != clock:
                break
            chain.append(following)
        rows.append([flops[source][1], clock, source, capture, str(logic), str(len(chain)),
                     " -> ".join(path + [capture + ".D"])])
    return rows


def network(seed):
    rng = random.Random(seed)
    lines = ["clock fast 2", "clock slow 5", "input ext 0", "input pad x"]
    names = ["pad", "fast", "ext"] + [f"q{i}" for i in range(7)]
    gates = {}
    for i in range(16):
        name = f"g{i}"
        op = rng.choice(["XOR", "NOT", "MUX", "AND", "OR"])
        pins = rng.sample(names, {"NOT": 1, "MUX": 3}.get(op, 2))
        if i and i % 3:
            pins[0] = names[-1]
        gates[name] = pins
        lines.append(f"gate {name} {op} {' '.join(pins)} after {rng.randrange(8)}")
        names.append(name)
    flops = {}
    for i, clk in enumerate(["fast", "slow", "ext", "fast", "slow", "ext", "fast"]):
        flops[f"q{i}"] = (f"g{15 - i}" if i < 6 else "pad", clk)
    # The receiver chain is sometimes interrupted by another consumer.
    flops.update({"r0": ("q0", "slow"), "r1": ("r0", "slow"), "r2": ("r1", "slow")})
    if seed % 3 == 1:
        flops["branch"] = ("r0", "slow")
    if seed % 3 == 2:
        gates["tap"] = ["r1"]
        lines.append("gate tap BUF r1")
    for name, (data, clock) in flops.items():
        lines.append(f"dff {name} {data} {clock} init 0 after {rng.randrange(5)}")
    rng.shuffle(lines)
    lines.extend(["probe pad", "until 50"])
    return "\n".join(lines) + "\n", enumerate_rows(gates, flops)


class Crossings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave crossings ")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "clock domains.ew"

    def verify(self, net, rows, *options):
        self.path.write_text(net, encoding="ascii")
        result = subprocess.run([EXE, "crossings", self.path, *options], capture_output=True,
                                text=True, timeout=10)
        if "--from" in options:
            rows = [r for r in rows if r[0] == options[options.index("--from") + 1]]
        if "--to" in options:
            rows = [r for r in rows if r[1] == options[options.index("--to") + 1]]
        if "--signals" in options:
            selected = options[options.index("--signals") + 1].split(",")
            rows = [r for r in rows if r[3] in selected]
        fail = "--fail-on-crossing" in options and bool(rows)
        if "--min-stages" in options:
            threshold = int(options[options.index("--min-stages") + 1])
            fail = fail or any(int(r[5]) < threshold for r in rows)
        self.assertEqual(result.returncode, int(fail), f"{options!r}\n{result.stderr}")
        if "--quiet" in options:
            self.assertEqual(result.stdout, "")
        else:
            actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
            self.assertEqual(actual, [HEADER, *rows])
        if "--stats" in options:
            self.assertRegex(result.stderr, r"\d+")

    def test_random_forward_enumeration(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                net, rows = network(seed)
                self.verify(net, rows)
                self.verify(net, rows, "--signals", "r0,q1,q2", "--from", "fast", "--min-stages", "2")
                self.verify(net, rows, "--to", "ext", "--fail-on-crossing")
                self.verify(net, rows, "--signals", "r0", "--min-stages", "3")

    def test_shortest_and_tied_routes(self):
        # The shorter route wins despite a much larger delay. Two equal-length
        # routes from s2 reach pick. Its first data pin wins over the second.
        net = """clock slow 7
clock fast 2
input pad 0
dff s1 pad slow init 0
dff s2 pad slow init 0
dff local pad fast init 0
gate longA BUF s1
gate longB BUF longA
gate longC BUF longB
gate short NOT s1 after 50
gate tie_z BUF s2 after 3
gate tie_a NOT s2
gate pick MUX short tie_z tie_a
gate out OR longC pick
gate merge XOR out local
dff q merge fast init 0
until 10
"""
        rows = [
            ["slow", "fast", "s1", "q", "4", "1", "s1 -> short -> pick -> out -> merge -> q.D"],
            ["slow", "fast", "s2", "q", "4", "1", "s2 -> tie_z -> pick -> out -> merge -> q.D"],
        ]
        self.verify(net, rows, "--stats")
        self.verify(net, rows, "--fail-on-crossing", "--quiet", "--stats")
        self.verify(net, rows, "--to", "slow", "--fail-on-crossing")

    def test_independent_domains_and_local_feedback(self):
        # Two clocks alone do not constitute a crossing. Feedback wholly inside
        # one domain must terminate at its registers, even with single consumers.
        net = """clock alpha 2
clock beta 3
input pad 1
dff hold hold alpha init 0
dff first second alpha init 1
dff second first alpha init 0
gate sampled NOT pad
dff remote sampled beta init 0
until 8
"""
        self.verify(net, [], "--fail-on-crossing")
        self.verify(net, [], "--min-stages", "3", "--stats")

    def test_chain_stops_at_branch_tap_or_clock_change(self):
        net = """clock src 2
clock dst 3
clock other 5
input pin 0
dff start pin src init 0
dff clean start dst init 0
dff clean_b clean dst init 0
dff clean_c clean_b dst init 0
dff branch start dst init 0
dff b1 branch dst init 0
dff b2 branch dst init 0
dff tap start dst init 0
dff t2 tap dst init 0
gate visible NOT tap
dff handoff start dst init 0
dff relay handoff other init 0
probe clean
until 5
"""
        rows = [
            ["src", "dst", "start", "branch", "0", "1", "start -> branch.D"],
            ["src", "dst", "start", "clean", "0", "3", "start -> clean.D"],
            ["src", "dst", "start", "handoff", "0", "1", "start -> handoff.D"],
            ["dst", "other", "handoff", "relay", "0", "1", "handoff -> relay.D"],
            ["src", "dst", "start", "tap", "0", "1", "start -> tap.D"],
        ]
        self.verify(net, rows)
        self.verify(net, rows, "--signals", "clean", "--min-stages", "3")
        self.verify(net, rows, "--signals", "clean", "--min-stages", "4")
        self.verify(net, rows, "--signals", "tap,clean,branch", "--min-stages", "2")
        self.verify(net, rows, "--from", "src", "--to", "other", "--fail-on-crossing")
        self.verify(net, rows, "--from", "dst", "--to", "other", "--fail-on-crossing")
        self.verify(net, rows, "--signals", "clean_b,clean_c", "--quiet", "--stats", "--min-stages", "2")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/crossings.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
