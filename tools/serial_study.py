#!/usr/bin/env python3
"""Verify minimum sample counts against a scalar six-stage shift register."""
import argparse
import csv
import io
from itertools import combinations
from pathlib import Path
import subprocess

from serial_chart import chart
from upset_study import table

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "examples/serial6.ew"
SITES = range(5, -1, -1)


def step(word):
    feedback = (word ^ (word >> 1) ^ (word >> 4) ^ (word >> 5)) & 1
    return (word >> 1) | (feedback << 5)


def trace(end, injection=None, bit=None):
    word = 1
    values = []
    for t in range(end + 1):
        if t and t % 4 == 0:
            word = step(word)
        if t == injection:
            word ^= 1 << bit
        values.append(word)
    return values


def native(exe, end, injection=None, bit=None):
    args = [exe, "run", NET, "--signals", "q,serial", "--until", str(end)]
    if injection is not None:
        args += ["--flip", f"{injection}:q[{bit}]"]
    run = subprocess.run(args, check=True, text=True, capture_output=True, timeout=10)
    rows = csv.reader(io.StringIO(run.stdout))
    if next(rows) != ["time_ns", "q[5:0]", "serial"]:
        raise ValueError("unexpected serial trace header")
    sparse = {}
    for t, q, out in rows:
        if q[-1] != out or "x" in q or int(t) in sparse:
            raise ValueError("bad serial sample")
        sparse[int(t)] = int(q, 2)
    result = []
    for t in range(end + 1):
        result.append(sparse[t] if t in sparse else result[-1])
    return result


def trials(times, end, exe):
    good = trace(end)
    if good != native(exe, end):
        raise ValueError('serial baseline changed')
    for t in times:
        for bit in SITES:
            upset = trace(end, t, bit)
            if upset != native(exe, end, t, bit):
                raise ValueError(f'serial trial changed at {t}, bit {bit}')
            yield tuple(a ^ b for a, b in zip(good, upset))


def matrix(errors, pins=1):
    """An integer bitmap of the detected trials at each sample time."""
    observed = (1 << pins) - 1
    return [sum(1 << i for i, d in enumerate(column) if d & observed)
            for column in zip(*errors)]


def union(rows, times):
    hits = 0
    for t in times:
        hits |= rows[t]
    return hits


def greedy(rows):
    """Maximum new hits, earliest tie break, then reverse deletion."""
    target = union(rows, range(len(rows)))
    remaining = target
    order = []
    while remaining:
        t = max(range(len(rows)), key=lambda i: bin(rows[i] & remaining).count("1"))
        remaining &= ~rows[t]
        order.append(t)
    picks = order.copy()
    for t in reversed(order):
        if union(rows, (s for s in picks if s != t)) == target:
            picks.remove(t)
    return picks


def optimum(rows):
    """Try combinations directly after retaining the first of equal rows."""
    unique = {}
    for t, hits in enumerate(rows):
        if hits:
            unique.setdefault(hits, t)
    target = union(rows, unique.values())
    for size in range(len(unique) + 1):
        for picks in combinations(unique.values(), size):
            if union(rows, picks) == target:
                return picks
    raise AssertionError("inconsistent union")


def solve(exe, grid, end, pins, rows, optimum_size):
    name = "serial" if pins == 1 else f"q[{pins-1}:0]"
    p = subprocess.run([exe, "campaign", NET, "--times", grid, "--signals", name,
                        "--until", str(end), "--minimum-samples", "--stats"],
                       check=True, text=True, capture_output=True, timeout=20)
    lines = csv.reader(io.StringIO(p.stdout), strict=True)
    if next(lines) != ["time_ns", f"expect.{name}"]:
        raise ValueError("unexpected schedule header")
    good = trace(end)
    picks = []
    for t, level in lines:
        t = int(t)
        if not 0 <= t <= end or format(good[t] & ((1 << pins)-1), f"0{pins}b") != level:
            raise ValueError(f"wrong reference observation at {t} ns")
        picks.append(t)
    target = union(rows, range(len(rows)))
    if (picks != sorted(set(picks)) or len(picks) != optimum_size or union(rows, picks) != target):
        raise ValueError(f"invalid schedule {picks} for grid {grid}, end {end}, pins {pins}")
    notes = dict(field.split("=") for field in p.stderr.split())
    if int(notes["scheduled_trials"]) != bin(target).count("1"):
        raise ValueError("coverage summary changed")
    return dict(injection_grid=grid, horizon_ns=end, pins=pins, trials=int(notes["trials"]),
                caught=int(notes["scheduled_trials"]), intervals=int(notes["intervals"]),
                greedy_count=len(greedy(rows)), minimum=len(picks),
                samples_ns=" ".join(map(str, picks))), p.stdout


