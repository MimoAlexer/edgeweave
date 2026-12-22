"""Differential single-bit upset trials using two simultaneous ROM walks."""

from collections import Counter, namedtuple
import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import unittest


Trial = namedtuple("Trial", "source phase bit flipped cycle entry distance phase_offset outcome")
SUMMARY = ["bit", "trials", "exact", "shifted", "different", "max_recovery", "total_recovery"]


def attractor(table, start):
    # After |V| steps the trajectory must be periodic. Rotate one traversal
    # so that the least numeric member is the first phase.
    v = start
    for _ in table:
        v = table[v]
    loop = [v]
    while table[loop[-1]] != v:
        loop.append(table[loop[-1]])
    i = loop.index(min(loop))
    return loop[i:] + loop[:i]


def experiment(table, start):
    width = (len(table) - 1).bit_length()
    assert len(table) == 1 << width
    words = [format(i, f"0{width}b") for i in range(len(table))]
    original = attractor(table, start)
    names = [f"q[{i}]" if width > 1 else "q" for i in reversed(range(width))]
    trials = []
    for phase, source in enumerate(original):
        for i, name in zip(reversed(range(width)), names):
            flipped = source ^ (1 << i)
            damaged = attractor(table, flipped)
            good, bad = source, flipped
            distance = 0
            while bad not in damaged:
                good, bad = table[good], table[bad]
                distance += 1
            offset = ""
            outcome = "different"
            if good in damaged:
                # The forward steps from the current reference to the
                # damaged copy give its phase lead, including wraparound.
                probe, offset = good, 0
                while probe != bad:
                    probe = table[probe]
                    offset += 1
                outcome = "exact" if good == bad else "shifted"
            trials.append(Trial(words[source], phase, name, words[flipped], words[damaged[0]],
                                words[bad], distance, offset, outcome))
    summary = [SUMMARY]
    for name in names:
        rows = [trial for trial in trials if trial.bit == name]
        counts = Counter(r.outcome for r in rows)
        recoveries = [r.distance for r in rows if r.outcome == "exact"]
        summary.append([name, len(rows), counts["exact"], counts["shifted"], counts["different"],
                        max(recoveries, default=""), sum(recoveries)])
    return trials, summary


def design(table, initial):
    width = (len(table) - 1).bit_length()
    words = " ".join(format(i, f"0{width}b") for i in table)
    return f"""clock tick 3/5 first 7
rom next q {words}
dff q next tick init {initial}
probe q
"""


class Upsets(unittest.TestCase):
    def compare(self, table, start, explicit=False, limits=()):
        width = (len(table) - 1).bit_length()
        bits = format(start, f"0{width}b")
        # The explicit state must supersede the design's declared initial value.
        net = design(table, "x" * width if explicit else bits)
        trials, summary = experiment(table, start)
        details = [Trial._fields, *trials]

        def verify(extra, expected, status=0):
            p = subprocess.run([EXE, "basins", "-", "--upsets", bits if explicit else "initial",
                                *extra], input=net, capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, status, f"{net}\n{extra}\n{p.stderr}")
            if "--quiet" in extra:
                self.assertEqual(p.stdout, "")
            else:
                actual = list(csv.reader(io.StringIO(p.stdout), strict=True))
                self.assertEqual(actual, [list(map(str, row)) for row in expected])

        verify([], summary)
        verify(["--details"], details)
        for limit in limits:
            failed = any(r.outcome != "exact" or r.distance > limit for r in trials)
            opts = ["--recover-within", str(limit)]
            verify(opts, summary, int(failed))
            verify([*opts, "--quiet"], [], int(failed))
        return trials, summary

    def test_random_rom_maps(self):
        for seed in range(14):
            rng = random.Random(6100 + seed)
            size = 1 << (2 + seed % 5)
            table = [rng.randrange(size) for _ in range(size)]
            with self.subTest(seed=seed, size=size):
                self.compare(table, rng.randrange(size), bool(seed % 2), [size])

    def test_phase_order_and_foreign_basin(self):
        # Transient 1 enters the cycle 0 -> 4 -> 7 -> 0 at state 4.
        # Flipping bit 2 of 7 takes the orbit to the distinct fixed point 3.
        table = [4, 5, 6, 3, 7, 2, 4, 0]
        trials, _ = self.compare(table, 1, limits=[0, 8])
        self.assertEqual({r.outcome for r in trials}, {"exact", "shifted", "different"})
        self.assertEqual(trials[0], Trial("000", 0, "q[2]", "100", "000", "100", 0, 1, "shifted"))
        self.assertEqual(trials[6], Trial("111", 2, "q[2]", "011", "011", "011", 0, "", "different"))
        self.compare(table, 3, explicit=True)

    def test_full_ring_has_no_exact_recovery(self):
        ring = [0, 5, 3, 2, 6, 1, 7, 4]
        table = [0] * len(ring)
        for source, target in zip(ring, ring[1:] + ring[:1]):
            table[source] = target
        _, summary = self.compare(table, 7, explicit=True, limits=[100])
        for row in summary[1:]:
            self.assertEqual(row[1:], [8, 0, 8, 0, "", 0])

    def test_exact_recovery_after_multiple_periods(self):
        table = [0] * 16
        for center in (0, 15):
            table[center] = 15 - center
            for bit in range(4):
                table[center ^ (1 << bit)] = 15 - center
        # Replace the one-step repair of 0001 with a seven-step path to
        # 1111. An odd duration preserves alignment with the 0/15 cycle.
        path = [1, 3, 5, 6, 9, 10, 12, 15]
        for a, b in zip(path, path[1:]):
            table[a] = b
        _, summary = self.compare(table, 5, limits=[0, 6, 7])
        self.assertEqual(summary[-1], ["q[0]", 2, 2, 0, 0, 7, 8])

    def test_deep_fixed_point_basin(self):
        table = list(range(1, 64)) + [63]
        _, summary = self.compare(table, 0, limits=[31, 32])
        self.assertEqual([r[-1] for r in summary[1:]], [32, 16, 8, 4, 2, 1])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/upset_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
