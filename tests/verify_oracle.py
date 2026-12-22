"""Independent exhaustive product search for sampled safety properties."""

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


LABEL = {"ctl": "ctl[1:0]", "d": "d", "q": "q[2:0]", "r": "r"}


def choose(select, old, new):
    if select == "x":
        return "".join(a if a == b else "x" for a, b in zip(old, new))
    return new if select == "1" else old


class Circuit:
    def __init__(self, seed, initial="000", control="10", data="1"):
        rng = random.Random(5300 + seed)
        self.low, self.high = rng.sample(range(1, 8), 2)
        self.first = rng.randint(1, 18)
        self.initial = (initial, "0")
        self.defaults = {"ctl": control, "d": data}
        self.edges = dict(zip(("q", "r"), ("11", "00", "10", "01")[seed % 4]))
        self.mixed = self.edges["q"] != self.edges["r"]
        self.tap = rng.choice(["q[0]", "q[1]", "r"])
        self.invert = rng.randrange(2)
        self.reset = rng.choice(["000", "001"])
        direction = {"1": "rising", "0": "falling"}
        self.lines = [
            f"clock tick {self.low}/{self.high} first {self.first}",
            f"input ctl {control}", f"input d {data}", "const never 0",
            f"gate serial {'XNOR' if self.invert else 'XOR'} d {self.tap}",
            "gate pushed CAT q[1:0] serial", "gate pair CAT q r",
            f"dff q pushed tick init {initial} edge {direction[self.edges['q']]} "
            f"enable ctl[1] reset ctl[0] {self.reset}",
            f"dff r q[2] tick init 0 edge {direction[self.edges['r']]}",
            "probe q r",
        ]

    def edge(self, depth):
        # Count every half-cycle only when both polarities are active.
        cycle = (depth - 1) // 2 if self.mixed else depth - 1
        level = str(depth % 2) if self.mixed else self.edges["q"]
        time = self.first + cycle * (self.low + self.high)
        return level, time + (self.high if level == "0" else 0)

    def step(self, state, level, drive):
        q, r = state
        ctl, d = drive["ctl"], drive["d"]
        values = dict(drive, tick=level, q=q, r=r, pair=q + r, never="0")
        for key in ("ctl", "q"):
            for i, bit in enumerate(reversed(values[key])):
                values[f"{key}[{i}]"] = bit
        tap = values[self.tap]
        serial = "x" if "x" in (tap, d) else str(int(tap) ^ int(d) ^ self.invert)
        values["serial"] = serial
        values["pushed"] = q[1:] + serial
        candidate = choose(ctl[0], q, values["pushed"])
        next_q = choose(ctl[1], candidate, self.reset) if self.edges["q"] == level else q
        next_r = q[0] if self.edges["r"] == level else r
        return values, (next_q, next_r)


def statement(rule):
    anchor, target, pattern, guard = rule
    prefix = f"sampled {anchor} {target} {pattern}" if pattern else f"sample_known {anchor} {target}"
    return prefix + (f" when {guard}" if guard else "")


def witness(history, inputs, anchor):
    header = ["time_ns", *("drive." + LABEL[n] for n in inputs), "expect." + LABEL[anchor]]
    index = ("q", "r").index(anchor)
    return [header] + [[str(t), *(drive[n] for n in inputs), state[index]]
                       for t, drive, state in history]


def search(machine, rules, inputs, ternary, limit):
    radix = "01x" if ternary else "01"
    words = [list(map("".join, itertools.product(radix, repeat=len(machine.defaults[name]))))
             for name in inputs]
    drives = [dict(machine.defaults, **dict(zip(inputs, bits))) for bits in itertools.product(*words)]
    start = (0, machine.defaults, machine.initial)
    queue = deque([(machine.initial, [start])])
    visited = {(machine.initial, "0")}
    enabled = set()
    bounded = False
    while queue:
        state, history = queue.popleft()
        depth = len(history)
        if limit is not None and depth > limit:
            bounded = True
            continue
        level, time = machine.edge(depth)
        for drive in drives:
            before, new_state = machine.step(state, level, drive)
            next_history = history + [(time, drive, new_state)]
            # Inspect every transition, including edges back into visited states.
            for i, (anchor, target, pattern, guard) in enumerate(rules):
                if machine.edges[anchor] != level:
                    continue
                condition = before[guard] if guard else "1"
                if condition == "0":
                    continue
                enabled.add(i)
                bits = before[target]
                good = "x" not in bits if pattern is None else all(
                    p == "?" or p == bit for p, bit in zip(pattern, bits))
                if condition == "x" or not good:
                    return "violation", witness(next_history, inputs, anchor), i
            key = (new_state, level if machine.mixed else "0")
            if key not in visited:
                visited.add(key)
                queue.append((new_state, next_history))
    if len(enabled) != len(rules):
        return "uncovered", [], None
    return ("bounded" if bounded else "verified"), [], None


