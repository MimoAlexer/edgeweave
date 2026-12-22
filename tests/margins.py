"""Black-box margin measurements from complete two-phase pin histories."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import unittest


HEADER = ("register,clock,edge,pin,signal,samples,unknown_samples,"
          "setup_min_ns,setup_edge_ns,setup_change_ns,setup_violations,setup_incomplete,"
          "hold_min_ns,hold_edge_ns,hold_change_ns,hold_violations,hold_incomplete,status").split(",")


def measure(history, captures, threshold, setup):
    # Sample indices are even (after external updates) or odd (after Q commits).
    # Search the full history separately for each capture, including overlapping
    # windows that can see the same transition.
    transitions = [i for i in range(2, len(history)) if history[i - 1] != history[i]]
    candidates = []
    incomplete = 0
    end = len(history) // 2 - 1
    for sample in captures:
        edge = sample // 2
        nearby = [i // 2 for i in transitions if (i <= sample) == setup]
        if nearby:
            change = nearby[-1] if setup else nearby[0]
            candidates.append((abs(change - edge), edge, change))
        elif (edge if setup else end - edge) < threshold:
            incomplete += 1
    violations = sum(gap < threshold for gap, _, _ in candidates)
    return [*min(candidates, default=("", "", "")), violations, incomplete]


def rows(frames, registers, names, setup, hold, allow=False, reject=False):
    for name in names:
        for q, clock, edge, pins in registers[name]:
            transition = "01" if edge == "rising" else "10"
            captures = [i for i in range(2, len(frames), 2)
                        if frames[i - 1][clock] + frames[i][clock] == transition]
            for pin, signal in pins:
                history = [frame[signal] for frame in frames]
                unknowns = sum(history[i] == "x" for i in captures)
                left = measure(history, captures, setup, True)
                right = measure(history, captures, hold, False)
                failed = (not captures or left[3] or right[3] or
                          (not allow and (left[4] or right[4])) or (reject and unknowns))
                yield list(map(str, [q, clock, edge, pin, signal, len(captures), unknowns,
                                     *left, *right, "fail" if failed else "pass"]))


def mux(select, a, b):
    return a if select == "0" or a == b else b if select == "1" else "x"


def xor(a, b):
    return "x" if "x" in (a, b) else str(int(a != b))


def fixture(seed):
    rng = random.Random(7011 + seed)
    half = 2 + seed % 3
    delay = (1, half, 2 * half, 3 * half + 1)[seed % 4]
    end = 53 + seed
    lines = [f"clock clk {half}", "input pulse 0", "input din[1:0] 11", "input en 1",
             "input rst 0", "dff stage din clk init 00", "gate mix XOR din stage",
             "dff sink mix pulse init 10 enable en reset rst 01",
             f"dff late din clk init 11 after {delay}",
             "dff capture late[0] pulse init 0 edge falling enable stage[0] reset mix[1] 0",
             "dff follow sink[0] clk init 0 edge falling",
             "gate recur XOR back din[0]", "dff back recur clk init 0"]
    registers = {
        "capture": [("capture", "pulse", "falling",
                     [("D", "late[0]"), ("EN", "stage[0]"), ("RESET", "mix[1]")])],
        "follow": [("follow", "clk", "falling", [("D", "sink[0]")])],
        "back": [("back", "clk", "rising", [("D", "recur")])],
        "sink": [(f"sink[{i}]", "pulse", "rising",
                  [("D", f"mix[{i}]"), ("EN", "en"), ("RESET", "rst")]) for i in (1, 0)],
    }
    for word in ("late", "stage"):
        registers[word] = [(f"{word}[{i}]", "clk", "rising", [("D", f"din[{i}]")])
                           for i in (1, 0)]

    stage, sink, back = "00", "10", "0"
    pulse, din, en, rst = "0", "00", "1", "0"
    frames, inputs = [], []
    for t in range(end + 1):
        previous = pulse
        if t == half:
            pulse, din, en = "1", "11", "0"
        elif t == half + 1:
            pulse = "0"
        elif t == half + 2:
            pulse, din, en = "1", "00", "1"
        elif t > half + 2:
            pulse = rng.choice("0011x")
            din = rng.choice(["00", "11", "10", "01", "x0", "1x", din])
            en, rst = rng.choice("0011x"), rng.choice("00001x")
        inputs.append(din)
        for name, value in (("pulse", pulse), ("din", din), ("en", en), ("rst", rst)):
            lines.append(f"at {t} {name} {value}")
        # Transport output comes from the last rising edge at least delay ns ago.
        sampled = range(half, t - delay + 1, 2 * half)
        late = inputs[sampled[-1]] if sampled else "11"

        def view():
            frame = {"clk": str(t // half % 2), "pulse": pulse, "en": en, "rst": rst,
                     "recur": xor(back, din[1]), "back": back}
            mix = "".join(map(xor, din, stage))
            for key, word in (("stage", stage), ("mix", mix), ("din", din),
                              ("late", late), ("sink", sink)):
                frame[key + "[1]"], frame[key + "[0]"] = word
            return frame

        before = view()
        if previous + pulse == "01":
            sink = "".join(mux(rst, mux(en, old, before[f"mix[{i}]"]), reset)
                           for i, old, reset in zip((1, 0), sink, "01"))
        if t % (2 * half) == half:
            stage, back = din, before["recur"]
        frames.extend((before, view()))
    lines.append(f"until {end}")
    return "\n".join(lines) + "\n", frames, registers


class Margins(unittest.TestCase):
    def verify(self, net, expected, names, setup, hold, allow=False, reject=False):
        cmd = [EXE, "margins", "-", "--setup", str(setup), "--hold", str(hold),
               "--signals", ",".join(names), "--stats"]
        if allow:
            cmd.append("--allow-incomplete")
        if reject:
            cmd.append("--reject-x")
        result = subprocess.run(cmd, input=net, capture_output=True, text=True, timeout=10)
        code = int(any(row[-1] == "fail" for row in expected))
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertTrue(result.stderr.strip())
        actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
        self.assertEqual(actual, [HEADER, *expected])

    def test_two_changes_at_one_time(self):
        net = """clock c 2
