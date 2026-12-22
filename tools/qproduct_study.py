#!/usr/bin/env python3
"""Measure quantization error over every ordered pair of signed bytes."""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import subprocess

from qproduct_chart import chart
from qproduct_oracle import counts

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("wrapped", "clipped", "half_up", "even")


def signed(bits, width):
    if len(bits) != width:
        raise ValueError(f"bad width for {bits}")
    return int(bits, 2) - (int(bits[0]) << width)


def evaluate(exe):
    design = ROOT / "examples/qproduct.ew"
    response = subprocess.run([exe, "truth", design], capture_output=True, text=True,
                              timeout=60, check=True)
    data = csv.reader(io.StringIO(response.stdout), strict=True)
    fields = ["time_ns", "drive.left[7:0]", "drive.right[7:0]", "expect.product[15:0]"]
    if next(data) != fields + [f"expect.{name}[7:0]" for name in NAMES]:
        raise ValueError("unexpected truth table")
    observed = {name: Counter() for name in NAMES}
    for i, row in enumerate(data):
        number, left, right, product, *rest = row
        if int(number) != i or divmod(i, 256) != (int(left, 2), int(right, 2)):
            raise ValueError("truth table incomplete or scrambled")
        a, b = signed(left, 8), signed(right, 8)
        p = a * b
        if signed(product, 16) != p:
            raise ValueError(f"bad product for {a} and {b}")
        # p/128 is exactly representable as a binary float. Python's
        # round() chooses the even integer on ties, including negatives.
        floor = p // 128
        exact = [((floor + 128) % 256) - 128, min(127, floor),
                 min(127, (p + 64) // 128), min(127, round(p / 128))]
        values = [signed(v, 8) for v in rest]
        if values != exact:
            raise ValueError(f"rounding mismatch for {a} and {b}: {values} vs {exact}")
        for name, v in zip(NAMES, values):
            observed[name][128 * v - p] += 1

    expected = counts()
    if observed != expected or any(sum(d.values()) != 65536 for d in observed.values()):
        raise ValueError("the native histogram differs from the modular count")
    details = []
    for err in sorted(set().union(*observed.values())):
        details.append(dict(error_128=err, **{k: hist[err] for k, hist in observed.items()}))
    summary = []
    for name, hist in observed.items():
        n = sum(hist.values())
        squared = sum(e*e*f for e, f in hist.items())
        if (squared % 128**2 or max(map(abs, hist)) % 128
                or sum(e*f for e, f in hist.items()) % 128
                or sum(abs(e)*f for e, f in hist.items()) % 128):
            raise ArithmeticError("expected exact whole-code aggregates")
        summary.append(dict(method=name, pairs=n, exact=hist[0],
                            maximum_error=max(map(abs, hist)) // 128,
                            signed_sum=sum(e*f for e, f in hist.items()) // 128,
                            absolute_sum=sum(abs(e)*f for e, f in hist.items()) // 128,
                            squared_sum=squared // 128**2))
    return summary, details


def table(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    stats, errors = evaluate(args.binary.resolve(strict=True))
    for row in stats:
        print("{method}: sum of squared errors {squared_sum:,}, signed sum {signed_sum:+,}.".format(**row))
    first = stats[0]
    print(f"Share of squared error from the worst input: "
          f"{first['maximum_error']**2/first['squared_sum']:.6%}.")
    files = {"qproduct-study.csv": table(stats), "qproduct-errors.csv": table(errors),
             "qproduct-study.svg": chart(stats, errors)}
    for filename, content in files.items():
        path = ROOT / "docs" / filename
        if args.write:
            path.write_bytes(content.encode("utf-8"))
        elif path.read_bytes() != content.encode("utf-8"):
            raise ValueError(f"{filename} is stale")


if __name__ == "__main__":
    main()
