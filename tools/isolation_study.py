#!/usr/bin/env python3
"""Compare output masking and operand isolation with the same binary function."""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import subprocess

from isolation_chart import chart
from isolation_oracle import LENGTHS, rows

ROOT = Path(__file__).resolve().parents[1]
PLAIN = ROOT / "examples/mask_output.ew"
ISOLATED = ROOT / "examples/mask_inputs.ew"


def vectors(gain, length, phase):
    """Walk one period, including the closing transition from 255 to 0."""
    data = ["time_ns,a,b,enable,expect.y"]
    for t in range(257):
        a = t % 256
        on = int((t - phase) % (2 * length) < length)
        data.append(f"{t},{a:08b},{gain:08b},{on},{on*a*gain:016b}")
    return "\n".join(data) + "\n"


def native(exe, design, stimulus):
    response = subprocess.run([exe, "switching", design, "--gates", "--vectors", "-", "--reject-x"],
                              input=stimulus, capture_output=True, text=True, timeout=20, check=True)
    report = {r["group"]: r for r in csv.DictReader(io.StringIO(response.stdout))}
    sizes = {k: int(r["bits"]) for k, r in report.items()}
    if sizes != {"AND": 168, "OR": 96, "XOR": 104, "BUF": 1, "MUX": 16}:
        raise ValueError("unrecognized gate breakdown")
    for r in report.values():
        if r["rises"] != r["falls"] or int(r["toggles"]) != 2 * int(r["rises"]):
            raise ArithmeticError("a node's closed walk must balance its edges")
    mux = int(report["MUX"]["toggles"])
    return sum(int(r["toggles"]) for r in report.values()) - mux, mux


def replay(exe, r):
    stimulus = vectors(r["gain"], r["length"], r["phase"])
    for design, prefix in ((PLAIN, "plain"), (ISOLATED, "isolated")):
        actual = native(exe, design, stimulus)
        if actual != (r[prefix+"_mul"], r[prefix+"_mux"]):
            raise ValueError(f"{design.name} returned {actual} for {r}")


def summary(data):
    result = []
    for length in LENGTHS:
        group = [r for r in data if r["length"] == length]
        if sorted(r["phase"] for r in group) != list(range(2*length)):
            raise ValueError("incomplete set of phases")
        plain = sum(r["plain"] for r in group)
        isolated = sum(r["isolated"] for r in group)
        saving = [r["plain"] - r["isolated"] for r in group]
        if sum(saving) != 2*(8924*length - 17823):
            raise ArithmeticError("phase average differs from the block-boundary identity")
        result.append(dict(length=length, phases=len(group), fewer=sum(s > 0 for s in saving),
                           plain_total=plain, isolated_total=isolated, minimum_saved=min(saving),
                           maximum_saved=max(saving)))
    return result


def all_gains():
    # Extend the independent model to every fixed byte. Count by burst
    # length so the many phases of longer blocks do not dominate the results.
    totals = {length: Counter() for length in LENGTHS}
    for gain in range(256):
        for r in rows(gain):
            count = totals[r["length"]]
            diff = r["plain"] - r["isolated"]
            count["fewer" if diff > 0 else "more" if diff < 0 else "same"] += 1
    return [dict(length=k, schedules=512*k, fewer=t["fewer"], same=t["same"], more=t["more"])
            for k, t in totals.items()]


def table(records):
    buf = io.StringIO()
    out = csv.DictWriter(buf, list(records[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(records)
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve(strict=True)
    subprocess.run([exe, "equiv", PLAIN, ISOLATED, "--max-cases", "131072", "--quiet", "--stats"],
                   timeout=30, check=True)
    data = list(rows(85))
    for r in data:
        replay(exe, r)
    # Check the unique tie in the broader model against both real designs.
    tie = next(r for r in rows(2) if r["length"] == 8 and r["phase"] == 11)
    if (tie["plain"], tie["isolated"]) != (1834, 1834):
        raise ValueError("unexpected tie")
    replay(exe, tie)
    stats = summary(data)
    for r in stats:
        saving = (r["plain_total"] - r["isolated_total"]) / r["plain_total"]
        print(f"{r['length']:3} on, {r['length']:3} off: {r['fewer']}/{r['phases']} "
              f"phases favor input masking, {saving:+.3%} aggregate saving.", flush=True)
    gains = all_gains()
    if sum(r["same"] for r in gains) != 1:
        raise ValueError("the phase sweep should have one tie")
    files = {"docs/isolation-study.svg": chart(stats),
             "docs/isolation-study.csv": table(stats), "docs/isolation-phases.csv": table(data),
             "docs/isolation-gains.csv": table(gains),
             "examples/mask_bursts.csv": vectors(85, 2, 0),
             "examples/mask_shifted.csv": vectors(85, 2, 3)}
    for name, content in files.items():
        if args.write:
            (ROOT / name).write_bytes(content.encode("utf-8"))
        elif (ROOT / name).read_bytes() != content.encode("utf-8"):
            raise RuntimeError(f"{name} is stale")


if __name__ == "__main__":
    main()