def check(exe):
    cycle = trace(252)[::4]
    if set(cycle[:-1]) != set(range(1, 64)) or cycle[0] != cycle[-1]:
        raise ValueError("nonzero period changed")
    experiments = []
    short = list(trials(range(4), 184, exe))
    observed = matrix(short)
    for end in range(20, 185):
        rows = observed[:end+1]
        best = optimum(rows)
        if len(best) != (6 if end < 24 else 3 if end < 32 else 2 if end < 184 else 1):
            raise ValueError(f"unexpected minimum at horizon {end}")
        info, data = solve(exe, "0:3", end, 1, rows, len(best))
        experiments.append(info)
        if end == 35:
            if (info["samples_ns"] != "31 35" or info["intervals"] != 52 or
                    greedy(rows) != [24, 8, 12] or best != (28, 32)):
                raise ValueError("serial counterexample changed")
            serial = data
    varied = matrix(list(trials(range(0, 21, 4), 55, exe)))
    info, _ = solve(exe, "0:20:4", 55, 1, varied, len(optimum(varied)))
    if (info["greedy_count"], info["minimum"], info["caught"]) != (4, 3, 36):
        raise ValueError("staggered injection result changed")
    experiments.append(info)

    complete = list(trials(range(0, 249, 4), 271, exe))
    for pins in (1, 2, 3, 6):
        rows = matrix(complete, pins)
        # The final six flips give disjoint serial detection windows.
        # For wider probes feedback can reach a second tap. Exhaustively
        # try combinations of distinct columns for these smaller optima.
        if pins == 1:
            final = 63 << (len(complete)-6)
            if max(bin(column & final).count("1") for column in rows) != 1:
                raise ValueError("disjoint final windows changed")
            bound = 6
        else:
            bound = len(optimum(rows))
        if bound != 6 // pins:
            raise ValueError("unexpected minimum across all phases")
        info, data = solve(exe, "0:248:4", 271, pins, rows, bound)
        if info["caught"] != 378:
            raise ValueError("expected all phases to be detectable")
        experiments.append(info)
        if pins == 2:
            pair = data
    cells = []
    for t in range(3, 36, 4):
        for lane, bit in enumerate(SITES):
            count = sum((observed[t] >> (lane + 6*i)) & 1 for i in range(4))
            if count not in (0, 4):
                raise ValueError("injection offsets have different visibility")
            cells.append(dict(sample_ns=t, bit=f"q[{bit}]", detections=count))
    return {"examples/serial6_plan.csv": serial, "examples/serial6_pair.csv": pair,
            "docs/serial-study.csv": table(experiments), "docs/serial-grid.csv": table(cells),
            "docs/serial-study.svg": chart(cells, experiments)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve(strict=True)
    for name, data in check(exe).items():
        path = ROOT / name
        if args.write:
            path.write_bytes(data.encode())
        elif path.read_bytes() != data.encode():
            raise ValueError(f"rebuild {name} with --write")
    for name, end in (("plan", 35), ("pair", 271)):
        subprocess.run([exe, "run", NET, "--until", str(end), "--observe",
                        ROOT / f"examples/serial6_{name}.csv", "--quiet"], check=True, timeout=30)
    print("Serial sampling: 438 disturbed traces, 165 horizons, 170 optimum schedules. "
          "The three-sample greedy choice loses to two observations at 31 and 35 ns.")


if __name__ == "__main__":
    main()
