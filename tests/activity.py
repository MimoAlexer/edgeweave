"""Independent, dense reference for the waveform activity command."""

import csv
import io
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest


HEADER = ("signal,first,last,changes,rises,falls,unknown_changes,low_samples,"
          "high_samples,x_samples,shortest_low_ns,shortest_high_ns,short_pulses").split(",")


def metrics(name, samples, minimum):
    # Find bounded runs directly in the full sample string. Lookarounds let
    # adjacent pulses share endpoints without consuming either neighboring bit.
    low = [len(s) for s in re.findall(r"(?<=1)0+(?=1)", samples)]
    high = [len(s) for s in re.findall(r"(?<=0)1+(?=0)", samples)]
    edges = [a + b for a, b in zip(samples, samples[1:]) if a != b]
    short = sum(width < minimum for width in low + high)
    row = [name, samples[0], samples[-1], len(edges), edges.count("01"), edges.count("10"),
           sum("x" in edge for edge in edges), samples.count("0"), samples.count("1"),
           samples.count("x"), min(low, default=""), min(high, default=""), short]
    return list(map(str, row))


def sparse(signals):
    rows = [["time_ns", *signals]]
    size = len(next(iter(signals.values())))
    previous = None
    for t in range(size):
        levels = [samples[t] for samples in signals.values()]
        if levels != previous or t == size - 1 or t % 11 == 0:
            rows.append([str(t), *levels])
        previous = levels
    return "".join(",".join(row) + "\n" for row in rows)


class Activity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave activity ")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "input trace.csv"

    def verify(self, signals, *, names=None, start=None, end=None, minimum=0, reject=False,
               quiet=False, stats=False):
        self.path.write_text(sparse(signals), encoding="ascii")
        cmd = [EXE, "activity", self.path]
        if names is not None:
            cmd += ["--signals", ",".join(names)]
        if start is not None:
            cmd += ["--from", str(start)]
        if end is not None:
            cmd += ["--until", str(end)]
        if minimum:
            cmd += ["--min-pulse", str(minimum)]
        if reject:
            cmd.append("--reject-x")
        if quiet:
            cmd.append("--quiet")
        if stats:
            cmd.append("--stats")

        expected = [HEADER]
        failed = False
        for name in names or signals:
            samples = signals[name]
            if end is not None:
                samples = samples.ljust(end + 1, samples[-1])[:end + 1]
            samples = samples[start:]
            row = metrics(name, samples, minimum)
            expected.append(row)
            if (reject and "x" in samples) or int(row[-1]):
                failed = True
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, int(failed), f"{cmd!r}\n{result.stderr}")
        if quiet:
            self.assertEqual(result.stdout, "")
        else:
            self.assertEqual(list(csv.reader(io.StringIO(result.stdout), strict=True)), expected)
        if stats:
            self.assertRegex(result.stderr, r"\d+")

    def test_dense_random_waveforms(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                signals = {}
                for name, alphabet in [("p2", "01"), ("flag", "01x"), ("p10", "10"), ("a", "x01")]:
                    bits = [rng.choice(alphabet)]
                    for _ in range(95):
                        bits.append(rng.choice(alphabet) if rng.random() < 0.3 else bits[-1])
                    signals[name] = "".join(bits)
                self.verify(signals)
                names = rng.sample(list(signals), rng.randint(1, len(signals)))
                start = rng.randrange(60)
                self.verify(signals, names=names, start=start, end=start + rng.randrange(80),
                            minimum=rng.randint(1, 8), reject=bool(seed % 2))

    def test_inclusive_window_and_strict_threshold(self):
        # Complete runs have widths 3 (high) and 2 (low). Width 2 passes a
        # minimum of 2. Clipping away either neighboring sample excludes a run.
        signal = {"q": "0011100111"}
        for minimum in (2, 3, 4):
            self.verify(signal, minimum=minimum)
        for start, end in [(0, 6), (2, 7), (3, 6), (5, 5), (7, 18)]:
            self.verify(signal, start=start, end=end, minimum=4)
        self.verify({"toggle": "1010101"}, minimum=2)

    def test_unknowns_and_selection(self):
        signals = {"dirty": "x001x110x", "clean": "000111000", "idle": "111111111"}
        self.verify(signals, minimum=3, stats=True)
        self.verify(signals, names=["idle", "clean"], reject=True, minimum=3, stats=True)
        self.verify(signals, names=["dirty"], reject=True, start=1, end=3)
        self.verify(signals, names=["dirty"], reject=True, start=4, end=4)
        self.verify(signals, names=["dirty"], reject=True, quiet=True, stats=True)
        self.verify(signals, names=["idle"], reject=True, quiet=True, stats=True)
        self.verify({"only": "x"}, reject=True)
        self.verify({"only": "1"}, minimum=5)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/activity.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
