"""Exhaustively minimize small observation schedules from independent run traces."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


def dense(text, end):
    rows = csv.reader(io.StringIO(text), strict=True)
    header = next(rows)
    events = {int(t): fields for t, *fields in rows}
    frames = []
    for t in range(end + 1):
        if t in events:
            current = events[t]
        frames.append(current)
    return ["time_ns", *("expect." + name for name in header[1:])], frames


def minimum(eligible, end):
    # All integer instants are candidates, even where the clean run had
    # no event. Ignore trials with no known opposite inside their deadline.
    targets = [times for times in eligible if times]
    for size in range(end + 2):
        for schedule in itertools.combinations(range(end + 1), size):
            if all(not times.isdisjoint(schedule) for times in targets):
                return schedule
    raise AssertionError("the complete timeline must cover every nonempty set")


def masked(width, masks, seed):
    rng = random.Random(seed)
    zero = "0" * width
    lines = ["clock tick 2", f"input mask {zero}", f"input basis {zero}",
             f"dff q q tick init {zero}", "gate hidden AND q mask",
             "gate visible XOR hidden basis", "probe visible"]
    for t, mask in enumerate(masks):
        lines.extend([f"at {t} mask {mask}", f"at {t} basis {rng.randrange(1 << width):0{width}b}"])
    return "\n".join(lines) + "\n", [f"q[{i}]" for i in range(width)]


class MinimumSamples(unittest.TestCase):
    def invoke(self, net, command, *args, code=0):
        p = subprocess.run([EXE, command, "-", *args], input=net,
                           text=True, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, code, f"{command} {args}\n{p.stderr}\n{net}")
        return p.stdout

    def schedule(self, net, args, status):
        return self.invoke(net, "campaign", *args, "--minimum-samples", code=status)

    def experiment(self, net, bits, times, end, deadlines, signals=None):
        opts = ["--until", str(end)]
        if signals:
            opts.extend(["--signals", signals])
        header, clean = dense(self.invoke(net, "run", *opts), end)
        start, finish, *stride = map(int, times.split(":"))
        trials = []
        for t in range(start, finish + 1, stride[0] if stride else 1):
            for bit in bits:
                text = self.invoke(net, "run", *opts, "--flip", f"{t}:{bit}")
                _, altered = dense(text, end)
                known = {i for i in range(t, end + 1) if any(
                    a + b in ("01", "10") for a, b in zip("".join(clean[i]), "".join(altered[i])))}
                trials.append((t, known))

        sizes = []
        for deadline in deadlines:
            args = ["--times", times, *opts]
            if deadline is not None:
                args += ["--detect-within", str(deadline)]
            eligible = [{t for t in changes if deadline is None or t <= injection + deadline}
                        for injection, changes in trials]
            status = int(deadline is not None and not all(eligible))
            optimum = minimum(eligible, end)
            sizes.append(len(optimum))
            text = self.schedule(net, args, status)
            rows = list(csv.reader(io.StringIO(text), strict=True))
            self.assertEqual(rows[0], header)
            chosen = [int(row[0]) for row in rows[1:]]
            self.assertEqual(chosen, sorted(set(chosen)))
            self.assertEqual(len(chosen), len(optimum), f"one optimum is {optimum}, got {chosen}")
            for t, row in zip(chosen, rows[1:]):
                self.assertTrue(0 <= t <= end)
                self.assertEqual(row, [str(t), *clean[t]])
            for (injection, _), valid in zip(trials, eligible):
                if valid:
                    self.assertFalse(valid.isdisjoint(chosen), f"missed injection {injection} at {valid}")
            if chosen:
                with tempfile.TemporaryDirectory(prefix="edgeweave samples ") as tmp:
                    path = Path(tmp) / "clean observations.csv"
                    path.write_text(text, encoding="ascii")
                    self.invoke(net, "run", "--vectors", path, "--until", str(end), "--quiet")
        return sizes

    def test_recurring_windows_and_greedy_trap(self):
        # At 0 the largest set covers eight lanes. Then t=2 adds three
        # and t=3 adds one. None of those three rows is redundant, but
        # the two smaller sets at 5 and 6 jointly cover all twelve.
        sets = [{0, 1, 2, 3, 6, 7, 8, 9}, set(), {4, 5, 10}, {0, 11},
                set(), set(range(6)), set(range(6, 12))]
        masks = ["".join("1" if i in group else "0" for i in reversed(range(12))) for group in sets]
        masks[1] = "x" * 12  # Literal differences here give no known detections.
        net, bits = masked(12, masks, 1)
        self.assertEqual(self.experiment(net, bits, "0:0", 6, [None, 0, 2, 3, 6]), [2, 1, 2, 3, 2])

    def test_sparse_campaigns_with_packed_selections(self):
        for seed in (14, 51):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                masks = ["".join(rng.choices("00011x", k=4)) for _ in range(11)]
                net, bits = masked(4, masks, seed)
                self.experiment(net, bits, "1:7:3", 10, [None, 2],
                                signals="visible[1:0],visible[3:2]")

    def test_delays_and_reconvergence(self):
        net = """clock tick 2/3 first 1
input data 0
input load 1
dff q data tick init 0 enable load after 2
dff r q tick init 1 edge falling
gate mixed XOR q r
gate delayed BUF mixed after 3/1 transport
at 1 data 1
at 4 load 0
at 8 load 1
at 10 data 0
probe mixed
"""
        self.experiment(net, ["q", "r"], "0:12:4", 12, [None, 1, 4], signals="delayed,mixed,r")

    def test_held_level_and_zero_latency(self):
        net = "clock tick 2\ndff q q tick init 0\nprobe q\n"
        # A sample at 4 can detect both t=1 and t=4 with a deadline of 3.
        sizes = self.experiment(net, ["q"], "1:7:3", 8, [None, 3, 2, 0])
        self.assertEqual(sizes, [1, 2, 3, 3])

    def test_unknown_only_differences(self):
        net = "clock clk 3\nconst unk x\ndff q q clk init 0\ngate hidden AND unk q\nprobe hidden\n"
        self.assertEqual(self.experiment(net, ["q"], "0:2", 6, [None, 6]), [0, 0])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/min_samples_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
