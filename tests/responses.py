"""Dense per-nanosecond reference tests for triggered response assertions."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import unittest


def decisions(samples, kind, trigger, lo, hi, target, pattern):
    results = []
    for t in range(1, len(samples)):
        before, after = samples[t - 1][trigger], samples[t][trigger]
        fires = {"rising": before + after == "01", "falling": before + after == "10",
                 "change": before != after}
        if fires[kind]:
            # Slicing clips at the horizon. An empty slice cannot satisfy a
            # request. Multiple requests can use the very same target sample.
            values = [row[target] for row in samples[t + lo:t + hi + 1]]
            results.append(any(all(p == "?" or p == bit for p, bit in zip(pattern, value))
                               for value in values))
    return results or [False]


def fixture(seed):
    rng = random.Random(seed)
    end = 72
    lines = ["clock tick 2", "input ctrl[2:0] 000", "input data[2:0] 000",
             "dff q[2:0] data tick init 101", "gate target MUX ctrl[0] data q",
             "gate trig XOR ctrl[2] q[2]", "probe tick ctrl data q target trig", f"until {end}"]
    drives = {}
    for pin in ("ctrl", "data"):
        times = {0, 2, 18, end, *rng.sample(range(1, end), 18)}
        updates = {t: "".join(rng.choices("0011x", k=3)) for t in sorted(times)}
        lines += [f"at {t} {pin} {word}" for t, word in reversed(list(updates.items()))]
        drives[pin] = [updates[max(s for s in times if s <= t)] for t in range(end + 1)]

    samples = []
    trace = [["time_ns", "tick", "ctrl[2:0]", "data[2:0]", "q[2:0]", "target[2:0]", "trig"]]
    for t in range(end + 1):
        tick = str((t // 2) % 2)
        ctrl, data = drives["ctrl"][t], drives["data"][t]
        q = "101" if t < 2 else drives["data"][2 + 4 * ((t - 2) // 4)]
        common = "".join(a if a == b else "x" for a, b in zip(data, q))
        target = {"0": data, "1": q, "x": common}[ctrl[-1]]
        trig = "x" if "x" in ctrl[0] + q[0] else str(int(ctrl[0] != q[0]))
        samples.append({"tick": tick, "ctrl": ctrl, "data": data, "q": q, "trig": trig,
                        "target": target, "target[2:1]": target[:2], "target[1]": target[1],
                        "ctrl[2]": ctrl[0], "data[0]": data[-1], "q[2]": q[0]})
        state = [tick, ctrl, data, q, target, trig]
        if not t or state != trace[-1][1:]:
            trace.append([str(t), *state])

    rules = []
    for i in range(36):
        kind = ("rising", "falling", "change")[i % 3]
        trigger = rng.choice(["tick", "trig", "ctrl[2]", "data[0]", "q[2]", "target[1]"])
        target = rng.choice(list(samples[0]))
        lo = rng.randrange(7)
        hi = lo + rng.randrange(19)
        if i % 4 == 0:
            hi = lo
        elif i % 4 == 1:
            lo = 0
        pattern = "".join(rng.choices("01x?", k=len(samples[0][target])))
        args = (kind, trigger, lo, hi, target, pattern)
        rules.append(("respond " + " ".join(map(str, args)), decisions(samples, *args)))
    rules.append(("respond rising tick 0 0 tick 1", [True] * 18))
    return lines, rules, trace


class Responses(unittest.TestCase):
    def verify(self, net, checks, failures, trace=None):
        result = subprocess.run([EXE, "run", "-", "--stats"], input=net, text=True,
                                capture_output=True, timeout=12)
        self.assertEqual(result.returncode, int(failures != 0), result.stderr)
        self.assertRegex(result.stderr, rf"\bchecks={checks}\b")
        self.assertRegex(result.stderr, rf"\bfailures={failures}\b")
        if trace is not None:
            self.assertEqual(list(csv.reader(io.StringIO(result.stdout), strict=True)), trace)

    def test_random_dense_responses(self):
        for seed in range(12):
            lines, rules, trace = fixture(seed)
            for passing_only in [True, False]:
                with self.subTest(seed=seed, passing_only=passing_only):
                    selected = [(line, outcomes) for line, outcomes in rules
                                if not passing_only or all(outcomes)]
                    outcomes = [ok for _, results in selected for ok in results]
                    net = "\n".join(lines + [line for line, _ in selected])
                    self.verify(net, len(outcomes), outcomes.count(False), trace)

    def test_one_reply_can_satisfy_three_requests(self):
        net = """input req 0
input reply 0
at 2 req 1
at 3 req 0
at 4 req 1
at 5 req 0
at 6 req 1
at 10 reply 1
respond rising req 2 8 reply 1
until 10
"""
        self.verify(net, 3, 0)
        # The first deadline is 9. The other two are clipped to t=10.
        self.verify(net.replace("2 8", "0 7"), 3, 1)
        # Two windows have not even opened before simulation ends.
        self.verify(net.replace("2 8", "7 20"), 3, 2)

    def test_held_values_and_opening_boundary(self):
        net = """input req 0
input answer[2:0] 1x0
at 1 req 1
at 8 answer 010
respond rising req 3 3 answer ?x0
respond rising req 7 9 answer 010
respond rising req 10 15 answer[1:0] 10
until 14
"""
        self.verify(net, 3, 0)
        self.verify(net + "respond rising req 7 10 answer 1x0\n", 4, 1)

    def test_unknown_edges_initialization_and_no_trigger(self):
        net = """input trig 1
input idle 0
at 0 trig 0
at 0 idle 1
at 1 trig x
at 2 trig 1
at 3 trig x
at 4 trig 0
at 5 trig 1
at 6 trig 0
at 7 trig x
at 8 trig x
respond rising trig 0 0 trig 1
respond falling trig 0 0 trig 0
until 8
"""
        self.verify(net, 2, 0)
        self.verify(net + "respond change trig 0 0 trig x\n", 9, 4)
        self.verify(net + "respond rising idle 0 1 trig ?\n", 3, 1)

    def test_transient_does_not_trigger(self):
        net = """clock clk 5
input d 0
dff q d clk init 0
gate diff XOR d q
at 5 d 1
at 15 d 0
respond rising d 0 0 q 1
respond falling q 0 0 diff 0
always 0 20 diff 0
expect 15 q 0
until 20
"""
        self.verify(net, 4, 0)
        # The unobservable XOR transient must not make this check pass.
        self.verify(net + "respond change diff 0 2 q ?\n", 5, 1)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/responses.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