class Verify(unittest.TestCase):
    def check_cli(self, net, flags, outcome, table):
        result = subprocess.run([EXE, "verify", "-", "--stats", *flags], input=net,
                                text=True, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, int(outcome in ("violation", "uncovered")),
                         f"{flags}\n{net}\n{result.stderr}")
        self.assertRegex(result.stderr, rf"\bresult={outcome}\b")
        if table:
            self.assertRegex(result.stderr, rf"\bdepth={len(table) - 2}\b")
            self.assertRegex(result.stderr, rf"\btime_ns={table[-1][0]}\b")
        if "--quiet" in flags or not table:
            self.assertEqual(result.stdout, "")
        else:
            self.assertEqual(list(csv.reader(io.StringIO(result.stdout), strict=True)), table)
        return result.stdout

    def compare(self, machine, rules, inputs=None, ternary=False, depth=None, quiet=False):
        flags = []
        if inputs is None:
            inputs = tuple(machine.defaults)
        else:
            flags += ["--inputs", ",".join(inputs)] if inputs else ["--fixed"]
        if depth is not None:
            flags += ["--depth", str(depth)]
        if ternary:
            flags.append("--ternary")
        if quiet:
            flags.append("--quiet")
        net = "\n".join(machine.lines + list(map(statement, rules))) + "\n"
        outcome, table, failed = search(machine, rules, inputs, ternary, depth)
        text = self.check_cli(net, flags, outcome, table)
        if table and not quiet:
            end = table[-1][0]
            with tempfile.TemporaryDirectory(prefix="edgeweave verify ") as tmp:
                path = Path(tmp) / "first failure.csv"
                path.write_text(text, encoding="ascii")
                replay = subprocess.run([EXE, "run", "-", "--vectors", path, "--until", end,
                                         "--quiet", "--stats"], input=net, text=True,
                                        capture_output=True, timeout=12)
            self.assertEqual(replay.returncode, 1, replay.stderr)
            line = len(machine.lines) + failed + 1
            self.assertIn(f"line {line}: at {end} ns, sampling ", replay.stderr)
        return outcome

    def test_generated_machines(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                machine = Circuit(seed)
                rules = [("q", "tick", machine.edges["q"], None),
                         ("r", "tick", None, None), ("q", "pair", "????", "r")]
                self.assertEqual(self.compare(machine, rules), "verified")
                # Multi-edge failures require previous q values to propagate to r.
                self.compare(machine, [("r", "r", "0", None),
                                       ("q", "q", "0??", "r")])
                self.compare(machine, [("q", "q", None, None),
                                       ("r", "pair", "????", "q[2]")], ternary=True)
                self.compare(machine, [("q", "q", "0??", "d"),
                                       ("r", "r", "0", None)], inputs=("d",))

    def test_ordering_and_revisited_state(self):
        # Both checks fail for d=1 on the first edge. ctl=00 freezes q.
        # r appears second in the netlist but has the earlier rule.
        m = Circuit(1, control="00")
        rules = [("r", "d", "0", None), ("q", "d", "0", None)]
        for order in (rules, rules[::-1]):
            self.assertEqual(self.compare(m, order, ("d",)), "violation")
        self.compare(m, rules, (), quiet=True)
        self.compare(m, rules, ())
        self.compare(m, [("q", "q", "???", "d")], ("d",), ternary=True)
        self.compare(Circuit(2, initial="0x0", data="x"),
                     [("q", "q", "0x0", None), ("q", "d", None, None)], inputs=("ctl",))

    def test_bounds_and_coverage(self):
        m = Circuit(2)
        invariant = [("q", "q", "0??", None)]
        self.assertEqual(self.compare(m, invariant, depth=1), "bounded")
        self.assertEqual(self.compare(m, invariant, depth=12), "violation")
        self.assertEqual(self.compare(m, [("r", "r", None, None)], depth=1), "uncovered")
        never = [("q", "pushed", None, "never")]
        self.assertEqual(self.compare(m, never), "uncovered")
        self.assertEqual(self.compare(m, never + invariant), "violation")
        # The first rising edge leaves both registers unchanged. Keeping
        # polarity in the visited key is required to test the falling edge.
        frozen = Circuit(2, control="00")
        self.assertEqual(self.compare(frozen, [("r", "r", "1", None)], ()), "violation")

    def test_resource_stops_are_errors(self):
        net = "\n".join(Circuit(0).lines + ["sample_known q tick"]) + "\n"
        for option in ("--max-cases", "--max-transitions", "--max-states"):
            with self.subTest(option=option):
                p = subprocess.run([EXE, "verify", "-", option, "1"], input=net,
                                   capture_output=True, text=True, timeout=10)
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertEqual(p.stdout, "")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/verify_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
