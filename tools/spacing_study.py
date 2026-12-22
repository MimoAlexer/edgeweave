#!/usr/bin/env python3
"""Single-error correction with two flips at chosen times in a clock period."""
import argparse
from bisect import bisect_right
import csv
from itertools import combinations
import io
from pathlib import Path
import subprocess
import re

from upset_study import encode, table

ROOT = Path(__file__).resolve().parents[1]
COUNTER = ROOT / "examples/phase7.ew"
CODE = [encode(i) for i in range(16)]
DECODE = []
for word in range(128):
    near = [i for i, code in enumerate(CODE) if bin(code ^ word).count("1") <= 1]
    if len(near) != 1:
        raise ValueError("codewords do not cover all seven-bit words exactly once")
    DECODE.append(near[0])


def schedule(pair):
    # One uninterrupted run for a pair. At the end of each trial the
    # word is clean again, possibly at the wrong phase. Wait for the
    # requested phase before starting the next trial. No reset pulses.
    q = 0
    now = -5
    timeline = {}
    trials = []
    for gap in range(11):
        for offset in range(10):
            for phase in range(16):
                # Last observation was on a rising edge. At least one
                # clean edge separates it from the next experiment.
                delta = (phase-q) % 16 or 16
                base = now + delta * 10
                t1, t2 = base + offset, base + offset + gap
                timeline[t1] = 1 << pair[0]
                timeline[t2] = timeline.get(t2, 0) | (1 << pair[1])
                # An error on a rising edge is applied after capture.
                # Check one rise strictly after the second upset.
                intervening = (offset+gap) // 10
                now = base + 10*(intervening+1)
                target = (phase + intervening + 1) % 16
                if intervening:
                    q = target
                else:
                    damaged = CODE[phase] ^ (1 << pair[0]) ^ (1 << pair[1])
                    q = (DECODE[damaged] + 1) % 16
                trials.append((gap, offset, phase, base, now, target, q))
    return timeline, trials


def simulate(exe, events, end, delay=0):
    flags = ["--until", str(end), "--stats"]
    if delay:
        flags += ["--delay", f"q={delay}"]
    for ns, mask in events.items():
        flags += ["--flip", f"{ns}:{mask:07b}"]
    p = subprocess.run([exe, "run", COUNTER, *flags], capture_output=True, text=True,
                       timeout=60, check=True)
    flips = sum(bin(mask).count("1") for mask in events.values())
    if not re.search(fr"\bflips={flips} unknown_flips=0\b", p.stderr):
        raise ValueError("missing flips in event simulation")
    records = {}
    for t, q, phase, syndrome in list(csv.reader(io.StringIO(p.stdout)))[1:]:
        word = int(q, 2)
        if not (int(phase, 2) == DECODE[word] and
                int(syndrome, 2) == (word ^ CODE[word % 16]) >> 4):
            raise ValueError(f"wrong decoder at {t} ns")
        records[int(t)] = word
    return records


def reference(events, end, delay):
    # Model the internal samples separately from the delayed visible bus.
    # Check every event, including intermediate arrivals later overwritten.
    future, results = {}, {}
    sample = visible = 0
    instants = set(events) | set(range(5, end+1, 10))
    observable = {t+delay for t in instants if t+delay <= end}
    for t in sorted({0} | instants | observable):
        old = visible
        visible = future.get(t, visible)
        fresh = CODE[(DECODE[visible]+1) % 16] if t % 10 == 5 else sample
        fresh ^= events.get(t, 0)
        if fresh != sample:
            sample = fresh
            if not delay:
                visible = sample
            else:
                future[t+delay] = sample
        if not t or visible != old:
            results[t] = visible
    return results


def sweep(exe):
    counts = {(gap, offset): [0, 0] for gap in range(11) for offset in range(10)}
    for pair in combinations(range(7), 2):
        events, trials = schedule(pair)
        end = trials[-1][4]
        trace = simulate(exe, events, end)
        if trace != reference(events, end, 0):
            raise ValueError(f"event stream disagrees for bits {pair}")
        # Some edges do not change any probe. Project the last settled
        # word onto every requested observation boundary.
        times = sorted(trace)

        def sample(t):
            return trace[times[bisect_right(times, t)-1]]

        for gap, offset, phase, base, time, target, predicted in trials:
            if sample(base) != (CODE[phase] ^ events.get(base, 0)):
                raise ValueError(f"wrong initial phase at {base} ns")
            current = sample(time)
            if current != CODE[predicted]:
                raise ValueError(f"wrong recovered word at {time}, phase {phase}")
            exact = current == CODE[target]
            if exact != (offset+gap >= 10):
                raise ValueError("edge crossing did not predict recovery")
            counts[gap, offset][int(not exact)] += 1
    rows = []
    for (gap, offset), (exact, shifted) in counts.items():
        if exact + shifted != 336:
            raise ValueError("incomplete phase sweep")
        rows.append(dict(separation_ns=gap, offset_ns=offset, exact=exact, shifted=shifted))
    return rows


def transport(exe):
    rows = []
    for delay in range(11):
        for offset in range(10):
            events = {5+offset: 16, 7+offset: 32}
            end = 65+delay
            native = simulate(exe, events, end, delay)
            if native != reference(events, end, delay):
                raise ValueError(f"arrival mismatch for latency {delay}, offset {offset}")
            actual = native[max(native)]
            expected = CODE[7]
            exact = actual == expected
            if exact != (offset + 2 + max(0, delay - 1) >= 10):
                raise ValueError(f"timing boundary disagrees at {delay}, {offset}")
            rows.append(dict(latency_ns=delay, offset_ns=offset,
                             final_code=format(actual, "07b"), exact=int(exact)))
    return rows


def checks(trace):
    return [dict(time_ns=t, **{"expect.q": format(w, "07b"), "expect.phase": format(DECODE[w], "04b"),
                               "expect.syndrome": format((w ^ CODE[w % 16]) >> 4, "03b")})
            for t, w in trace.items()]


def main():
    from spacing_chart import chart
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve()
    sweep_rows = sweep(exe)
    lag_rows = transport(exe)
    files = {"docs/spacing-study.csv": table(sweep_rows), "docs/spacing-delay.csv": table(lag_rows)}
    traces = {}
    for t in (12, 13):
        events = {t: 16, t+2: 32}
        trace = simulate(exe, events, 27)
        if trace != reference(events, 27, 0):
            raise ValueError("mismatch in demonstration trace")
        files[f"examples/spacing{t}.csv"] = table(checks(trace))
        traces[t] = trace
    files["docs/spacing-study.svg"] = chart(sweep_rows, traces, DECODE)
    for name, data in files.items():
        path = ROOT / name
        if args.write:
            path.write_bytes(data.encode())
        elif path.read_bytes() != data.encode():
            raise ValueError(f"rebuild {name} with --write")
    for t in traces:
        subprocess.run([exe, "run", COUNTER, "--flip", f"{t}:q[4]", "--flip", f"{t+2}:q[5]",
                        "--until", "27", "--vectors", ROOT / f"examples/spacing{t}.csv", "--quiet"],
                       timeout=30, check=True)
    print("Flip spacing: 36,960 paired schedules in 21 continuous runs, "
          "110 clock-to-Q timing cases and two standalone replays.")


if __name__ == "__main__":
    main()
