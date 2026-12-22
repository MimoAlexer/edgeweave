#!/usr/bin/env python3
"""Test a saturating button filter and a one-bit control memory fault."""
import argparse
import csv
import io
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/debounce.ew"
IMAGE = ROOT / "examples/wrap.hex"
WIDTHS = range(1, 9)


def model(width):
    return (DESIGN.read_text().replace("00000", "0" * width)
            .replace("00001", format(1, f"0{width}b")).replace("11111", "1" * width)
            .replace("five-bit", f"{width}-bit").replace("31", str(2**width - 1)))


def unroll(width):
    """Build a second circuit, one combinational stage per sample."""
    size = 2**width
    lines = [f"input history {'0'*size}", f"const first {'0'*width}",
             "const unit " + format(1, f"0{width}b"), f"const maximum {'1'*width}"]
    for name, freeze in (("good", 1), ("bad", 0)):
        state = "first"
        for n in range(size):
            pin = f"history[{size-n-1}]"
            suffix = f"{name}_{n}"
            lines.extend([f"gate full_{suffix} EQ {state} maximum",
                          f"rom stop_{suffix} full_{suffix} 0 {freeze}",
                          f"gate sum_{suffix} ADD {state} unit",
                          f"gate inc_{suffix} MUX stop_{suffix} sum_{suffix} {state}",
                          f"gate state_{suffix} MUX {pin} first inc_{suffix}"])
            state = f"state_{suffix}"
        lines.append(f"gate {name} EQ {state} maximum")
    lines.extend(["gate change XOR good bad", "probe good bad change"])
    return "\n".join(lines) + "\n"


def call(exe, *args, data=None, code=0):
    res = subprocess.run([exe, *args], input=data, text=True, capture_output=True, timeout=35)
    if res.returncode != code:
        raise RuntimeError(f"unexpected status {res.returncode}: {res.stderr}")
    return res


def fields(text):
    return dict(re.findall(r"\b(\w+)=([a-z0-9]+)\b", text))


def enumerate_small(exe, width):
    size = 2**width
    result = call(exe, "truth", "-", data=unroll(width))
    compared = 0
    disagreements = 0
    for i, row in enumerate(csv.reader(io.StringIO(result.stdout))):
        if not i:
            if row[-3:] != ["expect.good", "expect.bad", "expect.change"]:
                raise RuntimeError("unrolled trace headers changed")
            continue
        _, bits, good, bad, change = row
        run = len(bits) - len(bits.rstrip("1"))
        expected = (int(run >= size-1), int(run % size == size-1), int(run == size))
        if (int(good), int(bad), int(change)) != expected or int(bits, 2) != i-1:
            raise RuntimeError(f"unrolled row {width}, {i} disagrees with suffix length")
        compared += 1
        disagreements += int(change)
    if compared != 2**size or disagreements != 1:
        raise RuntimeError("truth table size or failure count changed")
    return compared


def transitions(exe, data, size, fault):
    # First test uninterrupted high, then reach each count and release.
    # Capture settled rows so even self-loop transitions are recorded.
    inputs = [1] * size
    for n in range(size):
        inputs += [0] + [1] * n + [0]
    drives = [f"at {10*i+5} button {value}" for i, value in enumerate(inputs)
              if not i or inputs[i-1] != value]
    schedule = "\n".join([*drives, f"until {10*len(inputs)-5}", ""])
    patch = ["--image", f"freeze={IMAGE}"] if fault else []
    p = call(exe, "capture", "-", "--register", "count", "--signals", "button,count,ready",
             "--phase", "settled", "--stats", *patch, data=data+schedule, code=int(fault))
    if f"checks={len(inputs)} failures={int(fault)}" not in p.stderr:
        raise RuntimeError("unexpected capture checks")
    table, prev = {}, 0
    rows = csv.reader(io.StringIO(p.stdout))
    next(rows)
    rows = list(rows)
    if len(rows) != len(inputs):
        raise RuntimeError("capture lost or added an input edge")
    for n, (pin, raw) in enumerate(zip(inputs, rows)):
        time, value, bits, ready = raw
        if int(time) != 10*n+5 or int(value) != pin:
            raise RuntimeError("capture lost an input edge")
        entry = int(bits, 2), int(ready)
        if table.setdefault((prev, pin), entry) != entry:
            raise RuntimeError("inconsistent transition from the same state")
        prev = entry[0]
    if len(table) != 2*size:
        raise RuntimeError("missing counter transitions")
    return table


def count_histories(good, faulty, size):
    # Count first divergent ready outputs on measured transition pairs.
    # Keeping multiplicities is essential even when histories merge.
    safe = {(0, 0): 1}
    for step in range(1, size+1):
        next_safe, new_failures = {}, 0
        for (left, right), multiplicity in safe.items():
            for pin in (0, 1):
                a, ready = good[left, pin]
                b, observed = faulty[right, pin]
                if ready != observed:
                    new_failures += multiplicity
                else:
                    key = (a, b)
                    next_safe[key] = next_safe.get(key, 0) + multiplicity
        if step < size and new_failures:
            raise RuntimeError("earlier differing histories than expected")
        safe = next_safe
    if sum(safe.values()) + new_failures != 2**size or new_failures != 1:
        raise RuntimeError("unexpected count of failing histories")
    return new_failures


