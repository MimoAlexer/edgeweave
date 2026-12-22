"""Differential timed state flips using dense hidden and visible sample histories."""

from collections import namedtuple
import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import unittest


PINS = ("q[2]", "q[1]", "q[0]", "r[1]", "r[0]", "flag")
INITIAL = ("1x0", "x1", "0")
Scenario = namedtuple("Scenario", "net drives flips low high first delays")


def xor(a, b):
    return "".join("x" if "x" in (x, y) else str(int(x != y)) for x, y in zip(a, b))


def mux(select, low, high):
    if select == "x":
        return "".join(a if a == b else "x" for a, b in zip(low, high))
    return high if select == "1" else low


def fixture(seed):
    rng = random.Random(6300 + seed)
    low, high = rng.sample(range(1, 6), 2)
    period = low + high
    first = rng.randint(2, 6)
    delays = (0, 1, high, period, period + 1, 2 * period + 3)
    delays = tuple(delays[(seed + i) % len(delays)] for i in (0, 2, 5))
    end = first + 9 * period
    lines = [f"clock tick {low}/{high} first {first}", "input data 000", "input en 0", "input rst 0",
             "gate joined CAT r flag", "gate next_q XOR joined data",
             "gate next_r XOR q[2:1] data[1:0]", "gate diff XOR joined q",
             f"dff q next_q tick init 1x0 enable en reset rst 011 after {delays[0]}",
             f"dff r next_r tick init x1 enable en reset rst 10 after {delays[1]}",
             f"dff flag q[0] tick init 0 edge falling after {delays[2]}",
             "probe tick q r flag diff", f"until {end}"]
    drives, flips = [], {}
    for t in range(end + 1):
        data = "".join(rng.choices("000111x", k=3))
        en, rst = rng.choice("00111x"), rng.choice("000001x")
        if t == first:
            en, rst = "0", "0"
        elif t == first + period:
            en, rst = "x", "1"
        elif t == first + 2 * period:
            en, rst = "1", "0"
        drives.append((data, en, rst))
        lines.extend([f"at {t} data {data}", f"at {t} en {en}", f"at {t} rst {rst}"])
        if t in (0, 1, first, first + high, first + period, first + 2 * period, end) or rng.random() < 0.18:
            flips[t] = format(rng.randrange(1, 64), "06b")
    flips[0] = "111111"
    flips[first] = "101100"
    flips[first + period] = "010111"
    return Scenario("\n".join(lines) + "\n", drives, flips, low, high, first, delays)


def reference(case, masks):
    history = []
    rows = [["time_ns", "tick", "q[2:0]", "r[1:0]", "flag", "diff[2:0]"]]
    flips = unknown = 0
    prior = None

    def visible(t, before):
        # Reads at the edge include older arrivals due now. For zero latency
        # the current sample is available only on the post-commit side.
        words = []
        for i, latency in enumerate(case.delays):
            index = t - (1 if before and latency == 0 else latency)
            words.append(history[index][i] if index >= 0 else INITIAL[i])
        return words

    for t, (data, en, rst) in enumerate(case.drives):
        offset = (t - case.first) % (case.low + case.high)
        clock = str(int(t >= case.first and offset < case.high))
        q, r, flag = visible(t, True)
        new_q, new_r, new_flag = history[-1] if history else INITIAL
        if t >= case.first and offset == 0:
            new_q = mux(rst, mux(en, new_q, xor(r + flag, data)), "011")
            new_r = mux(rst, mux(en, new_r, xor(q[:2], data[1:])), "10")
        if t >= case.first and offset == case.high:
            new_flag = q[-1]
        candidate = new_q + new_r + new_flag
        mask = masks.get(t, "000000")
        flips += mask.count("1")
        unknown += sum(b == "x" and selected == "1" for b, selected in zip(candidate, mask))
        stored = xor(candidate, mask)
        history.append((stored[:3], stored[3:5], stored[5]))
        q, r, flag = visible(t, False)
        levels = [clock, q, r, flag, xor(r + flag, q)]
        if levels != prior:
            rows.append([str(t), *levels])
            prior = levels
    return rows, flips, unknown


def arguments(masks, named):
    flags = []
    for t in sorted(masks, reverse=named):
        mask = masks[t]
        if named:
            mask = "+".join(pin for pin, bit in zip(PINS, mask) if bit == "1")
        flags += ["--flip", f"{t}:{mask}"]
    return flags


class Flips(unittest.TestCase):
    def check(self, net, flags, rows, flips, unknown):
        p = subprocess.run([EXE, "run", "-", "--stats", *flags], input=net,
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0, f"{flags}\n{p.stderr}")
        self.assertEqual(list(csv.reader(io.StringIO(p.stdout), strict=True)), rows)
        if flags:
            self.assertRegex(p.stderr, rf"\bflips={flips}\b")
            self.assertRegex(p.stderr, rf"\bunknown_flips={unknown}\b")

    def test_transport_hold_reset_and_colliding_writes(self):
        net = """clock clk 2
input d 1
input en 1
input rst 0
dff q d clk init 0 enable en reset rst 0 after 7
at 6 en 0
at 10 rst 1
at 14 rst 0
at 18 en 1
probe q
until 26
"""
        # Each listed injection changes the final internal bit. The rising
        # edges at 6 and 14 hold the hidden sample, not the visible pin.
        times = [0, 2, 3, 6, 10, 11, 14, 18]
        flags = [arg for t in times for arg in ("--flip", f"{t}:1")]
        rows = [["time_ns", "q"], ["0", "0"]]
        rows.extend([str(t + 7), str(1 - i % 2)] for i, t in enumerate(times))
        self.check(net, flags, rows, 8, 0)

    def test_unknowns_are_counted_after_sampling(self):
        net = """clock clk 2
input d x
dff q d clk init 0 after 2
at 6 d 0
probe q
until 11
"""
        # At 2 the pin is 0 but the new sample is x. At 6 the reverse holds.
        flags = [arg for t in (2, 5, 6, 8) for arg in ("--flip", f"{t}:q")]
        rows = [["time_ns", "q"], ["0", "0"], ["4", "x"], ["8", "1"], ["10", "0"]]
        self.check(net, flags, rows, 4, 2)

    def test_feedback_and_packed_state_order(self):
        for seed in range(16):
            case = fixture(seed)
            with self.subTest(seed=seed, mode="baseline"):
                self.check(case.net, [], *reference(case, {}))
            expected = reference(case, case.flips)
            for named in (False, True):
                with self.subTest(seed=seed, named=named):
                    self.check(case.net, arguments(case.flips, named), *expected)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/flip_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
