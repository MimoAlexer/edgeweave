#!/usr/bin/env python3
"""Check a static-1 hazard across delay and sampling grids."""
import argparse
import csv
import io
from itertools import product
from pathlib import Path
import subprocess
import time
from hazard_chart import chart

ROOT = Path(__file__).resolve().parents[1]


def evaluate(exe, quick=False):
    old = (2,) if quick else range(13)
    new = (9,) if quick else range(13)
    delays = range(13)
    clocks = range(40, 65)
    args = [exe, "sweep", ROOT / "examples/mux_hazard.ew", "--delay", "old_path="+("2" if quick else "0:12"),
            "--delay", "new_path="+("9" if quick else "0:12"), "--delay", "mux=0:12",
            "--delay", "tick=40:64", "--signals", "mux,sampled,safe,guarded",
            "--from", "30", "--reject-x", "--stats"]
    start = time.perf_counter()
    proc = subprocess.run(args, capture_output=True, text=True, check=True, timeout=90)
    elapsed = time.perf_counter() - start
    reader = csv.reader(io.StringIO(proc.stdout))
    head = next(reader)
    if head[:9] != ["case", "delay.old_path", "delay.new_path", "delay.mux", "delay.tick",
                    "status", "checks", "failures", "signal"]:
        raise ValueError(f"bad sweep header {head}")
    counts = [[0, 0, 0] for _ in delays]
    grid = [[None for _ in clocks] for _ in delays]
    cases = 0
    for i, (a, b, f, t) in enumerate(product(old, new, delays, clocks)):
        cases += 1
        gap = b - a
        # Equality passes. At the exact low edge a rising DFF sees low,
        # and at the high edge it sees high.
        pulse = gap > 0 and gap >= f
        caught = pulse and 40+a+f <= t < 40+b+f
        for signal in ("mux", "sampled", "safe", "guarded"):
            row = next(reader)
            if signal == "mux" and pulse:
                low, last, rise, fall, shortest = gap, 1, 1, 1, str(gap)
            elif signal == "sampled" and caught:
                low, last, rise, fall, shortest = 71-t, 0, 0, 1, ""
            else:
                low, last, rise, fall, shortest = 0, 1, 0, 0, ""
            expected = [i, a, b, f, t, "pass", 2, 0, signal, 1, last, rise+fall, rise, fall,
                        0, low, 41-low, 0, shortest, "", 0]
            if row != list(map(str, expected)):
                raise ValueError(f"unexpected case {i}\nactual {row}\nexpected {expected}")
            was_low = int(row[15]) > 0
            if signal == "mux":
                counts[f][0] += was_low
            elif signal == "sampled":
                counts[f][1] += was_low
                if a == 2 and b == 9:
                    grid[f][t-40] = was_low
            elif signal == "guarded":
                counts[f][2] += was_low

    if next(reader, None) is not None or any(None in row for row in grid):
        raise ValueError("unexpected sweep length")
    print(f"Checked {cases:,} cases and {cases*4:,} signal rows. Sweep command took {elapsed:.3f} s.")
    return grid, counts


def data(counts, grid):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["output_delay_ns","all_cases","cases_with_pulse","cases_captured","cases_guarded_low",
                     *[f"fixed_capture_{tick}ns" for tick in range(40,65)]])
    for delay, row in enumerate(counts):
        writer.writerow([delay, 13*13*25, *row, *map(int, grid[delay])])
    return buf.getvalue().encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="regenerate the checked-in CSV and figure")
    mode.add_argument("--quick", action="store_true", help="run the 325-case heatmap slice only")
    args = parser.parse_args()
    grid, counts = evaluate(args.binary.resolve(strict=True), args.quick)
    if args.quick:
        if sum(map(sum, grid)) != 56:
            raise ValueError("unexpected number of captures for the fixed path delays")
        print("Checked the seven-nanosecond handoff at every output delay and sample time.")
        return
    totals = tuple(map(sum, zip(*counts)))
    if totals != (11050, 2730, 0):
        raise ValueError(f"unexpected totals {totals}")
    results = {"hazard-study.csv": data(counts, grid), "hazard-study.svg": chart(grid).encode("utf-8")}
    for name, content in results.items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(content)
        elif path.read_bytes() != content:
            raise ValueError(f"{name} is stale")
    print(f"Pulse in {totals[0]:,} cases. Captured in {totals[1]:,} cases. "
          f"Protected captures {totals[2]}.")


if __name__ == "__main__":
    main()
