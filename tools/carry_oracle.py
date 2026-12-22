#!/usr/bin/env python3
"""Count ternary ripple-adder precision exactly, without enumerating wide words.

Each lower prefix needs just its set of possible binary carries, the carry
computed by the ternary circuit, and whether a *visible sum bit* was lost.
The next input pair is independent of every lower bit. Thus all pair/carry
combinations are attainable. Split the joint integer totals into sum and carry
sets only after adding. Their correlation cannot affect higher columns.

Run with Python 3.9+. The CSV uses bit 0 for the LSB and bit width for carry.
The OR/XOR column identifies the inner carry propagator. An 'all' row counts
bit observations, except patterns and patterns_with_loss, which count words.
"""

import argparse
import csv
from collections import Counter
from dataclasses import dataclass
from itertools import product
import sys


X = 2
OPTIONS = ((0,), (1,), (0, 1))
PAIRS = tuple(product(range(3), repeat=2))


def consensus(possibilities):
    return next(iter(possibilities)) if len(possibilities) == 1 else X


def reference(a, b, carries):
    totals = {x + y + c for x in OPTIONS[a] for y in OPTIONS[b] for c in carries}
    return consensus({n % 2 for n in totals}), frozenset(n // 2 for n in totals)


def and3(a, b):
    return 0 if 0 in (a, b) else 1 if a == b == 1 else X


def or3(a, b):
    return 1 if 1 in (a, b) else 0 if a == b == 0 else X


def xor3(a, b):
    return X if X in (a, b) else a ^ b


def stage(a, b, carry, propagate):
    return (xor3(xor3(a, b), carry),
            or3(and3(a, b), and3(propagate(a, b), carry)))


@dataclass
class Counts:
    ref_0: int = 0
    ref_1: int = 0
    ref_x: int = 0
    lost_0: int = 0
    lost_1: int = 0

    def record(self, truth, observed, weight):
        if observed != X and observed != truth:
            raise AssertionError(f"unsound known output {observed} for reference {truth}")
        if truth == 0:
            self.ref_0 += weight
            if observed == X:
                self.lost_0 += weight
        elif truth == 1:
            self.ref_1 += weight
            if observed == X:
                self.lost_1 += weight
        else:
            self.ref_x += weight
        return truth != observed

    def row(self, width, name, bit, any_loss):
        known = self.ref_0 + self.ref_1
        lost = self.lost_0 + self.lost_1
        patterns = 9 ** width
        samples = patterns * (width + 1 if bit == "all" else 1)
        if known + self.ref_x != samples or any_loss > min(patterns, lost):
            raise AssertionError("inconsistent observation or word counts")
        return (width, name, bit, patterns, self.ref_0, self.ref_1, known, self.ref_x,
                known - lost, self.ref_x + lost, self.lost_0, self.lost_1, lost, any_loss)


def distribution(width, propagate):
    bits = [Counts() for _ in range(width + 1)]
    states = Counter({(frozenset({0}), 0, False): 1})
    for i in range(width):
        following = Counter()
        # All higher ternary digits are free for this sum-bit observation.
        suffixes = 9 ** (width - i - 1)
        for (carries, carry, lost), count in states.items():
            for a, b in PAIRS:
                truth, next_set = reference(a, b, carries)
                observed, next_carry = stage(a, b, carry, propagate)
                missed = bits[i].record(truth, observed, count * suffixes)
                following[next_set, next_carry, lost or missed] += count
        states = following

    # Only the last carry is visible. A temporary loss inside the chain
    # can disappear before any output pin differs from its reference.
    any_loss = 0
    for (carries, carry, lost), count in states.items():
        missed = bits[width].record(consensus(carries), carry, count)
        if lost or missed:
            any_loss += count
    return bits, any_loss


def brute(width, propagate):
    """Independent integer additions for every completion of both operands."""
    words = {}
    for digits in product(range(3), repeat=width):
        words[digits] = [sum(v << i for i, v in enumerate(bits))
                         for bits in product(*(OPTIONS[d] for d in digits))]
    bits = [Counts() for _ in range(width + 1)]
    any_loss = 0
    for a, b in product(words, repeat=2):
        sums = {x + y for x in words[a] for y in words[b]}
        carry, lost = 0, False
        for i in range(width + 1):
            truth = consensus({(v >> i) & 1 for v in sums})
            if i < width:
                observed, carry = stage(a[i], b[i], carry, propagate)
            else:
                observed = carry
            lost |= bits[i].record(truth, observed, 1)
        any_loss += lost
    return bits, any_loss


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--totals", action="store_true", help="omit per-bit rows")
    args = parser.parse_args()
    rows = []
    for width in range(1, 9):
        for name, propagate in (("OR", or3), ("XOR", xor3)):
            bits, any_loss = distribution(width, propagate)
            if width <= 4 and (bits, any_loss) != brute(width, propagate):
                raise AssertionError(f"completion check failed at width {width} for {name}")
            total = Counts(*(sum(getattr(b, field) for b in bits) for field in vars(Counts())))
            rows.append(total.row(width, name, "all", any_loss))
            if not args.totals:
                for i, b in enumerate(bits):
                    rows.append(b.row(width, name, i, b.lost_0 + b.lost_1))
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(("width", "propagator", "bit", "patterns", "ref_0", "ref_1",
                     "ref_known", "ref_ambiguous", "known", "ambiguous",
                     "lost_0", "lost_1", "lost_bits", "patterns_with_loss"))
    output.writerows(rows)


if __name__ == "__main__":
    main()
