"""Independent truth tables and wide sliced-word tests for comparison and ASR."""

import csv
from functools import lru_cache
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


MAX_SHIFT = (1 << 64) - 1
COMPARISONS = (("below", "LT"), ("no_more", "LE"), ("signed_below", "SLT"),
               ("signed_no_more", "SLE"))


def signed(value, width):
    return value - (1 << width) if value >= (1 << (width - 1)) else value


@lru_cache(None)
def completions(word):
    digits = ["01" if bit == "x" else bit for bit in word]
    return tuple(int("".join(bits), 2) for bits in itertools.product(*digits))


def limits(word, negative):
    # A sign bit contributes a negative weight. To minimize, set unknown
    # negative weights, and to maximize, set unknown positive weights.
    lo = hi = 0
    for i, bit in enumerate(reversed(word)):
        weight = 1 << i
        if negative and i == len(word) - 1:
            weight = -weight
        if bit == "1":
            lo += weight
            hi += weight
        elif bit == "x":
            lo += min(0, weight)
            hi += max(0, weight)
    return lo, hi


@lru_cache(None)
def order(a, b):
    if a.count("x") + b.count("x") <= 10:
        # Each operand pin gets an independent choice, even for LT a a.
        outcomes = []
        for u, v in itertools.product(completions(a), completions(b)):
            x, y = signed(u, len(a)), signed(v, len(b))
            outcomes.append((u < v, u <= v, x < y, x <= y))
        return tuple(str(int(bits[0])) if len(set(bits)) == 1 else "x"
                     for bits in zip(*outcomes))
    # Both order predicates are monotone, so extrema suffice for wide,
    # densely unknown patterns without enumerating exponentially many words.
    result = []
    for negative in (False, True):
        low, high = limits(a, negative)
        bottom, top = limits(b, negative)
        result.extend(("1" if high < bottom else "0" if low >= top else "x",
                       "1" if high <= bottom else "0" if low > top else "x"))
    return tuple(result)


@lru_cache(None)
def asr(word, count):
    size = len(word)
    amount = min(count, size)
    if word.count("x") > 5:
        return word[0] * amount + word[:size - amount]
    shifts = ((signed(x, size) >> amount) & ((1 << size) - 1) for x in completions(word))
    variants = [format(x, f"0{size}b") for x in shifts]
    return "".join(lane[0] if len(set(lane)) == 1 else "x" for lane in zip(*variants))


def expected(a, b, counts):
    return [*order(a, b), order(a, a)[0], order(a, a)[3], *(asr(a, n) for n in counts)]


def gates(left, right, width):
    counts = sorted({0, 1, width // 2, width - 1, width, width + 1, MAX_SHIFT})
    lines = [f"gate {name} {op} {left} {right}" for name, op in COMPARISONS]
    lines += [f"gate itself LT {left} {left}", f"gate reflexive SLE {left} {left}"]
    suffix = f"[{width - 1}:0]" if width > 1 else ""
    lines += [f"gate shifted{i}{suffix} ASR {left} {n}" for i, n in enumerate(counts)]
    labels = [line.split()[1] for line in lines]
    return lines, labels, counts


def wide_pairs(width):
    zero, ones = "0" * width, "1" * width
    minimum, maximum = "1" + zero[1:], "0" + ones[1:]
    uncertain = "x" * width
    boundary = [zero, ones, minimum, maximum, uncertain, "x" + zero[1:], "x" + ones[1:],
                "0" + uncertain[1:], "1" + uncertain[1:]]
    yield from itertools.product(boundary, repeat=2)
    rng = random.Random(5600 + width)
    for i in range(30):
        a = list(format(rng.getrandbits(width), f"0{width}b"))
        b = a.copy() if i % 2 else list(format(rng.getrandbits(width), f"0{width}b"))
        b[-1] = str(1 - int(a[-1]))
        for word in (a, b):
            for j in rng.sample(range(width), i % 4):
                word[j] = "x"
        yield "".join(a), "".join(b)


class Order(unittest.TestCase):
    def compare(self, command, lines, expected_rows, *flags):
        p = subprocess.run([EXE, command, "-", *flags], input="\n".join(lines) + "\n",
                           text=True, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0, p.stderr)
        actual = csv.reader(io.StringIO(p.stdout), strict=True)
        for i, (got, wanted) in enumerate(itertools.zip_longest(actual, expected_rows)):
            self.assertEqual(got, wanted, f"{command} CSV row {i}")

    def test_exhaustive_truth(self):
        for width, alphabet in itertools.product(range(1, 5), ("01", "01x")):
            with self.subTest(width=width, digits=alphabet):
                logic, names, counts = gates("a", "b", width)
                suffix = f"[{width - 1}:0]" if width > 1 else ""
                lines = [f"input a {'0' * width}", f"input b {'1' * width}", *logic,
                         "probe " + " ".join(names)]
                rows = [["time_ns", "drive.a" + suffix, "drive.b" + suffix,
                         *("expect." + name for name in names)]]
                words = ["".join(bits) for bits in itertools.product(alphabet, repeat=width)]
                for i, (a, b) in enumerate(itertools.product(words, repeat=2)):
                    rows.append([str(i), a, b, *expected(a, b, counts)])
                self.compare("truth", lines, rows, *(["--ternary"] if "x" in alphabet else []))

    def test_sliced_operands_and_wide_boundaries(self):
        for width in (5, 9, 63, 64, 65, 129):
            with self.subTest(width=width):
                left, right = f"left[{width}:1]", f"right[{width}:1]"
                logic, names, counts = gates(left, right, width)
                # Opposite padding outside each operand must not determine
                # the sign, the final low bit or the arithmetic shift fill.
                lines = [f"input left 1{'0' * width}0", f"input right 0{'1' * width}1",
                         *logic, "probe " + " ".join([left, right, *names])]
                rows = [["time_ns", left, right, *names]]
                for t, (a, b) in enumerate(dict.fromkeys(wide_pairs(width))):
                    lines.extend([f"at {t} {left} {a}", f"at {t} {right} {b}"])
                    rows.append([str(t), a, b, *expected(a, b, counts)])
                lines.append(f"until {len(rows) - 2}")
                self.compare("run", lines, rows)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/order_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
