"""Black-box read-only table tests using masked indexes and dense delay windows."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


def lookup(table, address):
    # Scan compatible numeric indexes directly. Any disagreement, including
    # stored x versus a known value, leaves that output bit undetermined.
    mask = int("".join("0" if bit == "x" else "1" for bit in address), 2)
    base = int(address.replace("x", "0"), 2)
    possible = [word for i, word in enumerate(table) if (i & mask) == base]
    return "".join(bits[0] if len(set(bits)) == 1 else "x" for bits in zip(*possible))


def constrained_table(rng, size, width):
    # Fixed bits, selected address bits and random payloads keep some output
    # bits knowable even when several independent address bits are unknown.
    words = []
    for index in range(size):
        prefix = "01" + str(index % 2) + str(int(index >= size // 2))
        words.append(prefix + "".join(rng.choices("0011x", k=width - len(prefix))))
    return words


def timed_fixture(seed):
    rng = random.Random(seed)
    delay = rng.choice([1, 2, 3, 5])
    table = constrained_table(rng, 16, 8)
    times = sorted({0, 4, 9, 17, 40, *rng.sample(range(1, 90), 30)})
    changes = {t: "".join(rng.choices("0011x", k=4)) for t in times}
    changes[17] = "xxxx"
    lines = ["input addr[3:0] " + changes[0], "rom raw addr " + " ".join(table),
             f"rom delayed addr {' '.join(table)} after {delay}", "probe addr raw delayed", "until 96"]
    lines += [f"at {t} addr {changes[t]}" for t in reversed(times) if t]
    rows = [["time_ns", "addr[3:0]", "raw[7:0]", "delayed[7:0]"]]
    history = []
    visible = ["x"] * 8
    for t in range(97):
        address = changes[max(s for s in times if s <= t)]
        # A pin takes its desired value once it has held throughout [t-d,t).
        # Adjacent bits can have different stable intervals.
        if t >= delay:
            for lane, window in enumerate(zip(*history[-delay:])):
                if len(set(window)) == 1:
                    visible[lane] = window[0]
        history.append(lookup(table, address))
        state = [address, history[-1], "".join(visible)]
        if not t or rows[-1][1:] != state:
            rows.append([str(t), *state])
    return "\n".join(lines) + "\n", rows


class Rom(unittest.TestCase):
    def verify(self, net, expected):
        result = subprocess.run([EXE, "run", "-"], input=net, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
        for i, (got, want) in enumerate(itertools.zip_longest(rows, expected)):
            self.assertEqual(got, want, f"CSV row {i}")

    def test_minimum_table_and_scalar_outputs(self):
        self.verify("""input sel x
rom copy sel 0 1
rom constant sel 1 1
rom partial sel 0 x
at 1 sel 0
at 2 sel 1
at 3 sel x
probe sel copy constant partial
until 3
""", [["time_ns", "sel", "copy", "constant", "partial"],
      ["0", "x", "x", "1", "x"], ["1", "0", "0", "1", "0"],
      ["2", "1", "1", "1", "x"], ["3", "x", "x", "1", "x"]])

    def test_numeric_order_and_unknowns(self):
        self.verify("""input addr[1:0] 00
rom word addr 1010 1011 1x10 1110
at 1 addr 01
at 2 addr 10
at 3 addr 11
at 4 addr 0x
at 5 addr x0
at 6 addr 1x
at 7 addr x1
at 8 addr xx
expect 4 word 101x
expect 8 word 1x1x
probe addr word
until 8
""", [["time_ns", "addr[1:0]", "word[3:0]"],
      ["0", "00", "1010"], ["1", "01", "1011"], ["2", "10", "1x10"],
      ["3", "11", "1110"], ["4", "0x", "101x"], ["5", "x0", "1x10"],
      ["6", "1x", "1x10"], ["7", "x1", "1x1x"], ["8", "xx", "1x1x"]])

    def test_exhaustive_ternary_addresses(self):
        for bits, width in [(2, 7), (3, 70), (4, 9), (5, 12)]:
            with self.subTest(bits=bits, width=width):
                rng = random.Random(bits * 100 + width)
                table = constrained_table(rng, 1 << bits, width)
                addresses = ["".join(a) for a in itertools.product("01x", repeat=bits)]
                rng.shuffle(addresses)
                lines = [f"input a[{bits - 1}:0] {addresses[0]}", "rom y a " + " ".join(table),
                         "probe a y", f"until {len(addresses) - 1}"]
                lines += [f"at {t} a {a}" for t, a in enumerate(addresses) if t]
                rows = [["time_ns", f"a[{bits - 1}:0]", f"y[{width - 1}:0]"]]
                rows += [[str(t), a, lookup(table, a)] for t, a in enumerate(addresses)]
                self.verify("\n".join(lines), rows)

    def test_independent_inertial_pins(self):
        # At t=1 only the low bit changes its target. The high bit must still
        # arrive at t=3. A 1 ns pulse at t=4 is rejected. A 3 ns pulse passes.
        self.verify("""input a[1:0] 00
rom y a 00 01 11 10 after 3
at 1 a 01
at 3 a 10
at 4 a 11
at 5 a 10
at 6 a 00
at 9 a 10
at 10 a 1x
at 14 a 11
probe y
until 17
""", [["time_ns", "y[1:0]"], ["0", "xx"], ["3", "0x"], ["4", "01"],
      ["6", "11"], ["9", "00"], ["12", "10"], ["13", "1x"], ["17", "10"]])

    def test_random_changing_addresses(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                self.verify(*timed_fixture(seed))

    def test_bad_tables(self):
        for statement in ["rom y a 0", "rom y a 0 1 0", "rom y a 0 10", "rom y a 0 2",
                          "rom y a 0 1 after -1", "rom y a 0 1 after", "rom y missing 0 1"]:
            with self.subTest(statement=statement):
                result = subprocess.run([EXE, "check", "-"], input="input a 0\n" + statement + "\n",
                                        text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.strip())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/rom.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
