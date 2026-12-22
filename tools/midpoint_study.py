#!/usr/bin/env python3
"""Check signed midpoint errors and ternary precision with independent references."""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/midpoint.ew"
METHODS = ("wrapped", "split", "corrected", "reference", "biased")


def signed(bits):
    return int(bits, 2) - 256*int(bits[0])


def binary(exe):
    p = subprocess.run([exe, "truth", DESIGN, "--signals", ",".join(METHODS + ("outside",))],
                       text=True, capture_output=True, check=True, timeout=30)
    counts = {name: Counter() for name in METHODS}
    joint = Counter()
    rows = csv.reader(io.StringIO(p.stdout))
    next(rows)
    for number, row in enumerate(rows):
        tag, left, right, *output, outside = row
        if int(tag) != number or divmod(number, 256) != (int(left, 2), int(right, 2)):
            raise RuntimeError("truth table order changed")
        x, y = signed(left), signed(right)
        target = (x+y)//2
        actual = list(map(signed, output))
        wrapped = ((x+y+128) % 256 - 128)//2
        split = x//2 + y//2
        if actual != [wrapped, split, target, target, target]:
            raise RuntimeError(f"bad midpoint at {x}, {y}: {actual}")
        if int(outside) != int(not min(x, y) <= wrapped <= max(x, y)):
            raise RuntimeError("signed order test disagrees with interval check")
        errors = [value-target for value in actual]
        if (errors[0] != 0) != (x+y < -128 or x+y > 127):
            raise RuntimeError("overflow region disagrees")
        if (errors[1] != 0) != (x % 2 == y % 2 == 1):
            raise RuntimeError("discarded low bits disagree")
        for name, error in zip(METHODS, errors):
            counts[name][error] += 1
        joint[tuple(errors[:2])] += 1
    summary = []
    for name, distribution in counts.items():
        total = sum(distribution.values())
        if total != 65536:
            raise RuntimeError("truth table incomplete")
        absolute = sum(abs(k)*v for k, v in distribution.items())
        signed_error = sum(k*v for k, v in distribution.items())
        summary.append(dict(method=name, pairs=total, wrong=total-distribution[0],
                            maximum_error=max(map(abs, distribution)), total_absolute_error=absolute,
                            mean_absolute_error=absolute/total, mean_signed_error=signed_error/total))
    if [r["wrong"] for r in summary] != [16384, 16384, 0, 0, 0]:
        raise RuntimeError("unexpected binary error counts")
    return summary, [dict(wrapped_error=a, split_error=b, pairs=n) for (a,b), n in sorted(joint.items())]


def ternary(exe):
    from midpoint_oracle import brute, counts
    for width in range(1, 5):
        if brute(width) != counts(width):
            raise RuntimeError(f"precision oracle mismatch at width {width}")
    expected = counts()
    p = subprocess.run([exe, "xprop", DESIGN, "--signals", "corrected,reference,biased",
                        "--max-cases", str(9**8)], text=True, capture_output=True, check=True, timeout=90)
    rows = list(csv.DictReader(io.StringIO(p.stdout)))
    if len(rows) != 24 or set(expected) != {r["signal"] for r in rows}:
        raise RuntimeError("unexpected ternary bit report")
    for row in rows:
        signal = row["signal"]
        for field, text in row.items():
            if field != "signal" and expected[signal][field] != int(text):
                raise ValueError(f"{signal}: mismatch for {field}")
    for name in METHODS[2:]:
        report = [r for r in rows if r["signal"].startswith(name + "[")]
        known = sum(int(r["exact_known"]) for r in report)
        lost = known - sum(int(r["sim_known"]) for r in report)
        print(f"{name}: {lost:,} of {known:,} known bits lost.")
    return rows


def table(rows):
    buf = io.StringIO()
    out = csv.DictWriter(buf, list(rows[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    return buf.getvalue()


def main():
    from midpoint_chart import chart
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve(strict=True)
    summary, joint = binary(exe)
    for row in summary:
        print(f"{row['method']}: {row['wrong']:,} errors. Mean absolute error {row['mean_absolute_error']:.2f}.")
    precision = ternary(exe)
    files = {"midpoint-study.csv": table(summary), "midpoint-errors.csv": table(joint),
             "midpoint-xprop.csv": table(precision), "midpoint-study.svg": chart(summary, joint)}
    for name, data in files.items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(data.encode("utf-8"))
        elif path.read_bytes() != data.encode("utf-8"):
            raise RuntimeError(f"{name} is stale")


if __name__ == "__main__":
    main()
