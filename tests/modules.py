"""Acceptance tests for module composition, slice binding and instance state."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


def record(rows, t, *state):
    if not rows or rows[-1][1:] != list(state):
        rows.append([str(t), *state])


def choose(control, hold, load):
    if control == "x":
        return "".join(a if a == b else "x" for a, b in zip(hold, load))
    return load if control == "1" else hold


class Modules(unittest.TestCase):
    def verify(self, net, header, rows, default_probes=False):
        result = subprocess.run([EXE, "run", "-"], input=net, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
        self.assertTrue(actual)
        names = ["time_ns", *header]
        if default_probes:
            # Local nets must not leak into the public set. Ignore declaration
            # order here because some outputs are produced by nested uses.
            self.assertCountEqual(actual[0], names)
            order = [actual[0].index(name) for name in names]
            actual = [[row[i] for i in order] for row in actual]
        self.assertEqual(actual[0], names)
        for i, (got, want) in enumerate(itertools.zip_longest(actual[1:], rows)):
            self.assertEqual(got, want, f"trace data row {i}")

    def test_exhaustive_ripple_and_internal_probes(self):
        # The outer use and all four nested uses precede their definitions.
        lines = """input left[3:0] 0000
input right[3:0] 0000
input ci 0
use ripple add4 left right ci -> total carry
module add4 a b cin -> result cout
use lane0 full a[0] b[0] cin -> s0 c1
use lane1 full a[1] b[1] c1 -> s1 c2
use lane2 full a[2] b[2] c2 -> s2 c3
use lane3 full a[3] b[3] c3 -> s3 cout
gate lo CAT s1 s0
gate hi CAT s3 s2
gate result CAT hi lo
end
module full a b cin -> sum carry
gate prop XOR a b
gate sum XOR prop cin
gate gen AND a b
gate passed AND prop cin
gate carry OR gen passed
end
probe left right ci total carry ripple__c2 ripple__lane2__prop
until 511""".splitlines()
        rows = []
        for t, (a, b, ci) in enumerate(itertools.product(range(16), range(16), range(2))):
            if t:
                lines += [f"at {t} left {a:04b}", f"at {t} right {b:04b}", f"at {t} ci {ci}"]
            total = a + b + ci
            carry2 = ((a & 3) + (b & 3) + ci) // 4
            prop2 = ((a ^ b) >> 2) & 1
            record(rows, t, f"{a:04b}", f"{b:04b}", str(ci), f"{total % 16:04b}",
                   str(total // 16), str(carry2), str(prop2))
        names = ["left[3:0]", "right[3:0]", "ci", "total[3:0]", "carry",
                 "ripple__c2", "ripple__lane2__prop"]
        self.verify("\n".join(lines), names, rows)

    def test_polymorphic_and_relative_slices(self):
        lines = """module same x y -> result
gate phase XOR x y
gate result NOT phase
end
module middle x -> result
gate result BUF x[2:1]
end
module outer bits -> result
use inner middle bits[5:2] -> result
end
input bus[9:0] 0000000000
input mask[9:0] 1111111111
use one same bus[0] mask[0] -> flag
use wide same bus mask -> allbits
use part same bus[7:4] mask[6:3] -> nibble
use direct middle bus[7:4] -> center
use nested outer bus[8:3] -> shifted
until 64""".splitlines()

        def equal(x, y):
            return "".join("x" if "x" in (a, b) else str(int(a == b)) for a, b in zip(x, y))

        rows = []
        rng = random.Random(328)
        bus, mask = "0" * 10, "1" * 10
        for t in range(65):
            if t:
                bus, mask = ("".join(rng.choices("0011x", k=10)) for _ in range(2))
                lines.extend([f"at {t} bus {bus}", f"at {t} mask {mask}"])
            # Direct center uses bus[6:5]. After a second binding the very
            # same module's two selected bits correspond to bus[7:6].
            record(rows, t, bus, mask, equal(bus[-1], mask[-1]), equal(bus, mask),
                   equal(bus[2:6], mask[3:7]), bus[3:5], bus[2:4])
        names = ["bus[9:0]", "mask[9:0]", "flag", "allbits[9:0]", "nibble[3:0]",
                 "center[1:0]", "shifted[1:0]"]
        self.verify("\n".join(lines), names, rows, default_probes=True)

    def test_nested_clock_controls_and_delayed_output(self):
        lines = """module pipe payload clk ctrl -> out
use inner stage payload clk ctrl[1] ctrl[0] -> head
dff out head clk init 111 edge falling after 1
end
module stage word clk en rst -> result
gate inv NOT word
dff result inv clk init 000 enable en reset rst 101 edge falling
end
clock fast 2
clock slow 3
input bundle[5:0] 000000
input control[3:0] 0000
use u0 pipe bundle[5:3] fast control[3:2] -> y0
use u1 pipe bundle[2:0] slow control[1:0] -> y1
probe fast slow bundle control y0 y1 u0__head u1__head u0__inner__inv u1__inner__inv
until 96""".splitlines()
        rows = []
        rng = random.Random(731)
        heads, outputs = ["000"] * 2, ["111"] * 2
        pending = [{}, {}]
        for t in range(97):
            data = "".join(rng.choices("0011x", k=6))
            ctrl = "".join(rng.choices("0011x", k=4))
            lines += [f"at {t} bundle {data}", f"at {t} control {ctrl}"]
            inverted = data.translate(str.maketrans("01", "10"))
            words = [inverted[:3], inverted[3:]]
            for i, period in enumerate((4, 6)):
                outputs[i] = pending[i].get(t, outputs[i])
                if t and t % period == 0:
                    pending[i][t + 1] = heads[i]
                    candidate = choose(ctrl[2 * i], heads[i], words[i])
                    heads[i] = choose(ctrl[2 * i + 1], candidate, "101")
            record(rows, t, str(t // 2 % 2), str(t // 3 % 2), data, ctrl, *outputs, *heads, *words)
        names = ["fast", "slow", "bundle[5:0]", "control[3:0]", "y0[2:0]", "y1[2:0]",
                 "u0__head[2:0]", "u1__head[2:0]", "u0__inner__inv[2:0]", "u1__inner__inv[2:0]"]
        self.verify("\n".join(lines), names, rows)

    def test_independent_memories_and_public_bindings(self):
        lines = """module bank ra wa word we clk -> data code
ram data ra wa word we clk init 00 01 10 11
rom code data 10 11 01 00
end
clock tick 2
input rd[1:0] 00
input wr[1:0] 00
input payload[1:0] 00
input en[1:0] 00
use a bank rd wr payload en[1] tick -> qa ca
use b bank rd wr payload en[0] tick -> qb cb
probe qa ca qb cb
until 95""".splitlines()
        tables = [list(range(4)), list(range(4))]
        codes = ["10", "11", "01", "00"]
        rows = []
        for t in range(96):
            read = t % 4
            write = (t // 4) % 4
            value = (write + 1 + t // 16) % 4
            enables = (1, 2, 0, 3, 1)[(t // 4) % 5]
            lines.extend([f"at {t} rd {read:02b}", f"at {t} wr {write:02b}",
                          f"at {t} payload {value:02b}", f"at {t} en {enables:02b}"])
            if t % 4 == 2:
                for i, bit in enumerate((2, 1)):
                    if enables & bit:
                        tables[i][write] = value
            a, b = (table[read] for table in tables)
            record(rows, t, f"{a:02b}", codes[a], f"{b:02b}", codes[b])
        self.verify("\n".join(lines), ["qa[1:0]", "ca[1:0]", "qb[1:0]", "cb[1:0]"], rows)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/modules.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
