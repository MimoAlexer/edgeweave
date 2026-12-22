"""Black-box cone checks against a level-by-level scan of declared pins."""

import json
from pathlib import Path
import random
import subprocess
import sys
import unittest


def fixture(seed):
    rng = random.Random(seed)
    lines = ["input a 0", "input b x", "clock tick 3", "const one 1", "input unused 0"]
    kinds = dict(a="INPUT", b="INPUT", tick="CLOCK", one="CONST", unused="INPUT")
    edges = []

    def add(name, kind, *args):
        kinds[name] = kind
        if kind == "DFF":
            data, clk, enable, reset = args
            lines.append(f"dff {name} {data} {clk} init 0 enable {enable} reset {reset} 1")
            pins = ("D", "CLK", "EN", "RESET")
        else:
            lines.append(f"gate {name} {kind} " + " ".join(args))
            pins = ("S", "D0", "D1") if kind == "MUX" else ("A", "B")[:len(args)]
        edges.extend((driver, name, pin) for driver, pin in zip(args, pins))

    # A register feedback loop, a self-loop, and repeated drivers on distinct pins.
    add("q", "DFF", "out", "tick", "a", "a")
    add("r", "DFF", "q", "tick", "a", "one")
    add("hold", "DFF", "hold", "b", "b", "b")
    add("side", "MUX", "one", "r", "hold")
    add("start", "MUX", "side", "q", "q")
    add("pair", "AND", "start", "start")
    pool = ["a", "b", "q", "r", "hold", "one", "start", "pair"]
    ops = "BUF NOT AND OR XOR NAND NOR XNOR MUX".split()
    rng.shuffle(ops)
    for i, op in enumerate(ops):
        arity = 1 if op in ("BUF", "NOT") else 3 if op == "MUX" else 2
        drivers = [pool[-1]] + rng.choices(pool, k=arity - 1)
        rng.shuffle(drivers)
        add(f"g{i}", op, *drivers)
        pool.append(f"g{i}")
    add("out", "OR", pool[-1], "q")
    rng.shuffle(lines)
    return "\n".join(lines + ["until 12", ""]), kinds, edges


def oracle(kinds, edges, roots, fanout, depth, through):
    # Scan all declared arcs once per BFS layer. Keep physical wire direction.
    distance = dict.fromkeys(roots, 0)
    frontier = set(roots)
    level, traversed = 0, []
    while frontier and (depth is None or level < depth):
        following = set()
        for source, sink, pin in edges:
            here, other = (source, sink) if fanout else (sink, source)
            if here not in frontier:
                continue
            if not through and kinds[here] == "DFF" and here not in roots:
                continue
            traversed.append((source, sink, pin))
            if other not in distance:
                following.add(other)
        level += 1
        distance.update(dict.fromkeys(following, level))
        frontier = following
    nodes = [(name, d, name in roots, kinds[name]) for name, d in distance.items()]
    return nodes, traversed


class ConeOracle(unittest.TestCase):
    def test_pin_graph(self):
        for seed in (103, 718):
            net, kinds, edges = fixture(seed)
            for fanout in (False, True):
                cases = [
                    (("q",), None, False),
                    (("q", "hold"), None, True),
                    (("g4", "q", "side"), 3, False),
                    (("out", "start", "hold"), 0 if seed == 103 else 1, True),
                ]
                for roots, depth, through in cases:
                    with self.subTest(seed=seed, fanout=fanout, roots=roots, depth=depth):
                        args = [EXE, "cone", "-", "--format", "json", "--signals", ",".join(roots)]
                        if fanout:
                            args.append("--fanout")
                        if through:
                            args.append("--through-registers")
                        if depth is not None:
                            args.extend(["--depth", str(depth)])
                        run = subprocess.run(args, input=net, text=True, capture_output=True, timeout=10)
                        self.assertEqual(run.returncode, 0, run.stderr + "\n" + net)
                        result = json.loads(run.stdout)
                        nodes, arcs = oracle(kinds, edges, roots, fanout, depth, through)
                        for node in result["nodes"]:
                            self.assertIs(type(node["root"]), bool)
                            self.assertIs(type(node["depth"]), int)
                        self.assertCountEqual(
                            [(n["name"], n["depth"], n["root"], n["kind"]) for n in result["nodes"]],
                            nodes)
                        self.assertCountEqual(
                            [(e["from"], e["to"], e["pin"]) for e in result["edges"]], arcs)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/cone_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
