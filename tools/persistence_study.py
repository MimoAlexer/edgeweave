#!/usr/bin/env python3
"""Exact failure counts for uniformly sampled symbols with correlated button levels."""
import argparse
import csv
from fractions import Fraction
import io
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/button_memory.ew"
PATCH = ROOT / "examples/wrap.hex"
FAIR = ROOT / "examples/fair.hex"
RADIX = 16
DEPTH = 64


def source_at(depth):
    # Test just this sampled level on every input prefix. The age check
    # prevents an earlier high from removing a history before this edge.
    text = DESIGN.read_text()
    source = text[:text.index("const one 00001")]
    return source + f"""const step 0000001
const when_to_test {depth-1:07b}
gate older ADD age step
dff age older tick init 0000000
gate inspect EQ age when_to_test
sampled last button 0 when inspect
"""


def simulate(exe, path, args, depth, text=None):
    p = subprocess.run([exe, "histories", path, "--depth", str(depth), *args], input=text,
                       text=True, capture_output=True, timeout=15)
    if p.returncode:
        raise RuntimeError(p.stderr)
    rows = list(csv.DictReader(io.StringIO(p.stdout)))
    if len(rows) != depth+1:
        raise RuntimeError("incomplete histories table")
    return [{name: int(value) for name, value in row.items()} for row in rows]


def expected(stay):
    # A safe history has 0..31 high samples at its end. After the first
    # fair choice, stay symbols repeat the last level. The rest invert it.
    switch = RADIX - stay
    counts = [8, 8] + [0]*30
    yield 1, 0, 0
    yield RADIX, 0, 0
    for depth in range(2, DEPTH+1):
        new = counts[-1]*stay
        counts = [counts[0]*stay + sum(counts[1:])*switch, counts[0]*switch,
                  *(n*stay for n in counts[1:-1])]
        total = RADIX**depth
        yield total, total-sum(counts), new


def audit(exe, folder):
    results = []
    for stay in range(RADIX+1):
        patch = folder / f"stay-{stay}.hex"
        patch.write_text("@0 " + " ".join(["1"]*(RADIX-stay) + ["0"]*stay) + "\n", encoding="ascii")
        extra = ["--image", f"flip={patch}"]
        if stay == 15:
            extra = []
        if stay == 8:
            extra = ["--image", f"flip={FAIR}"]
        good = simulate(exe, DESIGN, extra, DEPTH)
        faulty = simulate(exe, DESIGN, ["--image", f"freeze={PATCH}", *extra], DEPTH)
        for n, (total, failed, new) in enumerate(expected(stay)):
            if n and (good[n]["passing"] != total or good[n]["failed"]):
                raise RuntimeError(f"nominal circuit failed at {stay}, {n}")
            item = faulty[n]
            if (item["total"], item["failed"], item["new_failures"]) != (total, failed, new):
                raise RuntimeError(f"suffix counts disagree at {stay}, {n}")
            if n and item["passing"] != total - failed:
                raise RuntimeError("unexpected uncovered history")
        # Measure the level distribution independently at selected edges.
        # The two featured sources are checked at every edge.
        probes = range(1, DEPTH+1) if stay in (8, 15) else (1, 2, 32, 64)
        for depth in probes:
            observed = simulate(exe, "-", extra, depth, source_at(depth))[-1]
            half = RADIX**depth // 2
            if (observed["passing"], observed["failed"], observed["uncovered"]) != (half, half, 0):
                raise RuntimeError(f"level distribution changed at {stay}, {depth}")
        row = faulty[32]
        if row["failed"] != 8*stay**31:
            raise RuntimeError("32-sample closed form disagrees")
        results.append(dict(repeat_symbols=stay, flip_symbols=RADIX-stay, high_at_32=row["total"]//2,
                            total_32=row["total"], failed_32=row["failed"], total_64=faulty[64]["total"],
                            failed_64=faulty[64]["failed"], first_failure_at_64=faulty[64]["new_failures"]))
    return results


def artifacts(rows):
    from persistence_chart import chart
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return {"persistence-study.csv": buf.getvalue(), "persistence-study.svg": chart(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--level", type=int, choices=range(1, DEPTH+1), help="emit a one-edge level probe")
    args = parser.parse_args()
    if args.level:
        print(source_at(args.level), end="")
        return
    with tempfile.TemporaryDirectory(prefix="button sources ") as folder:
        rows = audit(args.binary.resolve(strict=True), Path(folder))
    for index in (8, 15):
        row = rows[index]
        print(f"{index}/16 repeat: {float(Fraction(row['failed_32'], row['total_32'])):.12%} "
              f"failed by sample 32, {float(Fraction(row['failed_64'], row['total_64'])):.12%} by 64.")
    ratio = Fraction(rows[15]["failed_32"], rows[8]["failed_32"])
    print(f"Failure ratio at depth 32 = {float(ratio):,.2f}. Checked {len(rows)} sources.")
    for name, content in artifacts(rows).items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(content.encode("utf-8"))
        elif path.read_bytes() != content.encode("utf-8"):
            raise RuntimeError(f"{name} is stale")


if __name__ == "__main__":
    main()
