#!/usr/bin/env python3
"""Find and replay shortest streams covering all overlapping input windows."""
import argparse
import csv
import io
from itertools import combinations
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WIDTHS = (2, 3, 4)


def circuit(width):
    if width == 3:
        return (ROOT / "examples/serial_majority.ew").read_text()
    lines = ["clock tick 5", "input serial 0", "const one 1"]
    previous = "one"
    for n in range(1, width):
        current = "primed" if n == width-1 else f"warm{n}"
        lines.append(f"dff {current} {previous} tick init 0")
        previous = current
    suffix = "window[0]" if width == 2 else f"window[{width-2}:0]"
    lines += ["gate window CAT history serial", f"dff history {suffix} tick init {'0'*(width-1)}"]
    inputs = [f"window[{n}]" for n in range(width)]
    terms = []
    for i, pins in enumerate(combinations(inputs, width // 2 + 1)):
        term = pins[0]
        for j, pin in enumerate(pins[1:]):
            name = f"product{i}_{j}"
            lines.append(f"gate {name} AND {term} {pin}")
            term = name
        terms.append(term)
    result = terms[0]
    for i, term in enumerate(terms[1:]):
        lines.append(f"gate sum{i} OR {result} {term}")
        result = f"sum{i}"
    lines += [f"gate majority BUF {result}", "dff filtered majority tick init 0 enable primed"]
    for i in range(2**width):
        bits = format(i, f"0{width}b")
        vote = int(bits.count("1") > width // 2)
        lines.extend([f"const row{i} {bits}", f"gate hit{i} EQ window row{i}",
                      f"gate enable{i} AND primed hit{i}", f"sampled filtered majority {vote} when enable{i}"])
    return "\n".join(lines + ["probe tick serial primed window majority filtered", ""])


def exhaustive(width):
    # A stream of this length has exactly as many full windows as
    # there are binary words. A repeated window rules it out at once.
    count = 2**width
    length = count + width - 1
    first, total = None, 0
    for stream in range(2**length):
        seen = 0
        for j in range(count):
            word = (stream >> j) & (count - 1)
            if seen & (1 << word):
                break
            seen |= 1 << word
        else:
            if first is None:
                first = format(stream, f"0{length}b")
            total += 1
    return first, total


def call(exe, data, *args, status=0):
    p = subprocess.run([exe, *args], input=data, text=True, capture_output=True, timeout=90)
    if p.returncode != status:
        raise RuntimeError(f"{args} returned {p.returncode}: {p.stderr}")
    return p


def stats(run):
    return dict(re.findall(r"\b(\w+)=([a-z0-9]+)\b", run.stderr))


def audit(exe, folder):
    results = []
    for width in WIDTHS:
        design = circuit(width)
        depth = 2**width + width - 1
        words = 2**width
        args = ["verify", "-", "--cover", "--stats", "--max-states", "500000", "--max-transitions", "1200000"]
        result = call(exe, design, *args)
        report = stats(result)
        if (report["result"], int(report["depth"]), int(report["best_covered"])) != ("covered", depth, words):
            raise RuntimeError(f"unexpected search result: {result.stderr}")
        early = stats(call(exe, design, *args, "--depth", str(depth-1), status=1))
        if early["result"] != "bounded" or int(early["best_covered"]) != words-1:
            raise RuntimeError("incorrect lower bound")
        witness = list(csv.DictReader(io.StringIO(result.stdout)))
        stream = "".join(row["drive.serial"] for row in witness[1:])
        first, count = exhaustive(width)
        if stream != first:
            raise RuntimeError("mismatch in shortest stream or input ordering")
        test = Path(folder) / f"windows-{width}.csv"
        test.write_text(result.stdout, encoding="ascii")
        capture = call(exe, design, "capture", "-", "--register", "filtered", "--phase", "sample",
                       "--signals", "serial,window,majority,primed", "--vectors", test, "--stats")
        samples = list(csv.reader(io.StringIO(capture.stdout)))[1:]
        if len(samples) != depth or int(stats(capture)["checks"]) != depth+1+words:
            raise RuntimeError("unexpected replay length or number of checks")
        windows, votes = [], []
        for n, (time, serial, measured, value, primed) in enumerate(samples):
            if int(time) != 5+10*n or serial != stream[n] or int(primed) != int(n+1 >= width):
                raise RuntimeError("bad sample timing")
            if primed == "0":
                continue
            word = stream[n+1-width:n+1]
            if measured != word or int(value) != int(word.count("1") > width//2):
                raise RuntimeError("wrong window or majority")
            windows.append(measured)
            votes.append(value)
        if len(set(windows)) != words:
            raise RuntimeError("not all words occurred")
        results.append(dict(width=width, samples=depth, windows=words, shortest_stream=stream,
                            shortest_stream_count=count, binary_streams=2**depth,
                            states=int(report["states"]), transitions=int(report["transitions"]),
                            window_order=" ".join(windows), votes="".join(votes)))
    return results


def artifacts(rows):
    from stream_chart import chart
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return {"stream-study.csv": buf.getvalue(), "stream-study.svg": chart(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true")
    group.add_argument("--emit", type=int, choices=WIDTHS)
    args = parser.parse_args()
    if args.emit:
        print(circuit(args.emit), end="")
        return
    with tempfile.TemporaryDirectory(prefix="window coverage ") as folder:
        rows = audit(args.binary.resolve(strict=True), folder)
    for r in rows:
        print(f"{r['width']} bits: {r['shortest_stream_count']:,} of {r['binary_streams']:,} streams "
              f"cover {r['windows']} windows in {r['samples']} samples. First: {r['shortest_stream']}")
    for name, data in artifacts(rows).items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(data.encode("utf-8"))
        elif path.read_bytes() != data.encode("utf-8"):
            raise RuntimeError(f"{name} is stale")


if __name__ == "__main__":
    main()
