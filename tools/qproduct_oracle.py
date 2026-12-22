#!/usr/bin/env python3
"""Exact Q1.7 product error histograms from just 256 product residues.

Each signed byte visits every residue modulo 256 once. For each k=0..7
there are 128 / 2**k first operands divisible by exactly 2**k. Each has
2**k second operands for every product residue divisible by 2**k. Thus
each eligible k contributes 128 pairs. A zero first operand contributes
another 256 pairs to residue zero.

Write a*b = 128*q + r with 0 <= r < 128, including for negative products.
The low byte gives both the rounding remainder and the parity of q.
"""

import csv
import sys
from collections import Counter


def counts() -> dict[str, Counter]:
    """Map each policy to counts by signed error 128*stored_code - a*b."""
    rows = {name: Counter() for name in ("wrapped", "clipped", "half_up", "even")}
    for residue in range(256):
        # For nonzero t, bit_length(t & -t) counts eligible values of k.
        pairs = 128 * (residue & -residue).bit_length() if residue else 8 * 128 + 256
        odd, r = divmod(residue, 128)
        if residue == 0:
            # Only (-128)*(-128) reaches code +128. Every other ideal
            # code lies in [-127, 127], even before rounding.
            pairs -= 1
            for name, histogram in rows.items():
                histogram[-256 * 128 if name == "wrapped" else -128] += 1
        rows["wrapped"][-r] += pairs
        rows["clipped"][-r] += pairs
        rows["half_up"][128 - r if r >= 64 else -r] += pairs
        round_up = r > 64 or (r == 64 and odd)
        rows["even"][128 - r if round_up else -r] += pairs
    return rows


if __name__ == "__main__":
    distributions = counts()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("error_128", *distributions))
    for error in sorted(set().union(*distributions.values())):
        writer.writerow((error, *(hist[error] for hist in distributions.values())))
