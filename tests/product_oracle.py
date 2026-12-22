"""Differential tests of complete products and their halves, including ternary inputs."""

import csv
from functools import lru_cache
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


OPS = (("low", "MUL", 1), ("high", "MULH", 1), ("signed", "SMULH", 1),
       ("wide", "UMUL", 2), ("signed_full", "SMUL", 2))
OUTPUTS = " ".join(name for name, _, _ in OPS)


def label(name, width):
    return name if width == 1 else f"{name}[{width - 1}:0]"


def full_products(a, b, width):
    # Python integers have no intermediate overflow. Convert the signed
    # product back to a 2w-bit word before splitting it at the midpoint.
    base = 1 << width
    x = a - base if 2 * a >= base else a
    y = b - base if 2 * b >= base else b
    unsigned = format(a * b, f"0{2 * width}b")
    signed = format((x * y) % (base * base), f"0{2 * width}b")
    return unsigned[width:], unsigned[:width], signed[:width], unsigned, signed


@lru_cache(None)
def fillings(word):
    choices = ["01" if bit == "x" else bit for bit in word]
    return tuple(int("".join(bits), 2) for bits in itertools.product(*choices))


def reference(a, b):
    if a == "0" * len(a) or b == "0" * len(b):
        return full_products(0, 0, len(a))
    products = [full_products(x, y, len(a)) for x in fillings(a) for y in fillings(b)]
    if len(products) == 1:
        return products[0]
    return tuple("".join(bits[0] if len(set(bits)) == 1 else "x" for bits in zip(*words))
                 for words in zip(*products))


def gates(a, b, width):
    # Check explicit output widths on two gates and inferred widths on the rest.
    for name, op, factor in OPS:
        out = label(name, width * factor) if op in ("MULH", "SMUL") else name
        yield f"gate {out} {op} {a} {b}"


def vectors(width):
    fmt = f"0{width}b"
    sign = 1 << (width - 1)
    boundaries = [0, 1, 2, sign - 1, sign, sign + 1, 2 * sign - 2, 2 * sign - 1]
    for a, b in itertools.product(boundaries, repeat=2):
        yield format(a, fmt), format(b, fmt)
    zeros, ones = "0" * width, "1" * width
    yield "x" * width, zeros
    yield zeros, "x" * width
    yield "x" + zeros[1:], ones
    yield ones, "x" + ones[1:]
    yield "1" + zeros[1:], "x" + zeros[1:-1] + "1"
    rng = random.Random(5700 + width)
    for i in range(24):
        a, b = (list(format(rng.getrandbits(width), fmt)) for _ in range(2))
        for word in (a, b):
            for pos in rng.sample(range(width), i % 4):
                word[pos] = "x"
        yield "".join(a), "".join(b)


class Products(unittest.TestCase):
    def check(self, command, flags, lines, header, pairs):
        p = subprocess.run([EXE, command, "-", *flags], input="\n".join(lines) + "\n",
                           text=True, capture_output=True, timeout=90)
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = csv.reader(io.StringIO(p.stdout), strict=True)
        self.assertEqual(next(rows, None), header)
        for i, (a, b) in enumerate(pairs):
            row = next(rows, [])
            self.assertEqual(row[:3], [str(i), a, b])
            self.assertEqual(len(row), 3 + len(OPS))
            low, high, signed_high, wide, signed_full = row[3:]
            # The two halves must agree with the full product even where
            # independent implementations could differ in x pessimism.
            self.assertEqual(wide, high + low, f"UMUL halves for {a} times {b}")
            self.assertEqual(signed_full, signed_high + low, f"SMUL halves for {a} times {b}")
            exact = reference(a, b)
            if "x" not in a + b or "0" * len(a) in (a, b):
                self.assertEqual(tuple(row[3:]), exact, f"{a} times {b}")
                continue
            # Pessimism is permitted. Every bit reported as known must agree
            # with all independent binary completions of both operand pins.
            for (_, op, _), actual, consensus in zip(OPS, row[3:], exact):
                self.assertEqual(len(actual), len(consensus))
                for bit, (value, expected) in enumerate(zip(actual[::-1], consensus[::-1])):
                    if value != "x" and value != expected:
                        self.fail(f"{op}({a}, {b}) bit {bit} gave {value}, consensus {expected}")
        self.assertIsNone(next(rows, None))

    def test_exhaustive_binary_and_ternary_truth(self):
        for alphabet, maximum in (("01", 5), ("01x", 4)):
            for width in range(1, maximum + 1):
                with self.subTest(width=width, alphabet=alphabet):
                    lines = [f"input a {'0' * width}", f"input b {'0' * width}",
                             *gates("a", "b", width), f"probe {OUTPUTS}"]
                    header = ["time_ns", *("drive." + label(n, width) for n in ("a", "b")),
                              *("expect." + label(n, width * factor) for n, _, factor in OPS)]
                    words = map("".join, itertools.product(alphabet, repeat=width))
                    pairs = itertools.product(words, repeat=2)
                    self.check("truth", ["--ternary"] if "x" in alphabet else [], lines, header, pairs)

    def test_disjoint_slices_and_signed_boundaries(self):
        for width in (7, 17, 33, 65):
            with self.subTest(width=width):
                # An unknown spacer lies between the two operand slices.
                a, b = f"packed[{2 * width + 1}:{width + 2}]", f"packed[{width}:1]"
                lines = [f"input packed 1{'0' * width}x{'0' * width}0", *gates(a, b, width),
                         f"probe {a} {b} {OUTPUTS}"]
                pairs = list(dict.fromkeys(vectors(width)))
                for t, (left, right) in enumerate(pairs):
                    lines.extend([f"at {t} {a} {left}", f"at {t} {b} {right}"])
                lines.append(f"until {len(pairs) - 1}")
                header = ["time_ns", a, b, *(label(n, width * factor) for n, _, factor in OPS)]
                self.check("run", [], lines, header, pairs)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/product_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
