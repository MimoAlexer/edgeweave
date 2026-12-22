"""Black-box word tests. Arithmetic expectations use concrete integer fillings."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


def fillings(word):
    """Independently choose every x as either 0 or 1, including leading bits."""
    alternatives = ("01" if bit == "x" else bit for bit in word)
    return [int("".join(bits), 2) for bits in itertools.product(*alternatives)]


def consensus(width, numbers):
    # An output bit is known precisely when all possible results agree there.
    words = {format(n % (1 << width), f"0{width}b") for n in numbers}
    return "".join(bits[0] if len(set(bits)) == 1 else "x" for bits in zip(*words))


def evaluate(a, b, shift, split):
    width = len(a)
    left, right = fillings(a), fillings(b)
    pairs = list(itertools.product(left, right))
    return [
        a, b,
        consensus(width, (i + j for i, j in pairs)),
        consensus(width, (i - j for i, j in pairs)),
        consensus(width, (i << shift for i in left)),
        consensus(width, (j >> shift for j in right)),
        consensus(1, (int(i == j) for i, j in pairs)),
        a[:-split] + b[-split:],
        consensus(width, left + right),
        a, b,
        consensus(width, (i & j for i, j in pairs)),
        consensus(width, (~(i ^ j) for i, j in pairs)),
    ]


class Words(unittest.TestCase):
    def run_rows(self, lines, header, rows):
        result = subprocess.run([EXE, "run", "-"], input="\n".join(lines) + "\n",
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
        expected = [["time_ns", *header], *rows]
        for i, (got, want) in enumerate(itertools.zip_longest(actual, expected)):
            self.assertEqual(got, want, f"trace row {i}, columns {header}")

    def check_pairs(self, width, pairs, shift, split):
        suffix = f"[{width - 1}:0]"
        low = "b[0]" if split == 1 else f"b[{split - 1}:0]"
        names = "a b sum diff left right eq joined choice take_a take_b both same".split()
        header = [name if name == "eq" else name + suffix for name in names]
        lines = [
            f"input a{suffix} {pairs[0][0]}", f"input b{suffix} {pairs[0][1]}",
            "input s x", "input clear 0", "input setbit 1",
            f"gate sum{suffix} ADD a b", "gate diff SUB a b",
            f"gate left SHL a {shift}", f"gate right SHR b {shift}", "gate eq EQ a b",
            f"gate joined CAT a[{width - 1}:{split}] {low}",
            "gate choice MUX s a b", "gate take_a MUX clear a b", "gate take_b MUX setbit a b",
            "gate both AND a b", "gate same XNOR a b", "probe " + " ".join(names),
        ]
        expected = []
        for t, (a, b) in enumerate(pairs):
            if t:
                lines.extend((f"at {t} a {a}", f"at {t} b {b}"))
            expected.append([str(t), *evaluate(a, b, shift, split)])
        lines.append(f"until {len(pairs) - 1}")
        self.run_rows(lines, header, expected)

    def test_all_three_bit_ternary_pairs(self):
        words = ["".join(bits) for bits in itertools.product("01x", repeat=3)]
        self.check_pairs(3, list(itertools.product(words, repeat=2)), shift=1, split=1)

    def test_arithmetic_beyond_64_bits(self):
        # Include wraparound, propagation across bit 63, and uncertain carries
        # that disappear after a known kill or generate bit.
        z, one, full = "0" * 96, "0" * 95 + "1", "1" * 96
        pairs = [
            (full, one), (z, one), (full, full), (one, full),
            ("0" * 32 + "1" * 64, one), ("0" * 31 + "1" + "0" * 64, one),
            ("0" * 31 + "x" + "1" * 64, one),
            ("1" * 30 + "0x" + "1" * 64, one),
            ("0" * 30 + "1x" + "0" * 64, one),
            ("x" + "0" * 94 + "1", "1" + "0" * 94 + "0"),
        ]
        rng = random.Random(9601)
        for _ in range(24):
            a, b = (list(format(rng.getrandbits(96), "096b")) for _ in range(2))
            for word in (a, b):
                for i in rng.sample(range(96), 2):
                    word[i] = "x"
            pairs.append(("".join(a), "".join(b)))
        self.check_pairs(96, pairs, shift=65, split=64)

    def test_selected_writes_and_probes(self):
        lines = """input lane[7:0] 10110011
gate swapped CAT lane[3:0] lane[7:4]
at 1 lane[3:0] 0010
at 2 lane[7:4] 0x11
at 3 lane[0] 1
at 4 lane[5] 0
expect 1 lane 10110010
expect 2 lane[6] x
expect 3 swapped[7:4] 0011
expect 4 lane[7:4] 0x01
probe lane[7:4] lane[0] swapped
until 4""".splitlines()
        self.run_rows(lines, ["lane[7:4]", "lane[0]", "swapped[7:0]"], [
            ["0", "1011", "1", "00111011"], ["1", "1011", "0", "00101011"],
            ["2", "0x11", "0", "00100x11"], ["3", "0x11", "1", "00110x11"],
            ["4", "0x01", "1", "00110x01"],
        ])

    def test_feedback_and_simultaneous_registers(self):
        # A sample arrives after one full period, just as the next is taken.
        # The final register sees the arriving word on that same edge.
        lines = """clock tick 2
input step[7:0] 00000011
dff q[7:0] sum tick init 11111101
dff prev[7:0] q tick init 01010101
dff delayed[7:0] prev tick init 11110000 after 4
dff observed[7:0] delayed tick init 00000000
gate sum ADD q step
probe tick q prev delayed observed sum
until 130""".splitlines()
        drives = {10: 253, 26: 0, 27: 5, 38: 255, 78: 123, 119: 1}
        lines.extend(f"at {t} step {v:08b}" for t, v in drives.items())
        q, prev, delayed, observed, step = 253, 85, 240, 0, 3
        pending = {}
        rows = []
        for t in range(131):
            step = drives.get(t, step)
            delayed = pending.get(t, delayed)
            if t % 4 == 2:
                pending[t + 4] = prev
                q, prev, observed = (q + step) % 256, q, delayed
            words = [q, prev, delayed, observed, (q + step) % 256]
            state = [str((t // 2) % 2), *(f"{v:08b}" for v in words)]
            if not rows or rows[-1][1:] != state:
                rows.append([str(t), *state])
        names = ["tick", "q[7:0]", "prev[7:0]", "delayed[7:0]", "observed[7:0]", "sum[7:0]"]
        self.run_rows(lines, names, rows)

    def test_invalid_widths(self):
        for statement in [
            "gate bad ADD a b", "gate bad SUB b a", "gate bad EQ a b",
            "gate bad MUX clk a b", "gate bad[1:0] ADD a a",
            "gate bad[3:0] CAT a b", "gate bad BUF a[3]",
            "dff bad[1:0] a clk init 00",
        ]:
            with self.subTest(statement=statement):
                net = "input a[2:0] 001\ninput b[1:0] 11\ninput clk 0\n" + statement + "\n"
                result = subprocess.run([EXE, "check", "-"], input=net, capture_output=True,
                                        text=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.strip())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/words.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
