"""Compare the four-entry RAM FIFO to an independent deque at every trace row."""

from collections import deque
import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


FIFO = Path(__file__).resolve().parents[1] / "examples" / "fifo.ew"
HEADER = ["time_ns", "tick", "push", "pop", "data[3:0]", "count[2:0]", "full", "valid",
          "rd[1:0]", "wr[1:0]", "front[3:0]", "last[3:0]"]


def reference(drives, end):
    queue = deque()
    reads = writes = 0
    last = "xxxx"
    pins = {"push": 0, "pop": 0, "data": "0000"}
    for t in sorted(set(range(0, end + 1, 5)) | drives.keys()):
        before = pins.copy()
        pins.update(drives.get(t, {}))
        if t % 5 and pins == before:
            continue  # Redriving an unchanged value produces no row.
        if t % 10 == 5:
            # Read the old front first, then test the remaining space.
            # This covers both replacement at capacity and no bypass at empty.
            if pins["pop"] and queue:
                last = queue.popleft()
                reads += 1
            if pins["push"] and len(queue) < 4:
                queue.append(pins["data"])
                writes += 1
        yield [str(t), str(t // 5 % 2), str(pins["push"]), str(pins["pop"]), pins["data"],
               f"{len(queue):03b}", str(int(len(queue) == 4)), str(int(bool(queue))),
               f"{reads % 4:02b}", f"{writes % 4:02b}", queue[0] if queue else None, last]


def replace_stimulus(drives, end):
    lines = FIFO.read_text(encoding="utf-8").splitlines()
    probe = next(i for i, line in enumerate(lines) if line.startswith("probe "))
    source = lines[:probe + 1]
    for t, updates in drives.items():
        source.extend(f"at {t} {name} {value}" for name, value in updates.items())
    return "\n".join([*source, f"until {end}", ""])


class Fifo(unittest.TestCase):
    def cli(self, *args, source=None):
        result = subprocess.run([EXE, *args], input=source, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def verify(self, drives, end, *, original=False):
        source = None if original else replace_stimulus(drives, end)
        trace = self.cli("run", FIFO if original else "-", source=source)
        rows = csv.reader(io.StringIO(trace), strict=True)
        self.assertEqual(next(rows), HEADER)
        for i, (got, want) in enumerate(itertools.zip_longest(rows, reference(drives, end)), 1):
            self.assertIsNotNone(got, f"missing row {i}: {want}")
            self.assertIsNotNone(want, f"unexpected row {i}: {got}")
            self.assertEqual(len(got), len(HEADER))
            if want[10] is None:
                # An empty FIFO may expose stale RAM at the read address.
                self.assertRegex(got[10], r"^[01x]{4}$")
                got[10] = None
            self.assertEqual(got, want, f"CSV row {i} at {want[0]} ns")
        return trace

    def test_shipped_example_and_flag_activity(self):
        self.cli("check", FIFO)
        drives = {
            1: {"push": 1, "data": "0001"}, 12: {"data": "0010"},
            22: {"data": "0011"}, 32: {"data": "0100"}, 42: {"data": "0101"},
            52: {"pop": 1}, 62: {"push": 0}, 112: {"push": 1, "data": "0110"},
            122: {"push": 0},
        }
        trace = self.verify(drives, 130, original=True)
        report = self.cli("activity", "-", "--signals", "full,valid", "--min-pulse", "10",
                          "--reject-x", source=trace)
        self.assertEqual(report.splitlines()[1:], [
            "full,0,0,2,1,1,0,101,30,0,,30,0",
            "valid,0,0,4,2,2,0,31,100,0,20,10,0",
        ])

    def test_every_request_at_each_depth(self):
        requests = []
        for depth, push, pop in itertools.product(range(5), range(2), range(2)):
            requests.extend([(1, 0)] * depth)
            requests.append((push, pop))
            requests.extend([(0, 1)] * 5)  # Fully drain and try one more pop.
        drives = {5 + 10 * i: {"push": push, "pop": pop, "data": f"{i % 16:04b}"}
                  for i, (push, pop) in enumerate(requests)}
        self.verify(drives, 10 * len(requests))

    def test_seeded_traffic_and_unknown_payloads(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                rng = random.Random(4100 + seed)
                drives = {}
                for i in range(128):
                    # Change inputs on a falling edge, before a rise, or on the rise itself.
                    t = i * 10 + rng.choice((0, 1, 4, 5))
                    data = "".join(rng.choices("01x" if i % 7 == 0 else "01", k=4))
                    drives[t] = {"push": rng.randrange(2), "pop": rng.randrange(2), "data": data}
                # Drain any tail so even the final accepted items are observed.
                drives[1280] = {"push": 0, "pop": 1}
                self.verify(drives, 1330)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/fifo.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
