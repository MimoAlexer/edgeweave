"""Independent ternary-vs-binary completion oracles for the xprop command."""

from collections import Counter
import csv
import io
import itertools
from pathlib import Path
import random
import re
import subprocess
import sys
import unittest


COUNTS = ["exact_known", "sim_known", "lost_zero", "lost_one", "ambiguous"]
TABLES = {
    "BUF": "01x", "NOT": "10x", "AND": "00001x0xx", "OR": "01x111x1x",
    "NAND": "11110x1xx", "NOR": "10x000x0x", "XOR": "01x10xxxx",
    "XNOR": "10x01xxxx", "MUX": "000111xxx01x01x01x0xxx1xxxx",
}


def label(name, width):
    return name if width == 1 else f"{name}[{width - 1}:0]"


def fillings(word):
    return ["".join(bits) for bits in itertools.product(*("01" if c == "x" else c for c in word))]


def agree(words):
    return "".join(col[0] if len(set(col)) == 1 else "x" for col in zip(*words))


def oracle(inputs, outputs, model):
    fields = ["drive." + label(k, w) for k, w in inputs]
    targets = [label(k, w) for k, w in outputs]
    lanes = [k if w == 1 else f"{k}[{i}]" for k, w in outputs for i in reversed(range(w))]
    counts = [Counter() for _ in lanes]
    examples = [["case", *fields, *(p + t for t in targets for p in ("sim.", "exact."))]]
    replay = [["time_ns", *fields, *("expect." + t for t in targets)]]
    choices = [["".join(bits) for bits in itertools.product("01x", repeat=w)] for _, w in inputs]
    for ordinal, drive in enumerate(itertools.product(*choices)):
        simulated = model(*drive)
        # Fill each primary input exactly once per binary world. Repeated
        # uses of the same input in that world always receive the same value.
        worlds = [model(*values) for values in itertools.product(*(fillings(d) for d in drive))]
        exact = [agree(words) for words in zip(*worlds)]
        for c, ordinary, binary in zip(counts, "".join(simulated), "".join(exact)):
            if ordinary != "x" and ordinary != binary:
                raise AssertionError("a known simulated value contradicts a completion")
            c["ambiguous"] += binary == "x"
            c["exact_known"] += binary != "x"
            c["sim_known"] += ordinary != "x"
            c["lost_zero"] += ordinary == "x" and binary == "0"
            c["lost_one"] += ordinary == "x" and binary == "1"
        if simulated != exact:
            pairs = itertools.chain.from_iterable(zip(simulated, exact))
            examples.append([str(ordinal), *drive, *pairs])
            replay.append([str(ordinal), *drive, *exact])
    bits = sum(w for _, w in inputs)
    stats = dict(input_bits=bits, output_bits=len(lanes), binary=2**bits, patterns=3**bits,
                 loss_patterns=len(replay) - 1)
    stats.update({key: sum(c[key] for c in counts) for key in COUNTS})
    summary = [["signal", "patterns", *COUNTS]]
    for name, c in zip(lanes, counts):
        summary.append([name, str(3**bits), *(str(c[key]) for key in COUNTS)])
    return summary, examples, replay, stats


def shuffled_dag(seed):
    rng = random.Random(seed)
    names = ["z", "a", "flag", "d", "select"]
    lines = [f"input {n} 0" for n in names]
    gates = []
    for i in range(15):
        op = rng.choice(list(TABLES))
        pins = rng.choices(names, k={3: 1, 9: 2, 27: 3}[len(TABLES[op])])
        gates.append((f"g{i}", op, pins))
        names.append(f"g{i}")
    gates += [("inv", "NOT", ["g14"]), ("either", "OR", ["inv", "g14"]),
              ("both", "AND", ["g14", "inv"]), ("zero", "XOR", ["z", "z"]),
              ("one", "XNOR", ["z", "z"])]
    lines += [f"gate {name} {op} {' '.join(pins)}" for name, op, pins in gates]
    rng.shuffle(lines)
    inputs = [(line.split()[1], 1) for line in lines if line.startswith("input ")]
    outputs = [(n, 1) for n, _, _ in gates]
    rng.shuffle(outputs)
    lines.append("probe " + " ".join(n for n, _ in outputs))

    def model(*words):
        state = dict(zip((n for n, _ in inputs), words))
        for name, op, pins in gates:
            index = 0
            for pin in pins:
                index = 3 * index + "01x".index(state[pin])
            state[name] = TABLES[op][index]
        return [state[n] for n, _ in outputs]

    return "\n".join(lines), inputs, outputs, model


