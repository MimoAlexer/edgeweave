"""Independent truth-table oracles, including generated-vector replay."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


# A gate table is indexed by the base-three value of its pin tuple, with
# digits 0, 1 and x in that order. A MUX uses (selector, when0, when1).
TABLES = {
    "BUF": "01x", "NOT": "10x", "AND": "00001x0xx", "OR": "01x111x1x",
    "NAND": "11110x1xx", "NOR": "10x000x0x", "XOR": "01x10xxxx",
    "XNOR": "10x01xxxx", "MUX": "000111xxx01x01x01x0xxx1xxxx",
}


def shuffled_dag(seed):
    rng = random.Random(seed)
    ternary = seed % 2 == 0
    names = ["k", "a", "b", "D"] if ternary else [f"i{i}" for i in range(7)]
    lines = [f"input {n} x" for n in names]
    gates = []
    for i in range(18):
        name = f"g{i}"
        op = rng.choice(list(TABLES))
        pins = rng.choices(names, k={3: 1, 9: 2, 27: 3}[len(TABLES[op])])
        lines.append(f"gate {name} {op} {' '.join(pins)}")
        gates.append((name, op, pins))
        names.append(name)
    rng.shuffle(lines)
    inputs = [line.split()[1] for line in lines if line.startswith("input ")]
    rng.shuffle(names)
    lines.append("probe " + " ".join(names))
    outputs = [n for n in names if n not in inputs]
    rows = [["time_ns", *("drive." + n for n in inputs), *("expect." + n for n in outputs)]]
    digits = "01x" if ternary else "01"
    for t, values in enumerate(itertools.product(digits, repeat=len(inputs))):
        state = dict(zip(inputs, values))
        for name, op, pins in gates:
            idx = 0
            for pin in pins:
                idx = 3 * idx + "01x".index(state[pin])
            state[name] = TABLES[op][idx]
        rows.append([str(t), *values, *(state[n] for n in outputs)])
    return "\n".join(lines), rows, ternary


ROM = ["000", "01x", "100", "111", "1x0", "101", "111", "0xx"]
PACKED = "\n".join([
    "input mode 0", "input b[2:0] 110", "input a[1:0] 10",
    "rom table b " + " ".join(ROM), "gate extended CAT mode a",
    "gate combined ADD extended table", "gate eq EQ extended b",
    "gate pick MUX mode b table", "gate raw CAT a b",
    "at 0 mode 1", "at 1 a 00", "expect 0 table 111", "until 2",
    "probe mode eq b pick table a combined",
])


def fills(bits):
    return [int("".join(config), 2) for config in
            itertools.product(*("01" if c == "x" else c for c in bits))]


def agree(words):
    return "".join(col[0] if len(set(col)) == 1 else "x" for col in zip(*words))


def packed_value(mode, b, a):
    table = agree([ROM[i] for i in fills(b)])
    extended = fills(mode + a)
    combined = agree([f"{(i+j) % 8:03b}" for i in extended for j in fills(table)])
    equal = agree([str(int(i == j)) for i in extended for j in fills(b)])
    pick = agree([[b, table][i] for i in fills(mode)])
    return equal, pick, table, combined


class Truth(unittest.TestCase):
    def verify(self, net, expected, *args):
        is_file = isinstance(net, Path)
        result = subprocess.run([EXE, "truth", net if is_file else "-", *args],
                                input="" if is_file else net, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        if "--quiet" in args:
            self.assertEqual(result.stdout, "")
        else:
            rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
            for i, (got, want) in enumerate(itertools.zip_longest(rows, expected)):
                self.assertEqual(got, want, f"CSV row {i}")
        if "--stats" in args:
            self.assertRegex(result.stderr, rf"\b{len(expected) - 1}\b")
        return result.stdout

    def test_scalar_input_order_and_ignored_stimulus(self):
        net = """input z 1
input a 0
gate y NOT z
gate out XOR z a
probe a out z y
at 0 z 1
expect 0 out 1
until 1
"""
        self.verify(net, [["time_ns", "drive.z", "drive.a", "expect.out", "expect.y"],
                          ["0", "0", "0", "0", "1"], ["1", "0", "1", "1", "1"],
                          ["2", "1", "0", "1", "0"], ["3", "1", "1", "0", "0"]])

    def test_packed_and_unknown_addresses(self):
        rows = [["time_ns", "drive.mode", "drive.b[2:0]", "drive.a[1:0]", "expect.eq",
                 "expect.pick[2:0]", "expect.table[2:0]", "expect.combined[2:0]"]]
        for t, digits in enumerate(itertools.product("01x", repeat=6)):
            mode, b, a = digits[0], "".join(digits[1:4]), "".join(digits[4:])
            rows.append([str(t), mode, b, a, *packed_value(mode, b, a)])
        self.verify(PACKED, rows, "--ternary", "--max-cases", "729")
        self.verify(PACKED, rows, "--ternary", "--max-cases", "729", "--quiet", "--stats")

    def test_projected_inputs_and_unprobed_output(self):
        rows = [["time_ns", "drive.b[2:0]", "drive.mode", "expect.raw[4:0]",
                 "expect.combined[2:0]", "expect.eq"]]
        # a remains 10 even though the embedded timed drive would set it to 00.
        for t, digits in enumerate(itertools.product("01x", repeat=4)):
            b, mode = "".join(digits[:3]), digits[3]
            equal, _, _, combined = packed_value(mode, b, "10")
            rows.append([str(t), b, mode, "10" + b, combined, equal])
        self.verify(PACKED, rows, "--inputs", "b,mode", "--signals", "raw,combined,eq", "--ternary")

    def test_random_scalar_dags(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                net, rows, ternary = shuffled_dag(seed)
                self.verify(net, rows, *(["--ternary"] if ternary else []))

    def test_replay_generated_vectors(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "alu.ew"
        rows = [["time_ns", "drive.op[1:0]", "drive.left[7:0]", "expect.result[7:0]",
                 "expect.equal", "expect.is_zero"]]
        for op, left in itertools.product(range(4), range(256)):
            # right is fixed at zero. Only the AND operation forces zero.
            value = 0 if op == 2 else left
            rows.append([str(op * 256 + left), f"{op:02b}", f"{left:08b}", f"{value:08b}",
                         str(int(left == 0)), str(int(value == 0))])
        vectors = self.verify(path, rows, "--inputs", "op,left", "--max-cases", "1024")
        replay = subprocess.run([EXE, "run", path, "--vectors", "-", "--stats", "--quiet"],
                                input=vectors, text=True, capture_output=True, timeout=15)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertEqual(replay.stdout, "")
        self.assertRegex(replay.stderr, r"\bchecks=10240\b")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/truth.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
