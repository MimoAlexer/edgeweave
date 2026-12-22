#!/usr/bin/env python3
"""Minimum detection and identification schedules for six physical taps."""
import argparse
from collections import Counter
import csv
import io
from itertools import combinations
from pathlib import Path
import subprocess

from diagnosis_chart import chart
from serial_study import native, step, trace
from upset_study import table

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "examples/serial6.ew"
END = 40
GRID = tuple(range(0, 21, 4))
CASES = [(None, None)] + [(t, bit) for t in GRID for bit in range(5, -1, -1)]
TRACES = [trace(END, t, i) for t, i in CASES]
PAIRS = list(combinations(range(len(CASES)), 2))
PINS = (0, 2, 3)


def groups():
    groups = {k: 0 for k in ("detect", "all", "bit", "time", "known-bit", "known-time")}
    for i, (a, b) in enumerate(PAIRS):
        left_t, left_b = CASES[a]
        right_t, right_b = CASES[b]
        for name, keep in zip(groups, (False, True, left_b != right_b, left_t != right_t,
                                       left_b == right_b, left_t == right_t)):
            if a == 0 or keep:
                groups[name] |= 1 << i
    return groups


def columns(taps, end):
    mask = sum(1 << i for i in taps)
    return [sum(1 << j for j, (a, b) in enumerate(PAIRS) if (TRACES[a][t] ^ TRACES[b][t]) & mask)
            for t in range(0, end+1, 4)]


def all_subsets(cols):
    # All signals are constant within each 4 ns block, including the
    # injection blocks. Exhaust every subset of these at most 11 blocks.
    hits = [0]
    for col in cols:
        hits += [prev | col for prev in hits]
    return hits


def width(n):
    return bin(n).count("1")


def probes(taps):
    if taps == PINS:
        return ["serial", "q[3:2]"]
    return ["serial" if i == 0 else f"q[{i}]" for i in taps]


def values(word, taps):
    if taps == PINS:
        return [str(word & 1), format((word >> 2) & 3, "02b")]
    return [str((word >> i) & 1) for i in taps]


def schedule(exe, taps, end, scope, mask, subsets):
    target = subsets[-1] & mask
    minimum = min(width(k) for k, hits in enumerate(subsets) if hits & mask == target)
    flags = (["--minimum-samples"] if scope == "detect"
             else ["--distinguish", "--pair-scope", scope, "--require-unique"])
    p = subprocess.run([exe, "campaign", NET, "--times", "0:20:4", "--until", str(end),
                        "--signals", ",".join(probes(taps)), "--stats", *flags],
                       capture_output=True, text=True, timeout=20)
    if p.returncode != int(scope != "detect" and target != mask):
        raise ValueError(f"unexpected result for {taps} at {end} ns, {scope}: {p.stderr}")
    stats = dict(kv.split("=") for kv in p.stderr.splitlines()[0].split())
    reported = int(stats["scheduled_trials" if scope == "detect" else "separable_pairs"])
    possible = int(stats["trials" if scope == "detect" else "pairs"])
    if reported != width(target) or possible != width(mask) or int(stats["samples"]) != minimum:
        raise ValueError(f"pair coverage discrepancy for {taps} at {end} ns, {scope}")
    rows = csv.reader(io.StringIO(p.stdout))
    if next(rows) != ["time_ns", *("expect." + name for name in probes(taps))]:
        raise ValueError("wrong schedule columns")
    selected = []
    for t, *expected in rows:
        t = int(t)
        if not 0 <= t <= end or expected != values(TRACES[0][t], taps):
            raise ValueError("incorrect clean signature")
        selected.append(t)
    choices = sum(1 << j for j in {t//4 for t in selected})
    if (len(selected) != minimum or width(choices) != minimum or
            selected != sorted(selected) or subsets[choices] & mask != target):
        raise ValueError(f"schedule fails to preserve separations: {taps} at {end} ns, {scope}")
    return dict(pins=" ".join(map(str, taps)), horizon_ns=end, scope=scope,
                pairs=possible, separable=reported, unresolved=possible-reported,
                samples=minimum, times_ns=" ".join(map(str, selected))), p.stdout


def codes(chosen):
    result = []
    for (t, bit), row in zip(CASES, TRACES):
        data = dict(injection_ns="" if t is None else t, bit="clean" if bit is None else f"q[{bit}]")
        for ns in chosen:
            data[f"at_{ns}_ns"] = "".join(values(row[ns], PINS))
        data["at_40_ns"] = "".join(values(row[40], PINS))
        result.append(data)
    return result


def check(exe):
    for (t, i), ref in zip(CASES, TRACES):
        if ref != native(exe, END, t, i):
            raise ValueError(f"fixture mismatch at {t}, {i}")
    for i, j in [(0, 5), (2, 1), (3, 2)]:
        if step(1 << i) != 1 << j:
            raise ValueError("one-bit transfer changed")
        for t in GRID[:-1]:
            a, b = TRACES[CASES.index((t, i))], TRACES[CASES.index((t+4, j))]
            if any(x ^ y != (1 << i if t <= ns < t+4 else 0)
                   for ns, (x, y) in enumerate(zip(a, b))):
                raise ValueError("expected merge did not occur")
    before = [tuple(row[t] & 13 for t in GRID[:-1]) for row in TRACES]
    if before.count(before[0]) != 11:
        raise ValueError("early group changed")
    scopes = groups()
    results = []
    files = {}
    layouts = [(pins, END) for n in range(1, 7) for pins in combinations(range(6), n)]
    layouts += [(PINS, end) for end in range(20, END, 4)]
    for taps, end in layouts:
        subsets = all_subsets(columns(taps, end))
        for scope, mask in scopes.items():
            info, text = schedule(exe, taps, end, scope, mask, subsets)
            results.append(info)
            if taps == PINS and end == END and scope in ("detect", "all"):
                files[f"examples/diagnosis_{scope}.csv"] = text
                if scope == "all":
                    chosen = list(map(int, info["times_ns"].split()))
                    if len(chosen) != 7 or 40 in chosen:
                        raise ValueError("update signature table for this optimum")
                    signature_rows = codes(chosen)
    at_40 = Counter(r["at_40_ns"] for r in signature_rows)
    if sorted(at_40.values()) != [1, 2, 3, 5, 5, 6, 6, 9]:
        raise ValueError("unexpected final reading distribution")
    if len({tuple(row[f"at_{t}_ns"] for t in chosen) for row in signature_rows}) != len(CASES):
        raise ValueError("case signatures overlap")
    files.update({"docs/diagnosis-study.csv": table(results), "docs/diagnosis-codes.csv": table(signature_rows),
                  "docs/diagnosis-study.svg": chart(results, at_40)})
    return files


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
    for scope in ("all", "detect"):
        subprocess.run([exe, "run", NET, "--until", "40", "--observe",
                        ROOT / f"examples/diagnosis_{scope}.csv", "--quiet"], check=True, timeout=30)
    print("Diagnosis: 37 cases, 666 pairs, 63 pin sets, 408 native optima. "
          "One observation detects every fault and seven distinguish every pair.")


if __name__ == "__main__":
    main()
