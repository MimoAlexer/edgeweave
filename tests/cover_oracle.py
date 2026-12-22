"""Path-specific rule coverage by explicit breadth-first enumeration."""

from collections import deque
import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


LABEL = {"q": "q[1:0]", "r": "r", "ctl": "ctl[1:0]", "d": "d"}


def mux(select, a, b):
    if select == "x":
        return "".join(l if l == r else "x" for l, r in zip(a, b))
    return a if select == "0" else b


class Machine:
    def __init__(self, seed, ctl="10"):
        rng = random.Random(5400 + seed)
        self.first = rng.randrange(1, 12)
        self.low, self.high = rng.sample(range(1, 7), 2)
        self.tap = rng.randrange(2)
        self.invert = rng.randrange(2)
        self.reset = rng.choice(["00", "01"])
        self.initial = ("00", "0")
        self.defaults = {"ctl": ctl, "d": "0"}
        self.edge = dict(zip(("q", "r"), ("11", "00", "10", "01")[seed % 4]))
        self.mixed = self.edge["q"] != self.edge["r"]
        sign = {"0": "falling", "1": "rising"}
        self.lines = [
            f"clock tick {self.low}/{self.high} first {self.first}",
            f"input ctl {ctl}", "input d 0", "gate nd NOT d", "gate joined CAT q r",
            f"gate serial {'XNOR' if self.invert else 'XOR'} q[{self.tap}] d",
            "gate shifted CAT q[0] serial",
            f"dff q shifted tick init 00 edge {sign[self.edge['q']]} "
            f"enable ctl[1] reset ctl[0] {self.reset}",
            f"dff r q[1] tick init 0 edge {sign[self.edge['r']]}",
        ]

    def clock(self, index):
        phase = str(1 - index % 2) if self.mixed else self.edge["q"]
        periods = index // 2 if self.mixed else index
        return self.first + periods * (self.low + self.high) + (self.high if phase == "0" else 0), phase

    def transition(self, state, bits, level):
        q, r = state
        ctl, d = bits["ctl"], bits["d"]
        tap = q[1 - self.tap]
        serial = "x" if "x" in (tap, d) else str(int(d) ^ int(tap) ^ self.invert)
        shifted = q[1] + serial
        before = {"q": q, "r": r, "q[1]": q[0], "q[0]": q[1], "d": d, "tick": level,
                  "nd": {"0": "1", "1": "0", "x": "x"}[d], "ctl": ctl, "ctl[1]": ctl[0],
                  "ctl[0]": ctl[1], "serial": serial, "joined": q + r, "shifted": shifted}
        data = mux(ctl[1], mux(ctl[0], q, shifted), self.reset)
        return before, (data if self.edge["q"] == level else q, q[0] if self.edge["r"] == level else r)


def root(name):
    return name.split("[")[0]


def netlist(machine, rules):
    lines = machine.lines.copy()
    for anchor, target, pattern, guard in rules:
        line = f"sampled {anchor} {target} {pattern}" if pattern else f"sample_known {anchor} {target}"
        lines.append(line + (" when " + guard if guard else ""))
    return "\n".join(lines) + "\n"


def search(machine, rules, names, ternary, limit):
    anchors = list(dict.fromkeys(root(rule[0]) for rule in rules))
    header = ["time_ns", *("drive." + LABEL[k] for k in names),
              *("expect." + LABEL[k] for k in anchors)]

    def row(time, drive, state):
        q = dict(zip(("q", "r"), state))
        return [str(time), *(drive[k] for k in names), *(q[k] for k in anchors)]

    alphabet = "01x" if ternary else "01"
    words = [list(map("".join, itertools.product(alphabet, repeat=len(machine.defaults[k]))))
             for k in names]
    drives = [dict(machine.defaults, **dict(zip(names, bits))) for bits in itertools.product(*words)]
    needed = frozenset(range(len(rules)))
    visited = {(machine.initial, "0", needed)}
    queue = deque([(machine.initial, needed, [row(0, machine.defaults, machine.initial)])])
    while queue:
        state, missing, history = queue.popleft()
        depth = len(history) - 1
        if limit is not None and depth == limit:
            return "bounded", []
        time, phase = machine.clock(depth)
        for drive in drives:
            values, after = machine.transition(state, drive, phase)
            witnessed = set()
            # Previously covered rules can still invalidate this very path.
            for i, (anchor, target, pattern, guard) in enumerate(rules):
                if machine.edge[root(anchor)] != phase:
                    continue
                active = values[guard] if guard else "1"
                if active == "0":
                    continue
                word = values[target]
                matches = ("x" not in word if pattern is None else
                           all(p == "?" or p == b for p, b in zip(pattern, word)))
                if not matches or active == "x":
                    break
                witnessed.add(i)
            else:
                left = missing - witnessed
                if not left:
                    return "covered", [header, *history, row(time, drive, after)]
                key = (after, phase if machine.mixed else "0", left)
                if key not in visited:
                    visited.add(key)
                    queue.append((after, left, history + [row(time, drive, after)]))
    return "impossible", []


