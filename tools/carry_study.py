#!/usr/bin/env python3
"""Verify ternary carry precision with native truth tables and a carry-set oracle."""
import argparse
import csv
import io
from pathlib import Path
import re
import subprocess
import sys
import time

from carry_chart import chart

ROOT = Path(__file__).resolve().parents[1]


def stdout(exe, *args):
    proc = subprocess.run([exe, *args], text=True, capture_output=True, check=True, timeout=120)
    stats = {key: int(value) for key, value in re.findall(r"(\w+)=(\d+)", proc.stderr)}
    return proc.stdout, stats


def verify(exe, rows, largest):
    by_key = {(int(row["width"]), row["propagator"], row["bit"]): row for row in rows}
    circuits = {"OR": ROOT / "examples/ripple8.ew", "XOR": ROOT / "examples/ripple_xor.ew"}
    _, binary = stdout(exe, "equiv", *circuits.values(), "--stats", "--quiet")
    if (binary["cases"], binary["differing_cases"]) != (65536, 0):
        raise ValueError("unexpected binary comparison")
    # Compare the numeric sum as well as agreement between implementations.
    table, _ = stdout(exe, "truth", circuits["OR"])
    binary_rows = csv.reader(io.StringIO(table))
    next(binary_rows)
    count = 0
    for ordinal, left, right, observed in binary_rows:
        a, b = divmod(count, 256)
        if (int(ordinal), int(left, 2), int(right, 2), int(observed, 2)) != (count, a, b, a+b):
            raise ValueError(f"binary sum mismatch at {count}")
        count += 1
    if count != 65536:
        raise ValueError("incomplete binary sum table")
    print("Both adders verified on all 65,536 pairs of eight-bit inputs.")
    for width in range(1, largest + 1):
        for name, path in circuits.items():
            start = time.perf_counter()
            # For smaller widths, tie both high prefixes to zero and inspect
            # bits 0..width. Bit width is the carry out of the smaller adder.
            data, stats = stdout(exe, "xprop", path, "--max-cases", str(9**width), "--stats",
                                 "--inputs", f"left[{width-1}:0],right[{width-1}:0]",
                                 "--signals", f"result[{width}:0]")
            seconds = time.perf_counter() - start
            summary = by_key[width, name, "all"]
            pairs = {"patterns":"patterns", "lost_zero":"lost_0", "lost_one":"lost_1",
                     "sim_known":"known", "exact_known":"ref_known", "ambiguous":"ref_ambiguous"}
            def compare(actual, expected):
                for field, ref in pairs.items():
                    if int(actual[field]) != int(expected[ref]):
                        raise ValueError((width, name, expected["bit"], field, actual[field], expected[ref]))

            compare(stats, summary)
            if stats["loss_patterns"] != int(summary["patterns_with_loss"]):
                raise ValueError(f"pattern count mismatch at {width} bits, {name}")
            actual = list(csv.DictReader(io.StringIO(data)))
            if len(actual) != width + 1:
                raise ValueError("incomplete bit report")
            for bit, row in enumerate(reversed(actual)):
                if row["signal"] != f"result[{bit}]":
                    raise ValueError(f"unexpected signal {row['signal']}")
                compare(row, by_key[width, name, str(bit)])
            lost, total = stats["loss_patterns"], stats["patterns"]
            print(f"{width} bit  {name:>3s}  {lost:>10,}/{total:>10,}  "
                  f"{100*lost/total:>6.2f}%  {seconds:>7.3f} s")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT/"edgeweave")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="regenerate both checked-in study files")
    mode.add_argument("--quick", action="store_true", help="limit the native ternary sweep to widths 1–4")
    args = parser.parse_args()
    csv_data = subprocess.run([sys.executable, Path(__file__).with_name("carry_oracle.py")],
                              stdout=subprocess.PIPE, check=True, timeout=30).stdout
    rows = list(csv.DictReader(io.StringIO(csv_data.decode("ascii"))))
    if len(rows) != 104:
        raise ValueError("incomplete oracle output")
    verify(args.binary.resolve(strict=True), rows, 4 if args.quick else 8)
    artifacts = {"carry-study.csv": csv_data, "carry-study.svg": chart(rows).encode("utf-8")}
    for name, data in artifacts.items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(data)
        elif path.read_bytes() != data:
            raise SystemExit(f"{name} is stale")
    print("Independent counts and the checked-in figure agree.")


if __name__ == "__main__":
    main()
