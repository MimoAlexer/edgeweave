#!/usr/bin/env python3
"""Exact precision counts for three signed floor-midpoint circuits.

The dynamic program reads one pair of ternary digits per column. There
are nine choices per column, but only a constant number of prefix states.
Run this file to cross-check widths 1 through 4 by explicit completions
and print a CSV in xprop order. Requires Python 3.9+ and no simulator.
"""

import argparse
import csv
import sys
from collections import Counter, defaultdict
from itertools import product


X = 2
OPTIONS = ((0,), (1,), (0, 1))
PAIRS = tuple(product(range(3), repeat=2))
SIGNALS = ("corrected", "reference", "biased")
FIELDS = ("patterns", "exact_known", "sim_known", "lost_zero", "lost_one", "ambiguous")


def consensus(bits):
    return next(iter(bits)) if len(bits) == 1 else X


def flip(bit):
    return X if bit == X else 1 - bit


def stage(a, b, carry):
    """Ternary parity and majority for an OR-propagate full adder."""
    inputs = (a, b, carry)
    total = X if X in inputs else a ^ b ^ carry
    outgoing = 1 if inputs.count(1) >= 2 else 0 if inputs.count(0) >= 2 else X
    return total, outgoing


def summarize(width, observations):
    rows = {}
    for name in SIGNALS:
        for bit in reversed(range(width)):
            column = observations[name, bit]
            for (exact, sim), weight in column.items():
                if weight and sim != X and sim != exact:
                    raise AssertionError(f"{name}[{bit}] returned {sim} for consensus {exact}")
            patterns = sum(column.values())
            if patterns != 9**width:
                raise AssertionError(f"{name}[{bit}] has {patterns} patterns")
            known = column[0, 0] + column[1, 1]
            zeros, ones = column[0, X], column[1, X]
            rows[f"{name}[{bit}]"] = dict(patterns=patterns, exact_known=known + zeros + ones,
                                         sim_known=known, lost_zero=zeros, lost_one=ones,
                                         ambiguous=column[X, X])
    return rows


def counts(width=8):
    """Count all ordered ternary input pairs by output bit and outcome."""
    if not isinstance(width, int) or width < 1:
        raise ValueError("width must be a positive integer")
    observations = defaultdict(Counter)
    # Exact binary carries, simulated wide carry, previous shared bit,
    # and carry into the next unfinished column of the corrected adder.
    states = Counter({(frozenset({0}), 0, 0, 0): 1})
    for i in range(width):
        last = i == width - 1
        following = Counter()
        suffixes = 9 ** (width - i - 1)
        for (carries, wide, previous, correction), count in states.items():
            for a, b in PAIRS:
                # Every new digit can be paired with every prefix carry.
                choices = tuple(product(OPTIONS[a], OPTIONS[b], carries))
                totals = {x + y + c for x, y, c in choices}
                parity, next_wide = stage(a, b, wide)
                different, shared = stage(a, b, 0)
                # The sign bias only changes the last operand digits.
                biased, next_bias = stage(flip(a), flip(b), wide) if last else (parity, next_wide)
                next_correction = correction
                if i:
                    # Sum bit i becomes midpoint bit i-1. The shifted
                    # XOR for that column only becomes available now.
                    exact = consensus({value & 1 for value in totals})
                    corrected, next_correction = stage(previous, different, correction)
                    for name, sim in zip(SIGNALS, (corrected, parity, biased)):
                        observations[name, i - 1][exact, sim] += count * suffixes
                if not last:
                    next_set = frozenset(value >> 1 for value in totals)
                    following[next_set, next_wide, shared, next_correction] += count
                    continue

                # Signed total = (c - x - y) * 2**i + a nonnegative
                # remainder below 2**i. This sign test keeps each sign
                # digit correlated with its copy in sign extension.
                sign = consensus({int(c < x + y) for x, y, c in choices})
                corrected, _ = stage(shared, different, next_correction)
                reference, _ = stage(a, b, next_wide)
                for name, sim in zip(SIGNALS, (corrected, reference, flip(next_bias))):
                    observations[name, i][sign, sim] += count
        states = following
    return summarize(width, observations)


def brute(width):
    """Enumerate binary completions and simulate whole ternary word gates."""
    # Lift each binary gate separately. Repeated unknown pins are
    # independent at each gate, just as in three-valued simulation.
    def lift(op):
        return {(a, b): consensus({op(x, y) for x in OPTIONS[a] for y in OPTIONS[b]})
                for a, b in PAIRS}

    xor = lift(int.__xor__)
    land = lift(int.__and__)
    lor = lift(int.__or__)

    def add(a, b):
        result = []
        carry = 0
        for x, y in zip(a, b):
            result.append(xor[xor[x, y], carry])
            carry = lor[land[x, y], land[lor[x, y], carry]]
        return tuple(result)

    def bias(word):
        return word[:-1] + (xor[word[-1], 1],)

    def signed(bits):
        return sum(b << i for i, b in enumerate(bits)) - (bits[-1] << width)

    words = {word: tuple(signed(bits) for bits in product(*(OPTIONS[d] for d in word)))
             for word in product(range(3), repeat=width)}
    observations = defaultdict(Counter)
    for a, b in product(words, repeat=2):
        actual = {(x + y) // 2 for x in words[a] for y in words[b]}
        common = tuple(land[pair] for pair in zip(a, b))
        different = tuple(xor[pair] for pair in zip(a, b))
        corrected = add(common, different[1:] + different[-1:])
        reference = add(a + a[-1:], b + b[-1:])[1:]
        biased = bias(add(bias(a) + (0,), bias(b) + (0,))[1:])
        for i in range(width):
            exact = consensus({(value >> i) & 1 for value in actual})
            for name, result in zip(SIGNALS, (corrected, reference, biased)):
                observations[name, i][exact, result[i]] += 1
    return summarize(width, observations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=8)
    args = parser.parse_args()
    if args.width < 1:
        parser.error("--width must be positive")
    for width in range(1, 5):
        if brute(width) != counts(width):
            raise AssertionError(f"binary completion mismatch at width {width}")
    writer = csv.DictWriter(sys.stdout, fieldnames=("signal", *FIELDS), lineterminator="\n")
    writer.writeheader()
    for signal, values in counts(args.width).items():
        writer.writerow(dict(signal=signal, **values))


if __name__ == "__main__":
    main()
