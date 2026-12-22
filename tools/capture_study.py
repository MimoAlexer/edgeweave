#!/usr/bin/env python3
"""Enumerate every binary input history with two updates per rising edge."""
import argparse
import csv
import io
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def xor(a, b):
    return "".join("1" if x != y else "0" for x, y in zip(a, b))


def patterns(first, width, cycles):
    # Each bit lane models one independent history. The most significant
    # lane is the first index in the batch and the last input bit varies fastest.
    for shift in reversed(range(2*cycles)):
        yield "".join(str((i >> shift) & 1) for i in range(first, first + width))


def model(first, width, cycles):
    data = iter(patterns(first, width, cycles))
    zero = "0" * width
    prev, previous_flag = zero, zero
    text = ["clock tick 2", "input d " + zero, "dff launch d tick init " + zero,
            "gate skew XOR d launch", "dff seen skew tick init " + zero,
            "probe d launch skew seen"]
    expected = []
    counts = [[0]*4 for _ in range(cycles)]
    for j in range(cycles):
        early, edge = next(data), next(data)
        t = 4*j + 2
        text.extend([f"at {t-1} d {early}", f"at {t} d {edge}"])
        before, value = xor(early, prev), xor(edge, prev)
        expected.extend([[str(t), "prior", early, prev, before, previous_flag],
                         [str(t), "sample", edge, prev, value, previous_flag],
                         [str(t), "settled", edge, edge, zero, value]])
        for a, b in zip(before, value):
            counts[j][int(a)*2 + int(b)] += 1
        prev, previous_flag = edge, value
    text.append(f"until {4*cycles}")
    return "\n".join(text) + "\n", expected, counts


def audit(exe, cycles):
    total = 4**cycles
    width = min(total, 4096)
    aggregate = [[0]*4 for _ in range(cycles)]
    for first in range(0, total, width):
        netlist, expected, counts = model(first, width, cycles)
        p = subprocess.run([exe, "capture", "-", "--register", "seen", "--stats"],
                           input=netlist, text=True, capture_output=True, check=True, timeout=40)
        actual = list(csv.reader(io.StringIO(p.stdout)))
        header = ["time_ns", "@phase"] + [f"{s}[{width-1}:0]" for s in ("d", "launch", "skew", "seen")]
        if not actual or actual[0] != header or actual[1:] != expected:
            raise ValueError(f"unexpected capture data in histories {first}..{first+width-1}")
        reported = dict(re.findall(r"\b([a-z_]+)=(\d+)\b", p.stderr))
        if int(reported["hidden_bits"]) != sum(row[1] for row in counts):
            raise ValueError(f"hidden bit count mismatch at batch {first}")
        for result, row in zip(aggregate, counts):
            for i, count in enumerate(row):
                result[i] += count

    if any(count != total//4 for row in aggregate for count in row):
        raise ValueError("expected equal frequencies in every clock cycle")
    high = sum(row[1]+row[3] for row in aggregate)
    hidden = sum(row[1] for row in aggregate)
    print(f"Checked {total:,} binary input histories across {total*cycles:,} register samples.")
    print(f"The XOR was high at {high:,} samples. At {hidden:,} of those, it was low "
          "both immediately before the slot and after register updates.")
    return aggregate


def artifacts(exe, counts):
    from capture_chart import chart
    buffer = io.StringIO()
    out = csv.writer(buffer, lineterminator="\n")
    out.writerow(["cycle", "time_ns", "low_low", "low_high", "high_low", "high_high"])
    for j, row in enumerate(counts):
        out.writerow([j+1, 4*j+2, *row])

    measured = subprocess.run([exe, "capture", ROOT / "examples/hidden.ew", "--register", "seen",
                               "--from", "2", "--until", "16"], text=True,
                              capture_output=True, check=True, timeout=10)
    table = list(csv.DictReader(io.StringIO(measured.stdout)))
    first = [row for row in table if row["time_ns"] == "2"]
    if [row["@phase"] for row in first] != ["prior", "sample", "settled"]:
        raise ValueError("missing initial capture")
    return {"capture-study.csv": buffer.getvalue().encode("ascii"),
            "capture-study.svg": chart(first, counts).encode("utf-8")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--cycles", type=int, choices=range(1, 9), default=8)
    parser.add_argument("--history", type=int, help="emit a single numbered netlist for replay")
    parser.add_argument("--write", action="store_true", help="regenerate the full study CSV and chart")
    args = parser.parse_args()
    if args.write and (args.history is not None or args.cycles != 8):
        parser.error("--write requires the full eight-cycle study")
    if args.history is not None:
        if not 0 <= args.history < 4**args.cycles:
            parser.error("history must be in 0..4^cycles-1")
        print(model(args.history, 1, args.cycles)[0], end="")
        return
    exe = args.binary.resolve(strict=True)
    counts = audit(exe, args.cycles)
    if args.cycles == 8:
        for name, content in artifacts(exe, counts).items():
            path = ROOT / "docs" / name
            if args.write:
                path.write_bytes(content)
            elif path.read_bytes() != content:
                raise ValueError(f"{name} is stale")


if __name__ == "__main__":
    main()
