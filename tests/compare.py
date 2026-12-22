"""Differential checks for 'edgeweave compare' using dense integer-time sampling."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


HEADER = ["signal", "start_ns", "end_ns", "expected", "actual"]


def waveform(trace, names):
    text = io.StringIO(newline="")
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(["time_ns", *names])
    for time, state in trace:
        writer.writerow([time, *(state[n] for n in names)])
    return text.getvalue()


def dense(left, right, signals, start=0, end=None):
    """Look up each sample from scratch, then group consecutive equal pairs."""
    if end is None:
        end = max(left[-1][0], right[-1][0])

    def sample(trace, t, name):
        return next(state[name] for when, state in reversed(trace) if when <= t)

    rows = []
    for name in signals:
        pairs = ((sample(left, t, name), sample(right, t, name)) for t in range(start, end + 1))
        first = start
        for (a, b), group in itertools.groupby(pairs):
            count = sum(1 for _ in group)
            if a != b:
                rows.append([name, str(first), str(first + count - 1), a, b])
            first += count
    return rows


def random_trace(rng, names):
    state = {k: rng.choice("01x") for k in names}
    trace = [(0, state.copy())]
    for _ in range(rng.randint(5, 18)):
        # Some times have no changes. Others change several pins together.
        for name in rng.sample(names, rng.randrange(len(names) + 1)):
            state[name] = rng.choice("01x")
        trace.append((trace[-1][0] + rng.randint(1, 9), state.copy()))
    return trace


class Compare(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="edgeweave compare ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def verify(self, left, right, expected, *args, stdin=None):
        first = self.root / "expected.csv"
        second = self.root / "observed.csv"
        first.write_bytes(left.encode("ascii"))
        second.write_bytes(right.encode("ascii"))
        cmd = [EXE, "compare", "-" if stdin == 0 else first, "-" if stdin == 1 else second, *args]
        result = subprocess.run(cmd, text=True, capture_output=True, timeout=10,
                                input="" if stdin is None else (left, right)[stdin])
        self.assertEqual(result.returncode, int(bool(expected)), f"{cmd!r}\n{result.stderr}")
        if "--stats" in args:
            self.assertRegex(result.stderr, r"\d+")
        if "--quiet" in args:
            self.assertEqual(result.stdout, "")
        else:
            rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
            self.assertEqual(rows[:1], [HEADER])
            self.assertEqual(sorted(rows[1:]), sorted(expected))

    def test_random_dense_reference(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                names = ["a", "b", "c", "pin_2", "pin_11"]
                a, b = random_trace(rng, names), random_trace(rng, names)
                left, right = waveform(a, names), waveform(b, names[::-1])
                self.verify(left, right, dense(a, b, names))
                subset = rng.sample(names, rng.randint(1, 4))
                start = rng.randrange(25)
                end = start + rng.randrange(100)
                self.verify(left, right, dense(a, b, subset, start, end),
                            "--signals", ",".join(subset), "--from", str(start), "--until", str(end))

    def test_pair_changes_and_clipping(self):
        left = "time_ns,a\n0,0\n3,0\n5,1\n7,x\n10,0\n"
        right = "time_ns,a\n0,0\n2,1\n4,1\n5,0\n8,x\n"
        expected = [["a", "2", "4", "0", "1"], ["a", "5", "6", "1", "0"],
                    ["a", "7", "7", "x", "0"], ["a", "10", "10", "0", "x"]]
        self.verify(left, right, expected, stdin=0)
        clipped = [["a", "4", "4", "0", "1"], ["a", "5", "5", "1", "0"]]
        self.verify(left, right, clipped, "--from", "4", "--until", "5", stdin=1)
        self.verify(left, right, expected[2:3], "--from", "7", "--until", "7")
        self.verify(left, right, expected[3:], "--from", "8")
        self.verify(left, right, [], "--until", "1")
        self.verify(left, right, expected, "--quiet", "--stats")

    def test_redundant_samples_and_selected_signals(self):
        left = "time_ns,a,b\n0,x,1\n2,x,1\n4,1,0\n"
        right = "time_ns,b,a\n0,1,x\n4,0,1\n9,0,1\n"
        self.verify(left, right, [])
        self.verify(left, right, [], "--quiet", "--stats")
        other = "time_ns,extra,a\n0,0,x\n4,1,1\n6,1,x\n"
        self.verify(left, other, [], "--signals", "a", "--until", "5")
        self.verify(left, other, [["a", "6", "12", "1", "x"]], "--signals", "a", "--until", "12")

    def test_uint64_endpoints(self):
        # Literal expectations keep this test independent of the duration.
        end = 2**64 - 1
        left = f"time_ns,q\n0,0\n{end},x\n"
        right = f"time_ns,q\n0,1\n{end - 1},0\n"
        rows = [["q", "0", str(end - 2), "0", "1"], ["q", str(end), str(end), "x", "0"]]
        self.verify(left, right, rows)
        self.verify(left, right, rows[-1:], "--from", str(end), "--until", str(end))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/compare.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
