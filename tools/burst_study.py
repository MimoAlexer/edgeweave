#!/usr/bin/env python3
"""Verify the peak and total switching of a multiplier on a cyclic Gray sequence."""
import argparse
import csv
import io
from pathlib import Path
import subprocess

from burst_chart import chart
from burst_oracle import peaks, sweep, trace

ROOT = Path(__file__).resolve().parents[1]
DESIGNS = [ROOT / "examples" / f"mask_{side}.ew" for side in ("output", "inputs")]


def vectors(phase):
    stimulus = ["time_ns,a,b,enable,expect.y"]
    for t in range(513):
        i = t % 256
        a = i ^ (i >> 1)
        enable = int((t-phase) % 256 < 128)
        stimulus.append(f"{t},{a:08b},11111111,{enable},{a*255*enable:016b}")
    return "\n".join(stimulus) + "\n"


def replay(exe, phase, events, widths, expected):
    stimulus = vectors(phase)
    for i, design in enumerate(DESIGNS):
        for width in widths:
            result = subprocess.run([exe, "switching", design, "--gates", "--group", "total",
                                     "--window", str(width), "--vectors", "-", "--reject-x"],
                                    input=stimulus, text=True, capture_output=True, timeout=20, check=True)
            row, = csv.DictReader(io.StringIO(result.stdout))
            actual = tuple(int(row[k]) for k in ("peak_toggles", "peak_start_ns", "peak_end_ns"))
            if actual != expected[i][width]:
                raise ValueError(f"{design.name} phase {phase} width {width}: "
                                 f"{actual} differs from {expected[i][width]}")
            if int(row["bits"]) != 385 or int(row["toggles"]) != sum(events[i]):
                raise ValueError("total switching count changed")


def study(exe):
    offsets = []
    for phase in range(256):
        signals = trace(phase)
        single = [{1: (max(row), row.index(max(row)), row.index(max(row))+1)} for row in signals]
        replay(exe, phase, signals, (1,), single)
        left, right = single[0][1], single[1][1]
        offsets.append(dict(phase=phase, output_total=sum(signals[0][:256]), inputs_total=sum(signals[1][:256]),
                            output_peak=left[0], inputs_peak=right[0], output_ns=left[2], inputs_ns=right[2]))
    if not all(r["inputs_total"] < r["output_total"] for r in offsets):
        raise ValueError("unexpected full-period comparison")
    largest = max(offsets, key=lambda r: r["inputs_peak"] - r["output_peak"])
    if largest["phase"] != 43:
        raise ValueError("unexpected largest one-slot peak increase")
    print("Checked all 256 starting offsets at one nanosecond.", flush=True)

    signals = trace(43)
    expected = [peaks(row) for row in signals]
    replay(exe, 43, signals, range(2, 257), expected)
    detail = [dict(width_ns=w, output_peak=left, output_start=lo, output_end=hi,
                   inputs_peak=right, inputs_start=ro, inputs_end=rh)
              for w, (left, lo, hi) in expected[0].items()
              for right, ro, rh in (expected[1][w],)]
    if [r["width_ns"] for r in detail if r["inputs_peak"] > r["output_peak"]] != list(range(1, 29)):
        raise ValueError("unexpected crossing at phase 43")
    print("Checked every integer window width through 256 ns at offset 43.", flush=True)
    # An entire high block including entry and exit first fits at 129 ns.
    unusual = trace(85)
    replay(exe, 85, unusual, (128, 129, 130), [peaks(row) for row in unusual])
    overall = [dict(width_ns=w, **row) for w, row in sweep().items()]
    if (overall[0]["higher"], overall[0]["equal"], overall[0]["lower"]) != (253, 1, 2):
        raise ValueError("unexpected count of one-nanosecond peak increases")
    if [r["higher"] for r in overall[127:130]] != [0, 1, 0]:
        raise ValueError("the 129 ns exception is missing")
    print("Counted all 65,536 phase and width combinations with the independent model.")
    return offsets, detail, overall, signals


def table(rows):
    buf = io.StringIO()
    out = csv.DictWriter(buf, list(rows[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    offsets, detail, overall, signals = study(args.binary.resolve(strict=True))
    files = {"docs/burst-study.svg": chart(offsets, signals),
             "docs/burst-offsets.csv": table(offsets), "docs/burst-study.csv": table(detail),
             "docs/burst-widths.csv": table(overall), "examples/mask_gray.csv": vectors(43)}
    for name, data in files.items():
        if args.write:
            (ROOT / name).write_bytes(data.encode("utf-8"))
        elif (ROOT / name).read_bytes() != data.encode("utf-8"):
            raise RuntimeError(f"{name} is stale")


if __name__ == "__main__":
    main()
