#!/usr/bin/env python3
"""A four-probe comparison for flag, sticky alarm and decoded phase."""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import subprocess

from upset_study import encode, table

ROOT = Path(__file__).resolve().parents[1]
CIRCUIT = ROOT / "examples/guard8.ew"
BITS = [f"q[{i}]" for i in range(6, -1, -1)] + ["ext"]
PROBES = ["failed", "alarm", "phase", "syndrome"]
WORDS = [encode(i) for i in range(16)]
NEAREST = [min(range(16), key=lambda i: bin(n ^ WORDS[i]).count("1")) for n in range(128)]


def initial(phase, bad):
    code = WORDS[phase]
    clean = 2 * code + bin(code).count("1") % 2
    # The alarm is a separate, initially healthy ninth register.
    return format((clean ^ (1 << (7-bad))) << 1, "09b")


def model(word, flip=None, at=None):
    q, ext = int(word[:7], 2), int(word[7])
    alarm = failed = 0
    trace = {}
    for t in range(26):
        if t % 10 == 5:
            q = WORDS[(NEAREST[q]+1) % 16]
            ext = bin(q).count("1") % 2
            alarm |= failed
        if t == at:
            if flip == 7:
                ext ^= 1
            else:
                q ^= 1 << (6-flip)
        odd = (bin(q).count("1") + ext) % 2
        valid = q in WORDS
        failed = int(not valid and not odd)
        syndrome = (q ^ WORDS[q % 16]) >> 4
        trace[t] = dict(failed=failed, alarm=alarm, phase=NEAREST[q], syndrome=syndrome)
    return trace


def predict(clean, altered, target, t, label):
    diff = [u for u in range(t, 26) if clean[u][target] != altered[u][target]]
    first = diff[0] if diff else ""
    intervals = sum(u-1 not in diff for u in diff)
    return list(map(str, [t, label, first, first-t if diff else "", first,
                          intervals, len(diff), diff[-1] if diff else "", int(25 in diff), 0, 0, 0]))


def campaigns(exe):
    summary = Counter()
    for phase in range(16):
        for first in range(8):
            seed = initial(phase, first)
            clean = model(seed)
            remaining = [i for i in range(8) if i != first]
            sites = ",".join(BITS[i] for i in remaining)
            expected = {k: [] for k in PROBES}
            for t in range(10):
                for second in remaining:
                    actual = model(seed, second, t)
                    seen = []
                    for name in PROBES:
                        row = predict(clean, actual, name, t, BITS[second])
                        expected[name].append(row)
                        seen.append(int(row[2] != ""))
                    summary[t, first, second, "trials"] += 1
                    for label, event in zip(PROBES, seen):
                        summary[t, first, second, label] += event
                    if (seen[1] != (t < 5) or seen[2] != (t < 5 and 7 not in (first, second))
                            or seen[3] != (second != 7)):
                        raise ValueError("parity argument disagrees with the scalar model")

            for target in PROBES:
                p = subprocess.run([exe, "campaign", CIRCUIT, "--state", seed, "--times", "0:9",
                                    "--until", "25", "--bits", sites, "--signals", target],
                                   check=True, capture_output=True, text=True, timeout=30)
                observed = list(csv.reader(io.StringIO(p.stdout)))[1:]
                if observed != expected[target]:
                    raise ValueError(f"campaign mismatch at {phase}, {first}, {target}")

    rows = []
    for t in range(10):
        for first in range(8):
            for second in range(8):
                if first != second:
                    row = dict(offset_ns=t, initial_bit=BITS[first], second_bit=BITS[second])
                    for field in ["trials", *PROBES]:
                        row[field] = summary[t, first, second, field]
                    rows.append(row)
    return rows


def demo(exe, label, second, t):
    seed = initial(0, 2)  # Latent check bit q[4]
    levels = model(seed, second, t)
    probes = ("phase", "syndrome", "failed", "alarm")
    vectors = []
    for ns in sorted({0, t, 4, 5, 10, 15, 25}):
        row = {"time_ns": ns}
        for key, width in zip(probes, (4, 3, 1, 1)):
            row["expect."+key] = format(levels[ns][key], f"0{width}b")
        vectors.append(row)
    flags = ["--state", seed, "--flip", f"{t}:{BITS[second]}", "--until", "25"]
    p = subprocess.run([exe, "run", CIRCUIT, *flags], text=True, capture_output=True, check=True, timeout=30)
    trace = {}
    for line in list(csv.reader(io.StringIO(p.stdout)))[1:]:
        trace[int(line[0])] = {key: int(bits, 2) for key, bits in zip(probes, line[1:])}
    for now, expected in levels.items():
        if trace[max(t for t in trace if t <= now)] != expected:
            raise ValueError("observed event trace disagrees with reference")
    return f"examples/guard_{label}.csv", table(vectors), flags


def main():
    from guard_chart import chart
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve()
    results = campaigns(exe)
    cases = [demo(exe, "data", 1, 3), demo(exe, "parity", 7, 3), demo(exe, "split", 1, 5)]
    files = {"docs/guard-study.csv": table(results), "docs/guard-study.svg": chart(results, BITS)}
    for name, data, _ in cases:
        files[name] = data
    for name, data in files.items():
        path = ROOT / name
        if args.write:
            path.write_bytes(data.encode())
        elif path.read_bytes() != data.encode():
            raise ValueError(f"rebuild {name} with --write")
    for name, _, flags in cases:
        subprocess.run([exe, "run", CIRCUIT, *flags, "--vectors", ROOT / name, "--quiet"],
                       check=True, timeout=30)
    print("Guarded counter: 8,960 schedules checked at four probes, "
          "4,480 alarms, 3,360 wrong counts, three clocked traces.")


if __name__ == "__main__":
    main()
