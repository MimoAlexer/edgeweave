#!/usr/bin/env python3
"""Check edge filtering and buffer order against independent sample histories."""
import argparse
from collections import Counter, defaultdict
import csv
import io
from itertools import groupby, product
from pathlib import Path
import subprocess
from pulse_oracle import simulate, PULSES

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "examples/pulse_train.csv"
CHAIN = ROOT / "examples/buffer_order.ew"


def cli(exe, *args, data=None):
    p = subprocess.run([exe, *args], text=True, input=data, capture_output=True, timeout=30)
    if p.returncode:
        raise ValueError(f"failed {args}: {p.stderr}")
    return p


def waveform(exe, end, *args):
    trace = cli(exe, "run", *args, "--stats")
    sample = cli(exe, "sample", "-", "--every", "1", "--until", str(end), data=trace.stdout)
    rows = list(csv.reader(io.StringIO(sample.stdout)))
    if [r[0] for r in rows[1:]] != list(map(str, range(end+1))):
        raise ValueError("wrong sampling grid")
    columns = {name: "".join(values) for name, *values in zip(*rows)}
    del columns["time_ns"]
    return columns, trace.stderr


def buffer(source, delay):
    # At integer t, inspect just the preceding d samples. On an exact
    # boundary, the new value at t has no effect on the pending delivery.
    prior = "x"
    output = []
    for t in range(len(source)):
        if t >= delay:
            runs = source[t-delay:t]
            if runs == "0" * delay or runs == "1" * delay:
                prior = runs[0]
        output.append(prior)
    return "".join(output)


def chain(data, delays):
    for delay in delays:
        data = buffer(data, delay)
    return data


def reference_order(source):
    signals = {"pulse": source}
    for names, delays in [(("first", "second", "ordered"), (1, 3, 10)),
                          (("slow", "middle", "reversed"), (10, 3, 1))]:
        value = source
        for name, d in zip(names, delays):
            signals[name] = value = buffer(value, d)
    return signals


def metrics(wave):
    intervals = [(bit, sum(1 for _ in group)) for bit, group in groupby(wave)]
    changes = len(intervals) - 1
    rises, falls = wave.count("01"), wave.count("10")
    shortest = {}
    for i in range(1, len(intervals)-1):
        v, n = intervals[i]
        if "x" in (v, intervals[i-1][0], intervals[i+1][0]):
            continue
        shortest[v] = min(shortest.get(v, n), n)
    return [wave[0], wave[-1], changes, rises, falls, changes-rises-falls, wave.count("0"),
            wave.count("1"), wave.count("x"), shortest.get("0", ""), shortest.get("1", ""), 0]


def sweep(exe, source):
    result = cli(exe, "sweep", CHAIN, "--vectors", VECTORS, "--delay", "first=1:12",
                 "--delay", "second=1:12", "--delay", "ordered=1:12", "--signals", "ordered",
                 "--from", "14", "--stats")
    reader = csv.reader(io.StringIO(result.stdout))
    if next(reader)[:4] != ["case", "delay.first", "delay.second", "delay.ordered"]:
        raise ValueError("unexpected delay columns")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["case", "first_ns", "second_ns", "third_ns", "pulses", "high_ns", "intervals_half_open"])
    families = defaultdict(set)
    pulses = Counter()
    for i, delays in enumerate(product(range(1, 13), repeat=3)):
        text = chain(source, delays)
        row = next(reader)
        expected = [i, *delays, "pass", 0, 0, "ordered", *metrics(text[14:])]
        if row != list(map(str, expected)):
            raise ValueError(f"wrong case {i}\n{row}\n{expected}")
        if sum(delays) != 14:
            continue
        families[tuple(sorted(delays))].add(text)
        count, high = int(row[11]), int(row[15])
        pulses[count] += 1
        starts = [t for t in range(1, len(text)) if text[t-1:t+1] == "01"]
        stops = [t for t in range(1, len(text)) if text[t-1:t+1] == "10"]
        if len(starts) != count or len(stops) != count:
            raise ValueError("incomplete high interval")
        runs = " ".join(f"[{a},{b})" for a, b in zip(starts, stops))
        writer.writerow([i, *delays, count, high, runs])
    if next(reader, None) is not None or pulses != Counter({0: 21, 1: 42, 3: 12, 5: 3}):
        raise ValueError("unexpected sweep size or pulse counts")
    if len(families) != 16 or sum(len(v) > 1 for v in families.values()) != 6:
        raise ValueError("wrong number of order-sensitive families")
    print("Checked 1,728 delay settings. Of 78 ordered triples totaling 14 ns, "
          "21 passed no pulses, 42 passed one, 12 passed three and 3 passed five.")
    print("Changing the order changed the waveform in 6 of 16 delay families.")
    return out.getvalue().encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true", help="regenerate figure and CSV")
    parser.add_argument("--quick", action="store_true", help="check the two circuits only")
    args = parser.parse_args()
    if args.quick and args.write:
        parser.error("--quick cannot regenerate the chart")
    exe = args.binary.resolve(strict=True)
    levels, log = waveform(exe, 159, ROOT / "examples/pulse_train.ew")
    if levels != simulate() or "cancellations=19 retractions=0" not in log:
        raise ValueError(f"pulse train disagrees with reference\n{log}")
    print("Checked 1,440 samples. Transport preserves 11 pulses. "
          "Staged inertial filtering leaves 3. One 14 ns inertial stage leaves 0.")
    source = "".join("1" if any(a <= t < b for a, b in PULSES) else "0" for t in range(180))
    data, log = waveform(exe, 179, CHAIN, "--vectors", VECTORS)
    if data != reference_order(source) or "cancellations=21 retractions=0" not in log:
        raise ValueError(f"ordered buffers disagree with reference\n{log}")
    if data["ordered"][14:] != "0"*86 + "1"*50 + "0"*30 or data["reversed"][14:] != "0"*166:
        raise ValueError("wrong output intervals")
    static = cli(exe, "timing", CHAIN, "--signals", "ordered,reversed")
    if [r["delay_ns"] for r in csv.DictReader(io.StringIO(static.stdout))] != ["14", "14"]:
        raise ValueError("incorrect timing paths")
    print("Checked 1,260 samples. Both paths take 14 ns for an isolated edge. "
          "Time high was 50 ns in one order and 0 ns in reverse.")
    if args.quick:
        return
    results = {"pulse-study.csv": sweep(exe, source)}
    from pulse_chart import chart
    results["pulse-study.svg"] = chart(data).encode("utf-8")
    for name, content in results.items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(content)
        elif path.read_bytes() != content:
            raise ValueError(f"{name} is stale")


if __name__ == "__main__":
    main()
