"""Independent digital reference for the eleven-pulse, 14 ns buffer study.

simulate() returns a dict of nine strings indexed by integer time 0 through
159 ns. It checks a dense input-history calculation against a separate run
interval model. No simulator or netlist reader is used. On the command line,
print measurements for 14..159 ns, or use --changes for a change-only trace.
"""

import argparse
import csv
from itertools import groupby
import sys


START, STOP = 14, 160
SIGNALS = "pulse t1 t2 t3 i1 i2 i3 flat mismatch".split()
STAGES = ((3, 4), (5, 4), (6, 6))
# Half-open high intervals. The shortest gap is 2 ns, so transport edges
# remain strictly ordered even after widening by 1 ns at the first stage.
PULSES = ((20, 21), (30, 32), (40, 43), (50, 54), (60, 65), (72, 78),
          (86, 93), (95, 101), (105, 110), (115, 122), (128, 136))


def _history(source, rise, fall, transport):
    """Look back from each observation time independently of the event queue."""
    output = []
    level = "x"
    for t in range(STOP):
        arriving = []
        for value, delay in (("1", rise), ("0", fall)):
            start = t - delay
            if start < 0:
                continue
            if transport:
                previous = source[start - 1] if start else "x"
                accepted = source[start] == value and previous != value
            else:
                # A change at t itself cannot prevent an arrival at t.
                accepted = source[start:t] == value * delay
            if accepted:
                arriving.append(value)
        if len(arriving) > 1:
            raise ValueError(f"coincident transport arrivals at {t} ns")
        if arriving:
            level = arriving[0]
        output.append(level)
    return "".join(output)


def _dense():
    wave = {"pulse": "".join("1" if any(a <= t < b for a, b in PULSES) else "0"
                             for t in range(STOP))}
    for prefix in ("i", "t"):
        levels = wave["pulse"]
        for stage, (rise, fall) in enumerate(STAGES, 1):
            levels = _history(levels, rise, fall, prefix == "t")
            wave[f"{prefix}{stage}"] = levels
    wave["flat"] = _history(wave["pulse"], 14, 14, False)
    wave["mismatch"] = "".join("x" if "x" in (i, t) else str(int(i != t))
                               for i, t in zip(wave["i3"], wave["t3"]))
    return wave


def _inertial(transitions, rise, fall):
    """Filter complete desired runs. The last run continues indefinitely."""
    result = []
    canceled = 0
    for index, (start, value) in enumerate(transitions):
        if result and result[-1][1] == value:
            continue
        due = start + (rise if value else fall)
        if index + 1 < len(transitions) and transitions[index + 1][0] < due:
            canceled += 1
        else:
            result.append((due, value))
    return result, canceled


def _render(transitions):
    result = ["x"] * STOP
    for (start, value), (end, _) in zip(transitions, transitions[1:] + [(STOP, None)]):
        if not start < end <= STOP:
            raise ValueError("study intervals must be ordered and entirely in the window")
        result[start:end] = [str(value)] * (end - start)
    return "".join(result)


def _intervals():
    pulse = [(0, 0)]
    for a, b in PULSES:
        pulse.extend(((a, 1), (b, 0)))
    runs = {"pulse": pulse}
    canceled = dict.fromkeys(SIGNALS, 0)
    inertial, highs, initial_low = pulse, PULSES, 0
    for stage, (rise, fall) in enumerate(STAGES, 1):
        inertial, canceled[f"i{stage}"] = _inertial(inertial, rise, fall)
        runs[f"i{stage}"] = inertial
        initial_low += fall
        highs = [(a + rise, b + fall) for a, b in highs]
        runs[f"t{stage}"] = [(initial_low, 0)]
        for a, b in highs:
            runs[f"t{stage}"].extend(((a, 1), (b, 0)))
    runs["flat"], canceled["flat"] = _inertial(pulse, 14, 14)

    # Each single transition toggles XOR. Simultaneous transitions cancel.
    left, right = runs["i3"], runs["t3"]
    if left[0] != right[0]:
        raise ValueError("study paths must resolve to low together")
    flips = {t for t, _ in left[1:]} ^ {t for t, _ in right[1:]}
    runs["mismatch"] = [left[0]] + [(t, i % 2) for i, t in enumerate(sorted(flips), 1)]
    return {key: _render(runs[key]) for key in SIGNALS}, canceled


def simulate():
    """Return settled 0/1/x samples in the same order as the netlist probes."""
    dense = _dense()
    intervals, _ = _intervals()
    for name in SIGNALS:
        if dense[name] != intervals[name]:
            t = next(i for i in range(STOP) if dense[name][i] != intervals[name][i])
            raise AssertionError(f"{name} differs at {t} ns between the two models")
    return intervals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--changes", action="store_true", help="emit change-only trace CSV")
    args = parser.parse_args()
    wave = simulate()
    out = csv.writer(sys.stdout, lineterminator="\n")
    if args.changes:
        out.writerow(["time_ns", *SIGNALS])
        previous = None
        for t, row in enumerate(zip(*wave.values())):
            if row != previous:
                out.writerow([t, *row])
                previous = row
        return

    _, canceled = _intervals()
    out.writerow(["signal", "high_runs", "high_samples", "shortest_high_ns",
                  "shortest_low_ns", "canceled_writes"])
    for name, text in wave.items():
        window = text[START:STOP]
        if "x" in window or window[0] != "0" or window[-1] != "0":
            raise AssertionError(f"{name} needs complete highs in a settled window")
        runs = [(v, len(list(group))) for v, group in groupby(window)]
        highs = [n for v, n in runs if v == "1"]
        lows = [n for v, n in runs[1:-1] if v == "0"]
        out.writerow([name, len(highs), sum(highs), min(highs, default=""),
                      min(lows, default=""), canceled[name]])


if __name__ == "__main__":
    main()
