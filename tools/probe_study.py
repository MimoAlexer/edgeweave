#!/usr/bin/env python3
"""Measure every nonempty selection of outputs on the eight-bit adder."""
import argparse
import csv
import io
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ADDER = ROOT / "examples/ripple8.ew"
HEADER = ["observed_8_to_0", "observed_count", "detectable_faults", "minimum_tests", "witness_cases"]


def positions(mask):
    return [bit for bit in range(8, -1, -1) if mask & (1 << bit)]


def measure(exe, mask):
    bits = positions(mask)
    outputs = [f"result[{i}]" for i in bits]
    p = subprocess.run([exe, "faults", ADDER, "--signals", ",".join(outputs), "--minimum", "--stats"],
                       text=True, capture_output=True, check=True, timeout=30)
    table = list(csv.reader(io.StringIO(p.stdout)))
    stats = dict(field.split("=") for field in p.stderr.split())
    cases = [int(row[0]) for row in table[1:]]
    if stats["minimum_tests"] != str(len(cases)) or stats["faults"] != "188":
        raise ValueError(f"inconsistent statistics for mask {mask}")
    if table[0] != ["time_ns", "drive.left[7:0]", "drive.right[7:0]", *("expect." + y for y in outputs)]:
        raise ValueError(f"unexpected vector header for mask {mask}")
    for test, row in zip(cases, table[1:]):
        a, b = divmod(test, 256)
        if row[1:] != [f"{a:08b}", f"{b:08b}", *(str((a + b) >> j & 1) for j in bits)]:
            raise ValueError(f"bad vector for mask {mask}")
    return [f"{mask:09b}", len(bits), int(stats["detected"]), len(cases), " ".join(map(str, cases))]


def measure_all(exe, output):
    out = csv.writer(output, lineterminator="\n")
    out.writerow(HEADER)
    for mask in range(1, 512):
        out.writerow(measure(exe, mask))
        if mask % 32 == 0:
            output.flush()

def smaller_than_three_possible(targets):
    # Small fallback. Partition inputs by the complete set of faults
    # detected, then compare every pair of distinct signatures.
    parts = {0: (1 << 65536) - 1}
    for j, support in enumerate(targets):
        next_parts = {}
        for signature, cases in parts.items():
            if cases & support:
                next_parts[signature | (1 << j)] = cases & support
            if cases & ~support:
                next_parts[signature] = cases & ~support
        parts = next_parts
        if len(parts) > 64:
            raise ValueError("too many signatures for the small fallback")
    return any(a | b == (1 << len(targets)) - 1 for a in parts for b in parts)


def proves_lower_bound(hits, goal):
    # A collection of disjoint detecting sets needs one distinct test
    # per set. When trying to match that bound, every remaining fault
    # confined to one group also constrains the test chosen there.
    popcount = getattr(int, "bit_count", lambda x: bin(x).count("1"))
    minimal = []
    for x in sorted(filter(bool, hits), key=popcount):
        if all(x & y != y for y in minimal):
            minimal.append(x)
    for seed in minimal[:8]:
        occupied, groups = seed, [seed]
        for support in minimal:
            if not occupied & support:
                occupied |= support
                groups.append(support)
        if len(groups) >= goal:
            return True
        if len(groups) != goal - 1:
            continue
        possible = groups.copy()
        for support in minimal:
            choices = [j for j, bits in enumerate(groups) if support & bits]
            if not choices:
                return True
            if len(choices) == 1:
                i = choices[0]
                possible[i] &= support
                if not possible[i]:
                    return True
    return goal == 3 and not smaller_than_three_possible(minimal)


def audit(table):
    from ripple_fault_oracle import bit_masks
    data = bit_masks()
    if len(table) != 512 or table[0] != HEADER or len(data) != 188:
        raise ValueError("expected 511 observation sets and 188 candidate faults")
    result = {}
    for mask, row in enumerate(table[1:], 1):
        bits = positions(mask)
        name, count, detectable, minimum, selections = row
        cases = [int(i) for i in selections.split()]
        if (name != f"{mask:09b}" or int(count) != len(bits) or int(minimum) != len(cases)
                or not cases or cases != sorted(set(cases)) or not 0 <= cases[0] <= cases[-1] < 65536):
            raise ValueError(f"invalid cases or observation mask {mask}")
        suite = sum(1 << i for i in cases)
        hits = []
        for patterns in data.values():
            exposed = 0
            for bit in bits:
                exposed |= patterns[bit]
            if exposed and not exposed & suite:
                raise ValueError(f"missing detection at mask {mask}")
            hits.append(exposed)
        if sum(map(bool, hits)) != int(detectable):
            raise ValueError(f"fault count at mask {mask}")
        if not proves_lower_bound(hits, len(cases)):
            raise ValueError(f"missing minimum proof for mask {mask}")
        result[mask] = (int(detectable), int(minimum))

    # Fix the carry and compare an additional probe at bit 7 or bit 4.
    sets = [{fault for fault, bits in data.items() if bits[8] | bits[second]} for second in (7, 4)]
    if (len(sets[0] & sets[1]), len(sets[0] - sets[1]), len(sets[1] - sets[0])) != (97, 12, 12):
        raise ValueError("probe comparison changed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--all", action="store_true", help="rerun all 511 native searches")
    parser.add_argument("--write", action="store_true", help="regenerate the CSV and chart")
    args = parser.parse_args()
    exe = args.binary.resolve(strict=True)
    path = ROOT / "docs/probe-study.csv"
    if args.all or args.write:
        out = io.StringIO()
        measure_all(exe, out)
        content = out.getvalue()
        if not args.write and content != path.read_text(encoding="ascii"):
            raise ValueError("saved searches differ from the full CLI sweep")
    else:
        content = path.read_text(encoding="ascii")
    table = list(csv.reader(io.StringIO(content)))
    if not args.all and not args.write:
        for mask in (1, 84, 256, 272, 384, 510, 511):
            if list(map(str, measure(exe, mask))) != table[mask]:
                raise ValueError(f"native search differs at mask {mask}")
    result = audit(table)
    from probe_chart import chart
    svg = chart(result).encode("utf-8")
    figure = path.with_suffix(".svg")
    if args.write:
        path.write_bytes(content.encode("ascii"))
        figure.write_bytes(svg)
    elif figure.read_bytes() != svg:
        raise ValueError("probe-study.svg is stale")
    print(f"Verified {len(result)} observation sets on 188 faults across 65,536 input pairs.")
    for bit in reversed(range(8)):
        detected, tests = result[256 | (1 << bit)]
        print(f"carry and bit {bit}  detected={detected} minimum_tests={tests}")


if __name__ == "__main__":
    main()
