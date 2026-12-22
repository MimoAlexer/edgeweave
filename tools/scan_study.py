#!/usr/bin/env python3
"""Compare whole storage words and a single output on a mixed-edge RAM scanner."""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/scan4.ew"


def clean(phase):
    return format(phase, "02b") + "0101" + str(phase % 2)


def frames(word):
    # Store slot, four individual RAM cells and registered output.
    # The rise refreshes address zero and advances the pointer. The
    # fall reads the new slot. Two rising edges are five ns apart.
    slot, cells, echo = int(word[:2], 2), list(word[2:6]), word[6]

    def capture(t):
        return t, format(slot, "02b") + "".join(cells) + echo

    yield capture(0)
    for i in range(5):
        cells[0] = "0"
        slot = (slot + 1) % 4
        yield capture(5*i + 5)
        echo = cells[slot]
        yield capture(5*i + 7)


def trial(exe, phase, flipped):
    source = clean(phase)
    a, b = list(frames(source)), list(frames(flipped))
    observed = next((t for (t, x), (_, y) in zip(a, b) if x[-1] != y[-1]), None)
    # The reset row is the only one that can be rewritten. After one
    # full step the refreshed cells repeat with the four slot values.
    if b[2][1] != b[10][1]:
        raise ValueError("reference failed to close the loop")
    delay = 0 if b[0][1] == b[8][1] else 1
    if b[2][1] == a[2][1]:
        outcome = "exact"
    elif b[2][1] in {clean(i) for i in range(4)}:
        outcome = "shifted"
    else:
        outcome = "different"
    pair = subprocess.run([exe, "basins", DESIGN, "--replay-upset", source + ":" + flipped,
                           "--stats"], text=True, capture_output=True, check=True, timeout=30)
    expected = [[str(i//2), str(a[i][0]), a[i][1], b[i][1],
                 str(sum(l != r for l, r in zip(a[i][1], b[i][1])))]
                for i in range(0, 2*(4+delay)+1, 2)]
    if (list(csv.reader(io.StringIO(pair.stdout)))[1:] != expected or
            f"outcome={outcome} distance={delay} " not in pair.stderr):
        raise ValueError(f"wrong replay from {source} and {flipped}")
    # Equivalence includes t=0 and both edges. It must exhaust the
    # paired graph for a claim of permanent invisibility.
    compare = subprocess.run([exe, "equiv", DESIGN, DESIGN, "--clocked", "--signals", "echo",
                              "--left-state", source, "--right-state", flipped, "--quiet", "--stats"],
                             text=True, capture_output=True, timeout=30)
    match = re.search(r"result=(\w+) depth=\d+ time_ns=(\d+)", compare.stderr)
    wanted = "equivalent" if observed is None else "different"
    if (compare.returncode != int(observed is not None) or not match or match[1] != wanted or
            (observed is not None and int(match[2]) != observed)):
        raise ValueError(f"wrong observed difference from {source} and {flipped}: {compare.stderr}")
    return dict(source=source, disturbed=flipped, flips=int(expected[0][-1]), outcome=outcome,
                first_echo_ns=observed)


def table(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def event_trace(exe, initial):
    p = subprocess.run([exe, "run", DESIGN, "--state", initial, "--until", "27"],
                       text=True, capture_output=True, check=True, timeout=30)
    expected, prior = [], None
    for t, word in frames(initial):
        slot = int(word[:2], 2)
        values = [word[:2], word[slot+2], word[-1]]
        if values != prior:
            expected.append([str(t), *values])
        prior = values
    actual = list(csv.reader(io.StringIO(p.stdout)))[1:]
    if actual != expected:
        raise ValueError(f"clocked scanner differs from model at {initial}")
    return [(int(t), int(x, 2), int(cell), int(echo)) for t, x, cell, echo in actual]


def main():
    from scan_chart import chart
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve()
    rows = [trial(exe, phase, format(i, "07b")) for phase in range(4) for i in range(128)
            if clean(phase) != format(i, "07b")]
    invisible = Counter(r["outcome"] for r in rows if r["first_echo_ns"] is None)
    if invisible != {"exact": 4, "shifted": 8}:
        raise ValueError("the invisible set disagrees with the address parity argument")
    traces = [event_trace(exe, state) for state in (clean(0), "1001010", "0001110")]
    vectors = [dict(time_ns=t, **{"expect.echo": word[6]}) for t, word in frames(clean(0))]
    files = {"examples/scan4.csv": table(vectors), "docs/scan-study.csv": table(rows),
             "docs/scan-study.svg": chart(rows, traces)}
    for name, data in files.items():
        path = ROOT / name
        if args.write:
            path.write_bytes(data.encode())
        elif path.read_bytes() != data.encode():
            raise ValueError(f"rebuild {name} with --write")
    print(f"RAM scanner: {len(rows)} paired event replays and clocked comparisons, "
          f"{sum(invisible.values())} invisible disturbances, {invisible['shifted']} permanent shifts.")


if __name__ == "__main__":
    main()