class Cover(unittest.TestCase):
    def cli(self, net, args, outcome, table):
        p = subprocess.run([EXE, "verify", "-", "--cover", "--stats", *args],
                           input=net, text=True, capture_output=True, timeout=12)
        self.assertEqual(p.returncode, int(outcome != "covered"), f"{net}\n{args}\n{p.stderr}")
        self.assertRegex(p.stderr, rf"\bresult={outcome}\b")
        if not table or "--quiet" in args:
            self.assertEqual(p.stdout, "")
        else:
            self.assertEqual(list(csv.reader(io.StringIO(p.stdout), strict=True)), table)
        return p.stdout

    def compare(self, machine, rules, names=None, ternary=False, limit=None, quiet=False):
        args = []
        if names is None:
            names = list(machine.defaults)
        else:
            args += ["--inputs", ",".join(names)] if names else ["--fixed"]
        if ternary:
            args.append("--ternary")
        if limit is not None:
            args += ["--depth", str(limit)]
        if quiet:
            args.append("--quiet")
        net = netlist(machine, rules)
        outcome, table = search(machine, rules, names, ternary, limit)
        text = self.cli(net, args, outcome, table)
        if table and not quiet:
            with tempfile.TemporaryDirectory(prefix="edgeweave cover ") as folder:
                path = Path(folder) / "passing path.csv"
                path.write_text(text, encoding="ascii")
                replay = subprocess.run([EXE, "run", "-", "--vectors", path, "--until", table[-1][0],
                                         "--stats", "--quiet"], input=net,
                                        text=True, capture_output=True, timeout=10)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertRegex(replay.stderr, r"\bfailures=0\b")
        return outcome

    def test_opposite_guards_revisit_identical_storage(self):
        rules = [("q[1]", "d", "0", "nd"), ("q[0]", "d", "1", "d")]
        for seed in range(4):
            with self.subTest(seed=seed):
                m = Machine(seed, ctl="00")
                # With enable low and reset low, neither register ever changes.
                # Both d values must still be tried on different q edges.
                target = (2, 2, 3, 4)[seed]
                self.assertEqual(self.compare(m, rules, ["d"], limit=target - 1), "bounded")
                self.assertEqual(self.compare(m, rules, ["d"], limit=target), "covered")
                self.assertEqual(self.compare(m, rules, [], quiet=True), "impossible")
        self.compare(Machine(0, "00"), rules, ["d"], ternary=True, quiet=True)

    def test_separate_paths_do_not_combine(self):
        # first is asserted only on the first edge. The input chooses which
        # rule can ever trigger. The union across branches covers both.
        net = """clock tick 2
input d 0
const one 1
dff used one tick init 0
gate first NOT used
gate nd NOT d
gate low AND first nd
gate high AND first d
sample_known used d when low
sampled used d 1 when high
"""
        self.cli(net, [], "impossible", [])

    def test_passing_edges_only(self):
        machine = Machine(0, ctl="00")
        exclusive = [("q", "d", "0", None), ("r", "tick", "1", "d")]
        self.assertEqual(self.compare(machine, exclusive, ["d"]), "impossible")
        unknown = [("q[0]", "d", "x", None)]
        self.assertEqual(self.compare(machine, unknown, ["d"]), "impossible")
        self.assertEqual(self.compare(machine, unknown, ["d"], ternary=True), "covered")
        # A wildcard never excuses an unknown guard on the same edge.
        unknown.append(("r", "tick", "?", "d"))
        self.assertEqual(self.compare(machine, unknown, ["d"], ternary=True), "impossible")
        self.assertEqual(self.compare(machine, [("r", "tick", "1", None),
                                                ("q", "q", None, "nd")], []), "covered")

    def test_generated_search_and_replay(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                machine = Machine(seed)
                rng = random.Random(733 + seed)
                rules = [("r", "d", None, "nd"), ("q[0]", "q", "?1", "q[0]"),
                         ("q", "serial", "?", "d"), ("r", "joined", None, "q[1]"),
                         ("q[1]", "d", rng.choice("01"), "r")]
                rng.shuffle(rules)
                self.compare(machine, rules)
                self.compare(machine, rules, ["d"], ternary=True)
                self.compare(machine, rules, ["d", "ctl"], limit=3)
                if seed < 4:
                    self.compare(machine, rules, ["d", "ctl"], ternary=machine.mixed)

    def test_limits_do_not_claim_impossibility(self):
        rules = [("q", "d", "0", "nd"), ("q", "d", "1", "d")]
        net = netlist(Machine(0, "00"), rules)
        for option in ("--max-cases", "--max-states", "--max-transitions"):
            with self.subTest(option=option):
                result = subprocess.run([EXE, "verify", "-", "--cover", "--inputs", "d", option, "1"],
                                        input=net, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/cover_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
