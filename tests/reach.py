"""Reference breadth-first search and replay for the native reach command."""

from collections import deque, namedtuple
import csv
import io
import itertools
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


Machine = namedtuple("Machine", "net half mode initial inputs step observe")


def mux(select, left, right):
    if select == "x":
        return "".join(a if a == b else "x" for a, b in zip(left, right))
    return right if select == "1" else left


def counter():
    net = """clock tick 3
input zctl[1:0] 10
input a 1
const one 001
gate next ADD q one
dff q[2:0] next tick init 000 enable zctl[1] reset zctl[0] 001
dff prev[2:0] q tick init 000
gate joined CAT q a
"""

    def step(state, inputs, rising):
        q, _ = state
        (enable, reset), _ = inputs
        value = (q + 1) % 8 if enable == "1" else q
        return (1 if reset == "1" else value), q

    def observe(state, inputs):
        q, prev = (format(n, "03b") for n in state)
        return {"q": q, "prev": prev, "joined": q + inputs[1]}

    return Machine(net, 3, "rising", (0, 0), (("zctl", "10"), ("a", "1")), step, observe)


def shifter():
    net = """clock clk 2
input serial 1
gate pushed CAT q[1:0] serial
dff q[2:0] pushed clk init 000 edge falling
"""

    def step(state, inputs, rising):
        return state[1:] + inputs[0]

    def observe(state, inputs):
        return {"q": state, "pushed": state[1:] + inputs[0]}

    return Machine(net, 2, "falling", "000", (("serial", "1"),), step, observe)


def mixed():
    net = """clock tick 5
input ctl[1:0] 10
input d 1
gate shifted CAT up[0] d
dff up[1:0] shifted tick init 00 enable ctl[1] reset ctl[0] 01
dff down[1:0] up tick init 10 edge falling
gate pair CAT up down
gate live CAT down d
"""

    def step(state, inputs, rising):
        up, down = state
        if not rising:
            return up, up
        (enable, reset), data = inputs
        candidate = mux(enable, up, up[-1] + data)
        return mux(reset, candidate, "01"), down

    def observe(state, inputs):
        up, down = state
        return {"up": up, "down": down, "pair": up + down, "live": down + inputs[1]}

    return Machine(net, 5, "mixed", ("00", "10"), (("ctl", "10"), ("d", "1")), step, observe)


def label(name, bits):
    return name if len(bits) == 1 else f"{name}[{len(bits)-1}:0]"


def search(machine, targets, limit, ternary):
    alphabet = "01x" if ternary else "01"
    initial = tuple(bits for _, bits in machine.inputs)
    words = [["".join(digits) for digits in itertools.product(alphabet, repeat=len(bits))]
             for bits in initial]
    actions = list(itertools.product(*words))
    header = ["time_ns", *(label(name, bits) for name, bits in machine.inputs),
              *("expect." + label(name, pattern) for name, pattern in targets)]

    def sample(t, state, inputs):
        values = machine.observe(state, inputs)
        outputs = [values[name] for name, _ in targets]
        hit = all(p == "?" or p == bit for (_, pattern), value in zip(targets, outputs)
                  for p, bit in zip(pattern, value))
        return [str(t), *inputs, *outputs], hit

    row, hit = sample(0, machine.initial, initial)
    if hit:
        return [header, row]
    queue = deque([(machine.initial, [row])])
    visited = {(machine.initial, 0)}
    while queue:
        state, history = queue.popleft()
        depth = len(history)
        if depth > limit:
            continue
        half_cycles = {"rising": 2 * depth - 1, "falling": 2 * depth, "mixed": depth}[machine.mode]
        for inputs in actions:
            successor = machine.step(state, inputs, half_cycles % 2 == 1)
            row, hit = sample(machine.half * half_cycles, successor, inputs)
            # An input-dependent target can match even when storage did not change.
            if hit:
                return [header, *history, row]
            key = (successor, depth % 2 if machine.mode == "mixed" else 0)
            if key not in visited:
                visited.add(key)
                queue.append((successor, [*history, row]))
    return None


class Reach(unittest.TestCase):
    def verify(self, machine, targets, depth, ternary=False):
        expected = search(machine, targets, depth, ternary)
        options = ["--depth", str(depth)]
        for name, pattern in targets:
            options += ["--target", f"{name}={pattern}"]
        if ternary:
            options.append("--ternary")
        result = subprocess.run([EXE, "reach", "-", *options], input=machine.net,
                                capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, int(expected is None), f"{options}\n{result.stderr}")
        if expected is None:
            self.assertEqual(result.stdout, "")
            return
        actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
        self.assertTrue(actual)
        for i in range(1, 1 + len(machine.inputs)):
            actual[0][i] = actual[0][i].removeprefix("drive.")
        self.assertEqual(actual, expected)
        with tempfile.TemporaryDirectory(prefix="edgeweave reach ") as tmp:
            path = Path(tmp) / "witness.csv"
            path.write_text(result.stdout, encoding="ascii")
            replay = subprocess.run([EXE, "run", "-", "--vectors", path, "--quiet", "--stats"],
                                    input=machine.net, capture_output=True, text=True, timeout=12)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        checks = (len(expected) - 1) * sum(len(pattern) for _, pattern in targets)
        self.assertRegex(replay.stderr, rf"\bchecks={checks}\b")
        self.assertRegex(replay.stderr, rf"\buntil_ns={expected[-1][0]}\b")

    def test_rising_counter_and_control_ties(self):
        cases = [
            (1, [("joined", "0001")]),  # Initial inputs, before the first edge.
            (1, [("joined", "0000")]),  # Same register state with a fresh input.
            (1, [("q", "001")]),        # Reset and increment both reach one.
            (6, [("q", "111")]), (7, [("q", "111")]),
            (8, [("prev", "111"), ("q", "111")]),
            (8, [("q", "000"), ("prev", "111")]),
            (8, [("q", "111"), ("prev", "001")]),
            (6, [("q", "1??"), ("joined", "?0?1")]),
            (5, [("joined", "1?10")]), (9, [("q", "x01")]),
        ]
        for depth, targets in cases:
            with self.subTest(depth=depth, targets=targets):
                self.verify(counter(), targets, depth)

    def test_falling_shift_and_unknowns(self):
        for pattern in ["000", "001", "101", "?11", "1x0", "xx?", "xxx"]:
            for ternary in (False, True):
                with self.subTest(pattern=pattern, ternary=ternary):
                    self.verify(shifter(), [("q", pattern)], 3, ternary)
        self.verify(shifter(), [("q", "101")], 2)
        self.verify(shifter(), [("q", "1??"), ("pushed", "1?0")], 4, True)

    def test_alternating_edges_and_ternary_controls(self):
        cases = [
            (False, 1, [("pair", "0000")]),
            (False, 2, [("pair", "0000")]),  # The first edge must leave up unchanged.
            (False, 5, [("pair", "0111")]),
            (False, 6, [("live", "111"), ("up", "11")]),
            (False, 5, [("pair", "x1??")]),
            (True, 1, [("pair", "0x10")]),
            (True, 3, [("pair", "x10?")]),
            (True, 4, [("pair", "0x0x")]),
            (True, 6, [("down", "xx"), ("live", "xx1")]),
            (True, 5, [("pair", "11x0")]),
            (True, 5, [("up", "xx"), ("down", "01")]),
        ]
        for ternary, depth, targets in cases:
            with self.subTest(ternary=ternary, depth=depth, targets=targets):
                self.verify(mixed(), targets, depth, ternary)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/reach.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