input a 0
dff launch a c init 0
gate feed XOR a launch
dff sink feed c init 0
at 2 a 1
at 6 a 0
until 7
"""
        # At 2 and 6, feed pulses before returning to its original level. The
        # gap of 4 from the first launch edge to the second drive is legal.
        expected = [
            "sink,c,rising,D,feed,2,0,0,2,2,2,0,0,2,2,2,0,fail".split(","),
            "launch,c,rising,D,a,2,0,0,2,2,2,0,4,2,6,0,1,fail".split(","),
        ]
        self.verify(net, expected, ["sink", "launch"], 1, 4)

    def test_exact_thresholds_and_earliest_ties(self):
        net = """clock c 5
input bit 0
dff up bit c init 0
dff down bit c init 0 edge falling
at 3 bit 1
at 7 bit 0
at 13 bit 1
at 17 bit 0
at 23 bit 1
at 27 bit 0
until 28
"""
        # Rising edges are bracketed by 2 ns gaps, falling edges by 3 ns.
        for setup, hold in ((2, 2), (2, 3), (3, 2), (3, 3), (4, 2), (2, 4)):
            with self.subTest(setup=setup, hold=hold):
                expected = []
                for q, edge, gap, first, count in (("up", "rising", 2, 5, 3),
                                                   ("down", "falling", 3, 10, 2)):
                    left = count if setup > gap else 0
                    right = count if hold > gap else 0
                    expected.append(list(map(str, [q, "c", edge, "D", "bit", count, 0,
                                                   gap, first, first - gap, left, 0,
                                                   gap, first, first + gap, right, 0,
                                                   "fail" if left or right else "pass"])))
                self.verify(net, expected, ["up", "down"], setup, hold)

    def test_stable_unknown_and_inactive(self):
        net = """clock c 3
input fixed x
input frozen 0
dff sample fixed c init 0
dff idle fixed frozen init 1
until 15
"""
        for allow, reject in ((False, False), (True, False), (True, True)):
            status = "pass" if allow and not reject else "fail"
            row = f"sample,c,rising,D,fixed,3,3,,,,0,1,,,,0,1,{status}".split(",")
            self.verify(net, [row], ["sample"], 4, 1, allow, reject)
        idle = "idle,frozen,rising,D,fixed,0,0,,,,0,0,,,,0,0,fail".split(",")
        self.verify(net, [idle], ["idle"], 1, 1, allow=True)

    def test_overlapping_captures_and_feedback(self):
        for seed in range(12):
            net, frames, registers = fixture(seed)
            names = list(registers)
            random.Random(seed).shuffle(names)
            for allow in (False, True):
                with self.subTest(seed=seed, allow=allow):
                    options = (1 + seed % 7, 1 + (seed * 3) % 8, allow, seed % 2 == 0)
                    expected = list(rows(frames, registers, names, *options))
                    self.verify(net, expected, names, *options)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/margins.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
