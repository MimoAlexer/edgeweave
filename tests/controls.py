"""Black-box edge, enable and synchronous-reset tests using sampled histories."""

from collections import namedtuple
import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


def choose(old, data, enable, reset, preset):
    """Enumerate all possible control decisions, then keep agreeing bits."""
    choices = {"0": [False], "1": [True], "x": [False, True]}
    words = [preset if clear else data if load else old
             for clear, load in itertools.product(choices[reset], choices[enable])]
    return "".join(bits[0] if len(set(bits)) == 1 else "x" for bits in zip(*words))


Register = namedtuple("Register", "q data clock init edge enable reset preset delay")


def fixture(seed):
    rng = random.Random(seed)
    registers = [
        Register("a", "data", "tick", "0101", "rising", "ctrl[2]", "ctrl[1]", "1x01", 9),
        Register("b", "a", "tick", "0100", "falling", "allow", "ctrl[0]", "1100", 0),
        Register("c", "data", "ctrl[3]", "1x01", "falling", "ctrl[2]", "ctrl[1]", "1001", 5),
        Register("d", "b", "ctrl[3]", "0010", "rising", "ctrl[2]", "ctrl[0]", "0111", 0),
        Register("e", "c", "tick", "1001", "rising", "d[0]", "ctrl[1]", "1010", 0),
        Register("f", "e", "tick", "1101", "rising", "ctrl[2]", "ctrl[1]", "0110", 0),
    ]
    lines = ["clock tick 2", "input ctrl[3:0] 0000", "input data[3:0] 0000",
             "gate allow AND ctrl[2] ctrl[0]"]
    for r in registers:
        clauses = [f"edge {r.edge}", f"enable {r.enable}",
                   f"reset {r.reset} {r.preset}", f"after {r.delay}"]
        rng.shuffle(clauses)
        lines.append(f"dff {r.q}[3:0] {r.data} {r.clock} init {r.init} " + " ".join(clauses))
    rng.shuffle(lines)
    names = ["tick", "ctrl", "data", *(r.q for r in registers)]
    lines.extend(["probe " + " ".join(names), "until 128"])
    rows = [["time_ns", "tick", *(n + "[3:0]" for n in names[1:])]]

    # Record the latest sampled word at every nanosecond, even between edges.
    # A delayed output is a lookback into that history, independent of the
    # visible value at the time of an earlier disabled sample.
    history = {r.q: [] for r in registers}

    def at(r, t):
        return r.init if t < 0 else history[r.q][t]

    previous = {}
    for t in range(129):
        ctrl = "".join(rng.choices("0011x", k=4))
        data = "".join(rng.choices("0011x", k=4))
        lines.extend((f"at {t} ctrl {ctrl}", f"at {t} data {data}"))
        state = {r.q: at(r, t - max(1, r.delay)) for r in registers}
        state.update({f"ctrl[{i}]": bit for i, bit in enumerate(reversed(ctrl))})
        state.update(tick=str(t // 2 % 2), data=data)
        state["allow"] = "0" if "0" in (ctrl[1], ctrl[3]) else "1" if ctrl[1] == ctrl[3] == "1" else "x"
        state["d[0]"] = state["d"][-1]
        for r in registers:
            value = at(r, t - 1)
            edge = "01" if r.edge == "rising" else "10"
            if t and previous[r.clock] + state[r.clock] == edge:
                value = choose(value, state[r.data], state[r.enable], state[r.reset], r.preset)
            history[r.q].append(value)
        observed = [state["tick"], ctrl, data, *(at(r, t - r.delay) for r in registers)]
        if t == 0 or rows[-1][1:] != observed:
            rows.append([str(t), *observed])
        previous = state
    return "\n".join(lines) + "\n", rows


class Controls(unittest.TestCase):
    def verify(self, net, expected):
        result = subprocess.run([EXE, "run", "-"], input=net, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
        for i, (actual, want) in enumerate(itertools.zip_longest(rows, expected)):
            self.assertEqual(actual, want, f"CSV row {i}")

    def test_all_ternary_decisions_and_clause_orders(self):
        lines = ["clock tick 1", "input n0 0", "input n1 1", "input nx x"]
        names, initial, captured = [], [], []
        orders = itertools.cycle(itertools.permutations(range(4)))
        for i, (old, data, en, reset, preset) in enumerate(itertools.product("01x", repeat=5)):
            name = f"q{i}"
            clauses = ["edge rising", f"enable n{en}", f"reset n{reset} {preset}", "after 0"]
            options = " ".join(clauses[j] for j in next(orders))
            lines.append(f"dff {name} n{data} tick init {old} {options}")
            names.append(name)
            initial.append(old)
            captured.append(choose(old, data, en, reset, preset))
        lines.extend(["probe " + " ".join(names), "until 1"])
        self.verify("\n".join(lines), [["time_ns", *names], ["0", *initial], ["1", *captured]])

    def test_disabled_holds_the_last_sample_before_it_is_visible(self):
        # The first 1 is pending while disabled at t=3. Reset at t=5 wins
        # despite disable. At t=7 the newest sampled 0 is still in flight.
        self.verify("""clock tick 1
input d 1
input en 1
input clear 0
dff q d tick init 0 enable en reset clear 0 after 6
at 2 en 0
at 4 clear 1
at 6 clear 0
at 8 en 1
probe q
until 16
""", [["time_ns", "q"], ["0", "0"], ["7", "1"], ["11", "0"], ["15", "1"]])

    def test_no_initial_or_uncertain_edges(self):
        self.verify("""input clk 1
input data 1
input reset 0
input en 1
dff falling_q data clk init 0 edge falling
dff rising_q data clk init 0 enable en
dff sync data clk init 0 reset reset 0 edge falling
at 0 clk 0
at 1 clk x
at 2 clk 0
at 3 clk 1
at 4 clk x
at 4 data 0
at 5 clk 1
at 6 data 1
at 6 clk 0
at 7 reset 1
at 8 clk 1
at 9 clk 0
probe falling_q rising_q sync
until 9
""", [["time_ns", "falling_q", "rising_q", "sync"],
      ["0", "0", "0", "0"], ["3", "0", "1", "0"],
      ["6", "1", "1", "1"], ["9", "1", "1", "0"]])

    def test_random_packed_registers(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                self.verify(*fixture(seed))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/controls.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
