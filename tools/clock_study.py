#!/usr/bin/env python3
"""Measure phase-dependent capture of a 4 ns pulse repeating every 48 ns."""
import argparse
from bisect import bisect_right
import csv
import io
from math import gcd
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OFFSETS = range(2, 49, 2)
PERIODS = range(24, 73, 2)
COUNT = 24


def level(t):
    return int((t - 1) % 48 < 4)


def expected_hits(period, first):
    # Only even sample times occur. Number their positions 0..23.
    # High positions are 0 and 1. The stride partitions this ring into
    # d residue classes. Each reachable position is visited d times.
    d = gcd(period // 2, COUNT)
    start = first // 2 - 1
    return d * sum((start - active) % d == 0 for active in (0, 1))


def circuit(period):
    lines = ["clock pulse 44/4 first 1"]
    registers = []
    for first in OFFSETS:
        q = f"q{first}"
        registers.append(q)
        lines.append(f"clock tick{first} {period//2} first {first}")
        lines.append(f"dff {q} pulse tick{first} init 0")
        for n in range(COUNT):
            t = first + period*n
            lines.append(f"expect {t} {q} {level(t)}")
    lines.append("probe " + " ".join(registers))
    lines.append(f"until {max(OFFSETS) + period*(COUNT-1)}")
    return "\n".join(lines) + "\n"


def audit(exe):
    data = {}
    for period in PERIODS:
        p = subprocess.run([exe, "run", "-", "--stats"], input=circuit(period),
                           text=True, capture_output=True, check=True, timeout=15)
        if "checks=576 failures=0" not in p.stderr:
            raise ValueError(f"unexpected check count for period {period}")
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        times = [int(row["time_ns"]) for row in rows]
        if not times or times[0] != 0 or times != sorted(set(times)):
            raise ValueError("bad event order")
        for first in OFFSETS:
            samples = [first + period*n for n in range(COUNT)]
            bits = "".join(rows[bisect_right(times, t)-1][f"q{first}"] for t in samples)
            if bits != "".join(str(level(t)) for t in samples):
                raise ValueError(f"wrong sampled trace at {period}, {first}")
            if bits.count("1") != expected_hits(period, first):
                raise ValueError(f"phase class prediction failed for {period}, {first}")
            data[period, first] = bits
        if sum(data[period, first].count("1") for first in OFFSETS) != 48:
            raise ValueError(f"high sample count changed at {period}")

    demo = ROOT / "examples/clock_walk.ew"
    for period, name in ((48, "miss"), (50, "seen")):
        p = subprocess.run([exe, "capture", demo, "--register", name, "--signals", "pulse", "--phase", "sample"],
                           text=True, capture_output=True, check=True, timeout=15)
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        values = [row["pulse"] for row in rows]
        if [int(r["time_ns"]) for r in rows] != [8 + period*n for n in range(COUNT)]:
            raise ValueError("unexpected sample times in the two-clock demo")
        if "".join(values) != data[period, 8]:
            raise ValueError("capture and run disagree")
    return data


def artifacts(data):
    from clock_chart import chart
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(["period_ns", "first_rise_ns", "high_samples", "sample_bits"])
    for (period, first), bits in data.items():
        out.writerow([period, first, bits.count("1"), bits])
    return {"clock-study.csv": buf.getvalue().encode("ascii"),
            "clock-study.svg": chart(data).encode("utf-8")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true", help="regenerate checked-in data and figure")
    parser.add_argument("--emit", type=int, choices=PERIODS, help="emit one self-checking netlist")
    args = parser.parse_args()
    if args.emit:
        if args.write:
            parser.error("choose --write or --emit")
        print(circuit(args.emit), end="")
        return
    data = audit(args.binary.resolve(strict=True))
    print(f"Checked {len(data)} schedules and {len(data)*COUNT:,} samples.")
    for period in (46, 48, 50):
        counts = [data[period, first].count("1") for first in OFFSETS]
        print(f"{period} ns sampler: {sum(counts)} high samples, {counts.count(0)} of 24 offsets miss every pulse.")
    for name, content in artifacts(data).items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(content)
        elif path.read_bytes() != content:
            raise ValueError(f"{name} is stale")


if __name__ == "__main__":
    main()
