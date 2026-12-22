"""Product-state differential oracle for clocked equivalence and replay."""

from collections import deque, namedtuple
import csv
import io
import itertools
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


Machine = namedtuple("Machine", "net defaults edges initial step observe")
OUTPUTS = ("y", "flag", "live")


def logic(op, a, b):
    if op == "AND":
        return "0" if "0" in (a, b) else "1" if a == b == "1" else "x"
    if op == "OR":
        return "1" if "1" in (a, b) else "0" if a == b == "0" else "x"
    return "x" if "x" in (a, b) else str(int(a != b))


def pipeline(edges, *, reverse=False, inverse=False, op="XOR", flag="XOR",
             hazard=False, init="00", defaults=("00", "1")):
    """Each letter in edges names a rising or falling two-bit storage stage."""
    pins = [("z", defaults[0]), ("a", defaults[1])]
    if reverse:
        pins.reverse()
    net = ["clock tick 3", *(f"input {name} {bits}" for name, bits in pins),
           f"gate bitval {op} z[0] a"]
    if hazard:
        net += ["gate zero XOR z[1] z[1]", "gate low XOR bitval zero", "gate data CAT z[1] low"]
    else:
        net.append("gate data CAT z[1] bitval")
    source = "data"
    if inverse:
        # Invert the representation on both sides of the physical registers.
        # An extra independently changing register has no observable fanout.
        net += ["gate encoded NOT data",
                "dff spare z[0] tick init 1 edge " + ("rising" if edges[0] == "r" else "falling")]
        source = "encoded"
    initial = ("00",) * (len(edges) - 1) + (init,)
    for i, (edge, bits) in enumerate(zip(edges, initial)):
        if inverse:
            bits = bits.translate(str.maketrans("01", "10"))
        polarity = "rising" if edge == "r" else "falling"
        net.append(f"dff stage{i} {source} tick init {bits} edge {polarity}")
        source = f"stage{i}"
    net += [f"gate y {'NOT' if inverse else 'BUF'} {source}", f"gate flag {flag} y[1] y[0]",
            "gate live CAT y a", "probe live flag y" if reverse else "probe y flag live"]

    def step(state, inputs, edge):
        # The reference models the logical words independently of how the
        # circuit represents them. Every active stage samples its old neighbor.
        z = inputs["z"]
        low = logic(op, z[1], inputs["a"])
        if hazard and z[0] == "x":
            low = "x"
        candidates = (z[0] + low, *state[:-1])
        return tuple(new if clock == edge else old
                     for old, new, clock in zip(state, candidates, edges))

    def observe(state, inputs):
        y = state[-1]
        return {"y": y, "flag": logic(flag, *y), "live": y + inputs["a"]}

    return Machine("\n".join(net) + "\n", dict(pins), edges, initial, step, observe)


def label(name, bits):
    return name if len(bits) == 1 else f"{name}[{len(bits)-1}:0]"


def shortest(left, right, variables, signals, depth, ternary):
    """Search the product including the next clock phase. Retain the first path."""
    alphabet = "01x" if ternary else "01"
    initial = tuple(left.defaults[k] for k in variables)
    choices = [["".join(digits) for digits in itertools.product(alphabet, repeat=len(word))]
               for word in initial]
    actions = list(itertools.product(*choices))
    active = set(left.edges + right.edges)
    cycle = [edge for edge in "rf" if edge in active]
    machines = (left, right)

    def sample(states, drive, time, edge=None):
        successors, outputs = [], []
        for machine, state in zip(machines, states):
            inputs = {**machine.defaults, **dict(zip(variables, drive))}
            if edge is not None:
                state = machine.step(state, inputs, edge)
            successors.append(state)
            values = machine.observe(state, inputs)
            outputs.append(tuple(values[s] for s in signals))
        return tuple(successors), (str(time), drive, *outputs)

    state, row = sample((left.initial, right.initial), initial, 0)
    if row[2] != row[3]:
        return [row]
    queue = deque([(state, [row])])
    seen = {(state, 0)}
    while queue:
        state, path = queue.popleft()
        level = len(path)
        if depth is not None and level > depth:
            continue
        edge = cycle[(level - 1) % len(cycle)]
        half_periods = level if len(cycle) == 2 else 2 * level - int(edge == "r")
        for drive in actions:
            successors, row = sample(state, drive, 3 * half_periods, edge)
            if row[2] != row[3]:
                return [*path, row]
            key = successors, level % len(cycle)
            if key not in seen:
                queue.append((successors, [*path, row]))
                seen.add(key)
    return None


