#!/usr/bin/env python3
"""Sliding-window oracle for the two 8x8 mask placements.

Use a cyclic reflected Gray sequence, gain 255 and a 128-sample enable
block. Time zero sets the baseline. The W-ns window ending at t covers
(max(0, t-W), t], so early windows can be shorter. Counts are unweighted
changes of settled binary gate outputs, including all 16 masking MUXes.
"""

import argparse
import csv
import sys
from functools import lru_cache
from itertools import accumulate
from operator import sub
from isolation_oracle import multiplier


PERIOD = 256
ON = PERIOD // 2
GAIN = 255


def bits(value):
    return [(value >> i) & 1 for i in range(8)]


def pack(levels):
    return sum(bit << i for i, bit in enumerate(levels))


def weight(word):
    return bin(word).count("1")  # Python 3.9


@lru_cache(maxsize=1)
def states():
    """Pack 369 multiplier levels and leave 16 bits for the masking gates."""
    ramp = [t ^ (t >> 1) for t in range(PERIOD)]
    if len(set(ramp)) != PERIOD or any(weight(x ^ ramp[i-1]) != 1 for i, x in enumerate(ramp)):
        raise AssertionError("invalid cyclic Gray sequence")
    table = []
    for a in ramp:
        gates, product = multiplier(bits(a), bits(GAIN))
        if pack(product) != a * GAIN or len(gates) != 369:
            raise AssertionError("incorrect 8x8 multiplier")
        table.append((pack(gates) << 16, pack(product), (a << 8) | GAIN))
    return tuple(table)


def trace(phase=43):
    """Return (mask_output, mask_inputs) toggle lists at t=1..512."""
    output, inputs = [], []
    for t, (body, product, operands) in enumerate(states()):
        enabled = (t - phase) % PERIOD < ON
        output.append(body | (product if enabled else 0))
        # A zero at both operands makes every unsigned multiplier gate low.
        inputs.append((body | operands) if enabled else 0)

    def transitions(stream):
        cycle = [weight(a ^ b) for a, b in zip(stream, stream[1:] + stream[:1])]
        return cycle * 2

    return transitions(output), transitions(inputs)


def peaks(events):
    """Map widths 1..256 to (toggles, start_ns, end_ns), earliest end wins."""
    prefix = list(accumulate(events, initial=0))
    result = {}
    for width in range(1, PERIOD + 1):
        # Scan every integer endpoint including t=0. Pad with the baseline
        # so endpoints before the first complete window are eligible.
        costs = list(map(sub, prefix, [0] * width + prefix))
        maximum = max(costs)
        end = costs.index(maximum)
        result[width] = maximum, max(0, end - width), end
    return result


def sweep():
    """Check every phase and count how often input masking lowers each peak."""
    summary = {w: dict(lower=0, equal=0, higher=0) for w in range(1, PERIOD + 1)}
    totals = [0, 0]
    for phase in range(PERIOD):
        output, inputs = trace(phase)
        left, right = peaks(output), peaks(inputs)
        for i, (events, maxima) in enumerate(((output, left), (inputs, right))):
            cost = sum(events[:PERIOD])
            totals[i] += cost
            # A full period can reach its maximum early when all
            # remaining steps through the first wrap are silent.
            last = max((t for t, n in enumerate(events[:PERIOD], 1) if n), default=0)
            if maxima[PERIOD] != (cost, 0, last):
                raise AssertionError("full-cycle cost or earliest tied start is incorrect")
            if maxima[1][0] != max(events):
                raise AssertionError("single timestamp maximum is incorrect")
        # The two isolation boundaries plus the interior span 129 edges.
        if right[ON+1][0] != right[PERIOD][0]:
            raise AssertionError("the complete active block should fit")
        for width in summary:
            diff = right[width][0] - left[width][0]
            summary[width]["lower" if diff < 0 else "higher" if diff > 0 else "equal"] += 1

    # Across every phase an interior edge is active ON-1 times, while
    # each level is charged once on entry and once on exit.
    def all_phases(nodes, masked):
        cycle = sum(weight(node ^ nodes[i-1]) for i, node in enumerate(nodes))
        return (ON-1)*cycle + 2*sum(map(weight, nodes)) if masked else PERIOD*cycle

    body, product, operands = zip(*states())
    expected = [all_phases(body, False) + all_phases(product, True),
                all_phases(body, True) + all_phases(operands, True)]
    if totals != expected:
        raise AssertionError("phase totals disagree with boundary accounting")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--phase", type=int, default=43)
    group.add_argument("--sweep", action="store_true", help="summarize all 256 phases")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    if args.sweep:
        writer.writerow(("width_ns", "lower", "equal", "higher"))
        for width, row in sweep().items():
            writer.writerow((width, row["lower"], row["equal"], row["higher"]))
    else:
        output, inputs = map(peaks, trace(args.phase))
        writer.writerow(("width_ns", "output_peak", "output_start", "output_end",
                         "inputs_peak", "inputs_start", "inputs_end"))
        for width in output:
            writer.writerow((width, *output[width], *inputs[width]))


if __name__ == "__main__":
    main()
