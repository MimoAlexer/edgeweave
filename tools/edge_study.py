#!/usr/bin/env python3
"""Measure both edges on every length-eight sequence of BUF and NOT gates."""
import argparse
from collections import Counter
import csv
import io
from itertools import product
from math import comb
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEPTH = 8


def make_network():
    # A full binary tree shares every prefix. Letter b means buffer and
    # letter i means inverter. Each terminal therefore names its path.
    frontier = ["source"]
    net = ["input source 0"]
    for _ in range(DEPTH):
        prev, frontier = frontier, []
        for pin, gate in product(prev, ("BUF", "NOT")):
            name = (pin if pin != "source" else "p") + ("b" if gate == "BUF" else "i")
            net.append(f"gate {name} {gate} {pin} after 1/9")
            frontier.append(name)
    net.extend(["at 100 source 1", "at 200 source 0", "probe " + " ".join(frontier), "until 300"])
    return "\n".join(net) + "\n", frontier


def read(exe, command, *opts, design):
    result = subprocess.run([exe, command, "-", *opts], input=design, capture_output=True,
                            text=True, check=True, timeout=30)
    return list(csv.DictReader(io.StringIO(result.stdout)))


def measure(exe):
    design, names = make_network()
    simple = read(exe, "timing", "--top", "256", design=design)
    edges = read(exe, "timing", "--edges", "--top", "512", design=design)
    reported = {(row["endpoint"], row["edge"]): (row["source_edge"], int(row["delay_ns"])) for row in edges}
    if (len(simple) != len(names) or len(edges) != 2*len(names)
            or {r["endpoint"]:int(r["delay_ns"]) for r in simple} != dict.fromkeys(names, 9*DEPTH)):
        raise ValueError("unexpected timing endpoints or default bounds")

    rows = read(exe, "run", design=design)
    observed = {}
    for before, after in zip(rows, rows[1:]):
        time = int(after["time_ns"])
        if time < 100:
            continue
        start, source = (100, "rise") if time < 200 else (200, "fall")
        for name in names:
            if before[name] == after[name]:
                continue
            if "x" in (before[name], after[name]):
                raise ValueError("unsettled path")
            key = (name, "rise" if after[name] == "1" else "fall")
            if key in observed:
                raise ValueError(f"unexpected extra edge at {name}")
            observed[key] = source, time-start
    if observed != reported or len(observed) != 2*len(names):
        raise ValueError("predicted delays differ from observed transitions")

    distribution = Counter(max(observed[name, e][1] for e in ("rise", "fall")) for name in names)
    expected = Counter()
    for k in range(DEPTH+1):
        # The path's cumulative inversion parity uniquely specifies the
        # sequence of rise/fall directions taken by an isolated input rise.
        expected[DEPTH+8*max(k, DEPTH-k)] += comb(DEPTH, k)
    if distribution != expected:
        raise ValueError("edge distribution differs from binomial counts")
    return distribution


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--netlist", action="store_true", help="emit the complete test circuit instead")
    args = parser.parse_args()
    if args.netlist:
        print(make_network()[0], end="")
        return
    results = measure(args.binary.resolve(strict=True))
    print("Both edges matched on all 256 paths. The default bound is 72 ns for every path.")
    print("slower_edge_ns,paths")
    for delay, count in sorted(results.items()):
        print(f"{delay},{count}")


if __name__ == "__main__":
    main()