def csv_rows(path, variables, signals, replay):
    _, inputs, values, _ = path[0]
    columns = ["drive." + label(k, v) for k, v in zip(variables, inputs)]
    prefixes = ("expect.",) if replay else ("left.", "right.")
    columns += [p + label(k, v) for k, v in zip(signals, values) for p in prefixes]
    rows = [["time_ns", *columns]]
    for t, drive, a, b in path:
        values = a if replay else itertools.chain.from_iterable(zip(a, b))
        rows.append([t, *drive, *values])
    return rows


class Sequential(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave clocked equivalence ")
        self.addCleanup(tmp.cleanup)
        self.files = [Path(tmp.name) / f"{side}.ew" for side in ("left", "right")]

    def verify(self, left, right, *, inputs=None, signals=None, depth=None, ternary=False):
        for filename, machine in zip(self.files, (left, right)):
            filename.write_text(machine.net, encoding="ascii")
        options = ["--clocked"]
        if inputs:
            options += ["--inputs", ",".join(inputs)]
        if signals:
            options += ["--signals", ",".join(signals)]
        if depth is not None:
            options += ["--depth", str(depth)]
        if ternary:
            options.append("--ternary")
        variables = inputs or tuple(left.defaults)
        outputs = signals or OUTPUTS
        path = shortest(left, right, variables, outputs, depth, ternary)
        for replay in (False, True):
            flags = options + (["--replay"] if replay else [])
            result = subprocess.run([EXE, "equiv", *self.files, *flags], text=True,
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode, int(path is not None), f"{flags}\n{result.stderr}")
            if path is None:
                self.assertEqual(result.stdout, "")
                continue
            rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
            self.assertEqual(rows, csv_rows(path, variables, outputs, replay))
            if replay:
                for code, filename in enumerate(self.files):
                    run = subprocess.run([EXE, "run", filename, "--vectors", "-", "--quiet"],
                                         input=result.stdout, text=True, capture_output=True, timeout=10)
                    self.assertEqual(run.returncode, code, f"{filename}\n{run.stderr}\n{result.stdout}")

    def test_reordered_defaults_and_hidden_storage(self):
        for edges in ("r", "ff", "rf"):
            with self.subTest(edges=edges):
                self.verify(pipeline(edges), pipeline(edges, reverse=True, inverse=True, defaults=("11", "0")))
        self.verify(pipeline("rf"), pipeline("rf", reverse=True, inverse=True), ternary=True)
        self.verify(pipeline("rr"), pipeline("rr", reverse=True, hazard=True))
        self.verify(pipeline("r"), pipeline("r", flag="OR"), signals=("live", "y"))

    def test_first_difference_and_depth_boundary(self):
        for edges, first in [("rrr", 3), ("ff", 2), ("rfr", 3)]:
            with self.subTest(edges=edges):
                left, right = pipeline(edges), pipeline(edges, reverse=True, op="AND")
                self.verify(left, right, depth=first - 1)
                self.verify(left, right, depth=first)
        self.verify(pipeline("r"), pipeline("r", reverse=True, init="01"), depth=1)
        self.verify(pipeline("r"), pipeline("r", reverse=True, flag="OR"), signals=("flag", "y"))

    def test_input_projection_and_order(self):
        for variables in [("z",), ("a",), ("a", "z")]:
            with self.subTest(inputs=variables):
                self.verify(pipeline("rr"), pipeline("rr", op="AND", reverse=True),
                            inputs=variables, signals=("live", "y"))

    def test_mixed_polarities_and_ternary(self):
        # In f vs rf the first lexicographic path leaves both states unchanged
        # at the rising edge. The falling edge must still be considered.
        for edges1, edges2 in [("r", "f"), ("f", "rf"), ("rfr", "rff")]:
            with self.subTest(edges=(edges1, edges2)):
                self.verify(pipeline(edges1), pipeline(edges2, reverse=True))
        for edges in ("r", "ff", "rfr"):
            with self.subTest(hazard=edges):
                self.verify(pipeline(edges), pipeline(edges, reverse=True, hazard=True), ternary=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/seq.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
