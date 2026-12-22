#!/usr/bin/env python3
"""Check exact test counts as more result bits become observable."""
import argparse
import csv
from functools import reduce
import io
import operator
from pathlib import Path
import subprocess

from ripple_fault_oracle import CASES, masks

ROOT = Path(__file__).resolve().parents[1]
ADDER = ROOT / "examples/ripple8.ew"


def signal(k):
    return "result[8]" if k == 8 else f"result[8:{k}]"


def cell(i, name):
    return f"dut__{'high' if i >= 4 else 'low'}__bit{i % 4}__{name}"


def lower_bound(k, hits):
    """Prove a bound from groups of faults with disjoint witness sets.

    A group needs at least one case. An empty common intersection raises
    that to two. Disjoint group unions let us add those lower bounds.
    """
    p, q = ("left[0]", 1), ("right[0]", 1)
    if k < 2:
        groups = [[(cell(1, "either"), s)] for s in (0, 1)]
        groups.append([p, q] + ([(cell(0, "partial"), 0)] if k == 0 else []))
    else:
        groups = [[(cell(i, "generated"), 0)] for i in range(k)]
        groups += [[(cell(i, "either"), 1)] for i in range(1, k)]
        groups += [[p], [q]]
    bound, occupied = 0, 0
    for group in groups:
        patterns = [hits[f] for f in group]
        available = reduce(operator.or_, patterns)
        if not all(patterns) or available & occupied:
            raise ValueError(f"invalid lower-bound witnesses for {signal(k)} at {group}")
        bound += 1 if reduce(operator.and_, patterns) else 2
        occupied |= available
    return bound


def row(i, k):
    left, right = divmod(i, 256)
    return [str(i), f"{left:08b}", f"{right:08b}", format((left + right) >> k, f"0{9-k}b")]


def verify_cover(k, hits, selected):
    if selected != sorted(set(selected)) or not selected or not 0 <= selected[0] <= selected[-1] < CASES:
        raise ValueError("bad case order or bounds")
    chosen = sum(1 << i for i in selected)
    necessary = 0
    for fault, mask in hits.items():
        witnesses = chosen & mask
        if mask and not witnesses:
            raise ValueError(f"missing witnesses for {fault}")
        if witnesses and not (witnesses & (witnesses - 1)):
            necessary |= witnesses
    if necessary != chosen:
        raise ValueError("redundant tests remain")


def csv_text(rows):
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def audit(exe):
    reference = masks()
    if len(reference) != 188:
        raise ValueError("unexpected number of named fault sites")
    results = []
    for k in reversed(range(9)):
        hits = {fault: masks_for_fault[k] for fault, masks_for_fault in reference.items()}
        command = [exe, "faults", ADDER, "--signals", signal(k)]
        report = subprocess.run(command, check=True, capture_output=True, text=True, timeout=45)
        expected = [["site", "stuck_at", "detecting_cases", "first_case"]]
        for (name, stuck), mask in hits.items():
            first = (mask & -mask).bit_length() - 1 if mask else ""
            expected.append([name, stuck, bin(mask).count("1"), first])
        if report.stdout != csv_text(expected):
            raise ValueError(f"fault report differs from independent mask model for {signal(k)}")
        suite = subprocess.run([*command, "--compact"], check=True, capture_output=True, text=True, timeout=45)
        header = ["time_ns", "drive.left[7:0]", "drive.right[7:0]", "expect." + signal(k)]
        greedy = [int(r[0]) for r in list(csv.reader(io.StringIO(suite.stdout)))[1:]]
        if suite.stdout != csv_text([header] + [row(i, k) for i in greedy]):
            raise ValueError("incorrect replay data")
        verify_cover(k, hits, greedy)

        # With only bit 0 hidden, a hand-picked suite beats the greedy
        # suite by one. Its low pairs include both 10 and 01.
        chosen = [256, 767, 21845, 43435] if k == 1 else greedy
        verify_cover(k, hits, chosen)
        minimum = lower_bound(k, hits)
        if len(chosen) != minimum:
            raise ValueError(f"lower and upper bounds differ for {signal(k)}")
        replay = csv_text([header] + [row(i, k) for i in chosen])
        subprocess.run([exe, "run", ADDER, "--vectors", "-", "--quiet"], text=True,
                       input=replay, check=True, timeout=15)
        graded = subprocess.run([exe, "faults", ADDER, "--vectors", "-"], text=True,
                                input=replay, check=True, capture_output=True, timeout=45)
        retained = [["site", "stuck_at", "detecting_times", "first_time_ns"]]
        for (name, stuck), mask in hits.items():
            times = [t for t in chosen if (mask >> t) & 1]
            retained.append([name, stuck, len(times), min(times, default="")])
        if graded.stdout != csv_text(retained):
            raise ValueError(f"CSV replay fault coverage differs for {signal(k)}")
        detectable = sum(bool(mask) for mask in hits.values())
        results.append((signal(k), detectable, len(greedy), minimum, chosen))
    return results


def artifacts(results):
    from fault_chart import chart
    rows = [["observed", "detectable", "greedy_tests", "minimum_tests", "minimum_case_indices"]]
    for name, count, greedy, minimum, selected in results:
        rows.append([name, count, greedy, minimum, " ".join(map(str, selected))])
    return {"fault-study.csv": csv_text(rows).encode("ascii"),
            "fault-study.svg": chart(results).encode("utf-8")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true", help="regenerate the checked CSV and figure")
    args = parser.parse_args()
    results = audit(args.binary.resolve(strict=True))
    for name, detectable, greedy, minimum, _ in results:
        print(f"{name:12} {detectable:3}/188 detectable  compact={greedy:2}  proven minimum={minimum:2}")
    for name, data in artifacts(results).items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(data)
        elif path.read_bytes() != data:
            raise ValueError(f"{name} is stale")


if __name__ == "__main__":
    main()
