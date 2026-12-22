#!/usr/bin/env python3
"""Six modulo-16 counters subjected to every one- and two-bit storage error."""

import argparse
from collections import Counter
import csv
from itertools import combinations
import io
import math
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DESIGNS = {
    "binary": ("phase4", 4),
    "ring": ("ring", 16),
    "restart": ("ring_reset", 16),
    "priority": ("ring_priority", 16),
    "parity": ("phase7", 7),
    "correct": ("phase7", 7),
}


def encode(phase):
    check = 0
    for bit, column in enumerate((3, 5, 6, 7)):
        if phase & (1 << bit):
            check ^= column
    return (check << 4) | phase


def model(name, width):
    if width == 7:
        cycle = list(map(encode, range(16)))
        # Independent nearest-word decoder, with a distinct nearest
        # codeword at distance at most 1 for all 128 inputs.
        phase = {}
        for word in range(128):
            near = [i for i, code in enumerate(cycle) if bin(code ^ word).count("1") <= 1]
            if len(near) != 1:
                raise ValueError("not a perfect packing")
            phase[word] = word % 16 if name == "parity" else near[0]
        return cycle, lambda word: cycle[(phase[word] + 1) % 16]

    if name == "binary":
        return list(range(16)), lambda word: (word+1) % 16

    def next_ring(word):
        ones = [i for i in range(width) if word & 1 << i]
        if name == "priority":
            return 1 << (((ones or [0])[0] + 1) % width)
        if name == "restart" and len(ones) != 1:
            return 1
        return sum(1 << ((bit + 1) % width) for bit in ones)

    return [1 << n for n in range(16)], next_ring


def reference(cycle, advance, width, weight):
    def word(v):
        return format(v, f"0{width}b")

    for i, source in enumerate(cycle):
        for bits in combinations(range(width-1, -1, -1), weight):
            flipped = source ^ sum(1 << bit for bit in bits)
            label = "+".join(f"q[{bit}]" for bit in bits)
            # Walk the damaged trajectory directly to its first repeat.
            path, v = [], flipped
            while v not in path:
                path.append(v)
                v = advance(v)
            distance = path.index(v)
            orbit = path[distance:]
            shift, result = "", "different"
            if v in cycle:
                shift = (cycle.index(v) - (i + distance)) % 16
                result = "shifted" if shift else "exact"
            yield [word(source), str(i), label, word(flipped), word(min(orbit)),
                   word(v), str(distance), str(shift), result]


def run(exe, name, *args):
    file, _ = DESIGNS[name]
    image = ["--image", "mask=" + str(ROOT / "examples/trust.hex")] if name == "parity" else []
    p = subprocess.run([exe, "basins", ROOT / f"examples/{file}.ew", *args, *image],
                       text=True, capture_output=True, check=True, timeout=30)
    return list(csv.reader(io.StringIO(p.stdout)))


def summarize(exe):
    rows = []
    for name, (_, width) in DESIGNS.items():
        cycle, advance = model(name, width)
        for weight in range(1, 1+(7 if width == 7 else 2)):
            actual = run(exe, name, "--upsets", "initial", "--weight", str(weight), "--details")
            if actual[1:] != list(reference(cycle, advance, width, weight)):
                raise ValueError(f"trial mismatch for {name}, {weight} bits")
            counts = Counter(row[-1] for row in actual[1:])
            trials = 16*math.comb(width, weight)
            if sum(counts.values()) != trials:
                raise ValueError("missing trials")
            if name == "parity" and counts["exact"] != 16*math.comb(3, weight):
                raise ValueError("wrong check-bit count")
            if name == "correct" and counts["exact"] != (112 if weight == 1 else 0):
                raise ValueError("wrong Hamming correction count")
            durations = Counter(int(row[6]) for row in actual[1:])
            rows.append(dict(design=name, width=width, weight=weight, trials=trials,
                             exact=counts["exact"], shifted=counts["shifted"],
                             different=counts["different"], longest_entry=max(durations)))
    for a, b in (("parity", "correct"), ("restart", "priority")):
        for args in ((), ("--cycles",)):
            if run(exe, a, *args) != run(exe, b, *args):
                raise ValueError(f"{a} and {b} must have identical summary and cycle tables")
    return rows


def vectors():
    rows = []
    for i in range(18):
        phase = i % 16
        rows.append(dict(time_ns=max(0, 10*i-5),
                         **{"expect.q": format(encode(phase), "07b"),
                            "expect.phase": format(phase, "04b"), "expect.syndrome": "000"}))
    return rows


def table(rows):
    dest = io.StringIO()
    writer = csv.DictWriter(dest, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return dest.getvalue()


def main():
    from upset_chart import chart
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve()
    results = summarize(exe)
    files = {"examples/phase7.csv": table(vectors()), "docs/upset-study.csv": table(results),
             "docs/upset-study.svg": chart(results)}
    for name, data in files.items():
        path = ROOT / name
        if args.write:
            path.write_bytes(data.encode())
        elif path.read_bytes() != data.encode():
            raise ValueError(f"rebuild {name} with --write")
    waves = []
    for setting in ([], ["--image", "mask=" + str(ROOT / "examples/trust.hex")]):
        p = subprocess.run([exe, "run", ROOT / "examples/phase7.ew", *setting, "--vectors",
                            ROOT / "examples/phase7.csv", "--until", "165"],
                           text=True, capture_output=True, timeout=30, check=True)
        waves.append(p.stdout)
    if waves[0] != waves[1]:
        raise ValueError("unexpected differences in fault-free behavior")
    print(f"Storage upsets: six counters, {sum(r['trials'] for r in results):,} trials, "
          "two matching fault-free traces.")


if __name__ == "__main__":
    main()