def check_committed_output(exe, data, samples):
    # Another register carries the obligation to the following edge.
    # Its check observes ready directly without inspecting next or drop.
    design = data.replace("sampled count drop 0",
                          "dff owed stay tick init 0\nsampled owed ready 1 when owed")
    good = call(exe, "verify", "-", "--stats", data=design)
    bad = call(exe, "verify", "-", "--image", f"freeze={IMAGE}", "--stats", data=design, code=1)
    result = fields(bad.stderr)
    if (fields(good.stderr).get("result") != "verified" or result.get("result") != "violation"
            or result.get("depth") != str(samples+1)):
        raise RuntimeError("committed ready disagrees with predicted drop")


def audit(exe):
    rows = []
    for width in WIDTHS:
        data = model(width)
        samples = 2**width
        end = 10*samples - 5
        ok = call(exe, "verify", "-", "--stats", data=data)
        bad = call(exe, "verify", "-", "--image", f"freeze={IMAGE}", "--stats", data=data, code=1)
        early = call(exe, "verify", "-", "--image", f"freeze={IMAGE}", "--stats",
                     "--depth", str(samples - 1), data=data)
        for run, result in ((ok, "verified"), (bad, "violation"), (early, "bounded")):
            stats = fields(run.stderr)
            depth = samples - int(result == "bounded")
            expected = dict(result=result, states=str(samples), depth=str(depth),
                            transitions=str(depth * 2), time_ns=str(10*depth-5))
            if any(stats.get(k) != value for k, value in expected.items()):
                raise RuntimeError(f"unexpected verification result at {width} bits: {run.stderr}")
        witness = list(csv.reader(io.StringIO(bad.stdout)))
        if len(witness) != samples + 2 or any(row[1] != "1" for row in witness[2:]):
            raise RuntimeError(f"unexpected witness at width {width}")
        if witness[-1] != [str(end), "1", "0"*width]:
            raise RuntimeError("counter failed to wrap")
        for n, row in enumerate(witness[2:], 1):
            if row != [str(10*n-5), "1", format(n % samples, f"0{width}b")]:
                raise RuntimeError("incorrect sequence in counterexample")

        # Replay with a single held button, without the search machinery.
        stimulus = f"at 5 button 1\nuntil {end}\n"
        recorded = []
        for patch, status in (([], 0), (["--image", f"freeze={IMAGE}"], 1)):
            sim = call(exe, "run", "-", *patch, "--stats", "--signals", "ready",
                       data=data + stimulus, code=status)
            output = f"time_ns,ready\n0,0\n{end-10},1\n"
            if status:
                output += f"{end},0\n"
            if sim.stdout != output or f"checks={samples} failures={status}" not in sim.stderr:
                raise RuntimeError("edge-driven replay disagrees with the search")
            changes = {int(row["time_ns"]): row["ready"] for row in csv.DictReader(io.StringIO(sim.stdout))}
            ready = changes[0]
            bits = []
            for time in range(5, end+1, 10):
                ready = changes.get(time, ready)
                bits.append(ready)
            recorded.append("".join(bits))
        check_committed_output(exe, data, samples)
        good_graph = transitions(exe, data, samples, False)
        bad_graph = transitions(exe, data, samples, True)
        failed = count_histories(good_graph, bad_graph, samples)
        visited = enumerate_small(exe, width) if width <= 4 else 0
        rows.append(dict(width=width, first_drop_sample=samples, time_ns=end,
                         states=int(fields(bad.stderr)["states"]),
                         transitions=int(fields(bad.stderr)["transitions"]),
                         binary_histories=2**samples, failing_histories=failed,
                         enumerated_histories=visited,
                         faulty_count_words=" ".join(row[2] for row in witness[2:]),
                         ready_correct=recorded[0], ready_faulty=recorded[1]))
    return rows


def artifacts(rows):
    from button_chart import chart
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return {"button-study.csv": buf.getvalue(), "button-study.svg": chart(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "edgeweave")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--emit", type=int, choices=WIDTHS, help="emit a counter of this width")
    parser.add_argument("--unroll", type=int, choices=range(1, 5), help="emit an exhaustive combinational fixture")
    args = parser.parse_args()
    if args.emit or args.unroll:
        if args.write or (args.emit and args.unroll):
            parser.error("choose one of --emit, --unroll, --write")
        print(model(args.emit) if args.emit else unroll(args.unroll), end="")
        return
    rows = audit(args.binary.resolve(strict=True))
    print(f"Checked {len(rows)} widths and enumerated {sum(r['enumerated_histories'] for r in rows):,} small histories.")
    five = rows[4]
    print(f"Five bits: {five['transitions']} transitions to find one failure among "
          f"{five['binary_histories']:,} possible histories at depth {five['first_drop_sample']}.")
    for name, data in artifacts(rows).items():
        path = ROOT / "docs" / name
        if args.write:
            path.write_bytes(data.encode("utf-8"))
        elif path.read_bytes() != data.encode("utf-8"):
            raise RuntimeError(f"{name} is stale")


if __name__ == "__main__":
    main()