PACKED = """input z[1:0] 01
input s 1
input a[2:0] 101
gate high CAT s z
gate mask XOR high a
gate restored XOR mask a
gate twice ADD a a
gate diff SUB a a
gate choice MUX s high a
gate eq EQ a a
rom inv a 111 110 101 100 011 010 001 000
gate ones XOR inv a
probe a choice twice ones restored eq diff
"""


def packed(z, s, a):
    def xor(left, right):
        return "".join("x" if "x" in (u, v) else str(int(u != v)) for u, v in zip(left, right))

    # At an individual gate, the two occurrences of a are independent pins.
    # The outer oracle instead supplies one concrete primary word to both.
    values = [int(x, 2) for x in fillings(a)]
    twice = agree([f"{(i + j) % 8:03b}" for i, j in itertools.product(values, repeat=2)])
    diff = agree([f"{(i - j) % 8:03b}" for i, j in itertools.product(values, repeat=2)])
    mask = xor(s + z, a)
    choice = agree([(s + z, a)[int(bit)] for bit in fillings(s)])
    inv = a.translate(str.maketrans("01", "10"))
    return dict(choice=choice, twice=twice, ones=xor(inv, a), restored=xor(mask, a),
                eq="x" if "x" in a else "1", diff=diff, mask=mask)


class Xprop(unittest.TestCase):
    def verify(self, net, inputs, outputs, model, *options):
        summary, examples, replay, stats = oracle(inputs, outputs, model)
        cases = [
            ([], summary),
            (["--examples"], examples[:11]),
            (["--examples", "--limit", "2", "--fail-on-loss"], examples[:3]),
            (["--replay", "--limit", "17"], replay[:18]),
            (["--quiet", "--fail-on-loss"], []),
        ]
        for flags, expected in cases:
            with self.subTest(flags=flags):
                args = [EXE, "xprop", "-", *options, *flags, "--stats"]
                result = subprocess.run(args, input=net, text=True, capture_output=True, timeout=12)
                code = int("--fail-on-loss" in flags and stats["loss_patterns"] > 0)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(list(csv.reader(io.StringIO(result.stdout), strict=True)), expected)
                actual = dict(re.findall(r"\b([a-z_]+)=(\d+)\b", result.stderr))
                self.assertEqual({k: actual.get(k) for k in stats}, {k: str(v) for k, v in stats.items()})

    def test_complementary_losses(self):
        net = "input a 0\ngate lo XOR a a\ngate hi XNOR a a\ngate inv NOT a\nprobe hi inv lo\n"

        def model(a):
            if a == "x":
                return ["x", "x", "x"]
            return ["1", str(1 - int(a)), "0"]

        self.verify(net, [("a", 1)], [("hi", 1), ("inv", 1), ("lo", 1)], model)

    def test_no_loss_for_independent_pins(self):
        net = "input s 1\ninput x0 0\ninput x1 1\ngate y MUX s x0 x1\nprobe y\n"

        def model(s, a, b):
            return [agree([(a, b)[int(i)] for i in fillings(s)])]

        self.verify(net, [("s", 1), ("x0", 1), ("x1", 1)], [("y", 1)], model)

    def test_shuffled_reconvergence(self):
        for seed in range(8):
            with self.subTest(seed=seed):
                self.verify(*shuffled_dag(seed))

    def test_word_arithmetic_rom_and_projection(self):
        outputs = [("choice", 3), ("twice", 3), ("ones", 3), ("restored", 3), ("eq", 1), ("diff", 3)]

        def model(z, s, a):
            values = packed(z, s, a)
            return [values[k] for k, _ in outputs]

        self.verify(PACKED, [("z", 2), ("s", 1), ("a", 3)], outputs, model, "--max-cases", "729")
        selected = [("eq", 1), ("restored", 3), ("mask", 3), ("choice", 3)]

        def projected(a, s):
            values = packed("01", s, a)
            return [values[k] for k, _ in selected]

        self.verify(PACKED, [("a", 3), ("s", 1)], selected, projected,
                    "--inputs", "a,s", "--signals", "eq,restored,mask,choice")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/xprop.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
