"""Differential temporal checks using explicit samples at every integer ns."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import unittest


def holds(kind, samples, pattern):
    if kind == "known":
        return all("x" not in value for value in samples)
    matches = [all(p == "?" or p == bit for p, bit in zip(pattern, value))
               for value in samples]
    return all(matches) if kind == "always" else any(matches)


def fixture(seed):
    rng = random.Random(seed)
    end = 93
    times = sorted({0, 3, 5, 15, 24, end, *rng.sample(range(1, end), 12)})
    drives = {t: "".join(rng.choices("0011x", k=4)) for t in times}
    lines = ["clock tick 3", "input data[3:0] " + drives[0],
             "dff q[3:0] data tick init 1001 after 2", "gate pair CAT q[1:0] data[3:2]",
             "probe tick data q pair", f"until {end}"]
    lines += [f"at {t} data {drives[t]}" for t in reversed(times) if t]

    # A capture at 3 + 6k is visible at 5 + 6k. Build every full sample
    # independently of window boundaries, even when no input changed.
    data = [drives[max(s for s in times if s <= t)] for t in range(end + 1)]
    samples = []
    trace = [["time_ns", "tick", "data[3:0]", "q[3:0]", "pair[3:0]"]]
    for t in range(end + 1):
        q = "1001" if t < 5 else data[3 + 6 * ((t - 5) // 6)]
        tick = str((t // 3) % 2)
        pair = q[-2:] + data[t][:2]
        samples.append({"tick": tick, "data": data[t], "q": q, "pair": pair,
                        "data[3:2]": data[t][:2], "q[2:1]": q[1:3],
                        "q[0]": q[-1], "pair[3]": pair[0]})
        state = [tick, data[t], q, pair]
        if not t or trace[-1][1:] != state:
            trace.append([str(t), *state])

    windows = []
    for i in range(60):
        kind = ("always", "eventually", "known")[i % 3]
        start = rng.randrange(end + 1)
        stop = rng.randint(start, end)
        if i % 5 == 0:
            start, stop = 0, end
        elif i % 5 == 1:
            stop = start
        elif i % 5 == 2:
            start, stop = 5, 19
        ref = rng.choice(list(samples[0]))
        values = [s[ref] for s in samples[start:stop + 1]]
        pattern = ""
        if kind != "known":
            # Some witnesses are guaranteed, others must be searched for.
            target = rng.choice(values) if rng.randrange(2) else rng.choices("01x", k=len(values[0]))
            pattern = "".join("?" if rng.randrange(4) == 0 else bit for bit in target)
        statement = f"{kind} {start} {stop} {ref} {pattern}".rstrip()
        windows.append((statement, holds(kind, values, pattern)))
    return lines, windows, trace, samples[24]["pair"]


class Windows(unittest.TestCase):
    def verify(self, net, checks, failures, expected_trace=None):
        result = subprocess.run([EXE, "run", "-", "--stats"], input=net, text=True,
                                capture_output=True, timeout=12)
        self.assertEqual(result.returncode, int(failures > 0), result.stderr)
        self.assertRegex(result.stderr, rf"\bchecks={checks}\b")
        self.assertRegex(result.stderr, rf"\bfailures={failures}\b")
        if expected_trace is not None:
            actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
            self.assertEqual(actual, expected_trace)

    def test_random_overlapping_windows(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                lines, windows, trace, pair = fixture(seed)
                passed = [line for line, ok in windows if ok]
                # A point expectation checks each lane. A window counts once.
                good = lines + passed + [f"expect 24 pair {pair}"]
                self.verify("\n".join(good), len(passed) + 4, 0, trace)
                other = "1" if pair[0] != "1" else "0"
                bad = lines + [line for line, _ in windows] + [f"expect 24 pair {other}{pair[1:]}"]
                self.verify("\n".join(bad), len(windows) + 4, len(windows) - len(passed) + 1, trace)

    def test_held_values_and_inclusive_boundaries(self):
        net = """input data[3:0] 10x1
at 10 data 0010
at 20 data 1010
at 30 data 00x1
always 2 9 data 1?x?
always 10 19 data 0010
eventually 5 10 data 0010
eventually 9 10 data 10x1
eventually 11 19 data[1:0] 10
known 10 29 data
known 0 30 data[3]
always 1 30 data ????
known 0 0 data[0]
eventually 35 39 data 00x1
until 40
"""
        trace = [["time_ns", "data[3:0]"], ["0", "10x1"], ["10", "0010"],
                 ["20", "1010"], ["30", "00x1"]]
        self.verify(net, 10, 0, trace)
        self.verify(net + """known 0 30 data
always 0 30 data 1111
eventually 10 29 data ??x?
always 19 20 data 0010
known 30 30 data[1]
expect 20 data 0101
""", 19, 9, trace)

    def test_post_settle_only(self):
        net = """clock clk 5
input d 0
dff q d clk init 0
gate different XOR d q
at 5 d 1
at 15 d 0
always 0 20 different 0
known 0 20 different
always 5 14 q 1
always 15 20 q 0
eventually 5 5 q 1
until 20
"""
        self.verify(net, 5, 0)
        self.verify(net + "eventually 0 20 different 1\n", 6, 1)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/windows.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
