"""Check switching activity from full per-timestamp primitive histories."""

from collections import Counter, defaultdict
import csv
from functools import lru_cache
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


HEADER = "group,bits,pins,rises,falls,to_x,from_x,toggles,pin_toggles,unknown_bits".split(",")
LOGIC = {
    "BUF": lambda a: a, "NOT": lambda a: not a,
    "AND": lambda a, b: a and b, "OR": lambda a, b: a or b,
    "NAND": lambda a, b: not (a and b), "NOR": lambda a, b: not (a or b),
    "XOR": lambda a, b: a != b, "XNOR": lambda a, b: a == b,
    "MUX": lambda s, a, b: b if s else a,
}


@lru_cache(None)
def evaluate(op, *pins):
    choices = [(0, 1) if p == "x" else (int(p),) for p in pins]
    values = {int(LOGIC[op](*v)) for v in itertools.product(*choices)}
    return str(values.pop()) if len(values) == 1 else "x"


def fixture(seed):
    rng = random.Random(5800 + seed)
    end = 47 + seed
    inputs = {"a": "0", "b": "x", "en": "1", "rst": "0", "ext": "0"}
    constants = {"off": "0", "maybe": "x"}
    clocks = {"fast": (2, 3, 2), "slow": (4, 2, 5 + seed % 3)}
    # Register, data, clock, active edge, initial, enable, reset, preset, delay.
    flops = [
        ("q", "a", "fast", "01", "0", None, None, None, 0),
        ("late", "b", "fast", "01", "1", None, None, None, 5),
        ("watch", "pulse", "fast", "01", "0", "pulse", "pulse", "0", 0),
        ("held", "g5", "slow", "10", "x", "en", "rst", "1", 0),
        ("side", "g8", "ext", "01", "1", "en", "rst", "0", 0),
    ]
    kinds = {**dict.fromkeys(inputs, "INPUT"), **dict.fromkeys(constants, "CONST"),
             **dict.fromkeys(clocks, "CLOCK"), **dict.fromkeys((f[0] for f in flops), "DFF")}
    gates = [("pulse", "XOR", ["a", "q"]), ("hidden", "MUX", ["pulse", "off", "maybe"]),
             ("twice", "OR", ["pulse", "pulse"])]
    names = list(kinds) + [g[0] for g in gates]
    ops = list(LOGIC)
    rng.shuffle(ops)
    for i, op in enumerate(ops):
        pins = rng.choices(names, k=LOGIC[op].__code__.co_argcount)
        if i % 2:
            pins[0] = names[-1]
        name = f"g{i}"
        gates.append((name, op, pins))
        names.append(name)
    kinds.update({name: op for name, op, _ in gates})

    loads = Counter()
    lines = [f"input {n} {v}" for n, v in inputs.items()]
    lines += [f"const {n} {v}" for n, v in constants.items()]
    lines += [f"clock {n} {lo}/{hi} first {t}" for n, (lo, hi, t) in clocks.items()]
    for name, op, pins in gates:
        loads.update(pins)
        lines.append(f"gate {name} {op} {' '.join(pins)}")
    for q, d, clk, edge, init, en, rst, preset, delay in flops:
        loads.update(n for n in (d, clk, en, rst) if n is not None)
        line = f"dff {q} {d} {clk} init {init}" + (" edge falling" if edge == "10" else "")
        if en:
            line += f" enable {en} reset {rst} {preset}"
        lines.append(line + (f" after {delay}" if delay else ""))
    rng.shuffle(lines)
    lines += ["probe a pulse q", f"until {end}"]

    def settle():
        frame = state.copy()
        for name, op, pins in gates:
            frame[name] = evaluate(op, *(frame[p] for p in pins))
        return frame

    state = {**inputs, **constants, **{f[0]: f[4] for f in flops}}
    frames, arrivals = [], defaultdict(dict)
    for t in range(end + 1):
        if t:
            for n in inputs:
                if n == "a" and t in (2, 7):
                    state[n] = "1" if t == 2 else "0"
                elif rng.random() < (0.7 if n == "ext" else 0.35):
                    state[n] = rng.choice("0011x")
                else:
                    continue
                lines.append(f"at {t} {n} {state[n]}")
        for n, (lo, hi, first) in clocks.items():
            state[n] = str(int(t >= first and (t - first) % (lo + hi) < hi))
        state.update(arrivals[t])
        before = settle()
        for q, d, clk, edge, _, en, rst, preset, delay in flops:
            if t and frames[-1][1][clk] + before[clk] == edge:
                value = before[d]
                if en:
                    value = evaluate("MUX", before[en], before[q], value)
                    value = evaluate("MUX", before[rst], value, preset)
                if delay:
                    arrivals[t + delay][q] = value
                else:
                    state[q] = value
        frames.append((before, settle()))
    return "\n".join(lines) + "\n", kinds, loads, frames


def expected(kinds, loads, frames, start, end, both, group, selected):
    samples = [frames[start][1]]
    for before, after in frames[start + 1:end + 1]:
        # An extra identical sample when no storage commits cannot add
        # transitions or unknown bits.
        if both:
            samples.append(before)
        samples.append(after)
    totals = defaultdict(Counter)
    for name in selected:
        key = {"node": name, "kind": kinds[name], "total": "TOTAL"}[group]
        levels = [frame[name] for frame in samples]
        pairs = Counter(a + b for a, b in zip(levels, levels[1:]))
        toggles = pairs["01"] + pairs["10"]
        totals[key].update(bits=1, pins=loads[name], rises=pairs["01"], falls=pairs["10"],
                           to_x=pairs["0x"] + pairs["1x"], from_x=pairs["x0"] + pairs["x1"],
                           toggles=toggles, pin_toggles=toggles * loads[name],
                           unknown_bits=int("x" in levels))
    return [[key, *(str(counts[col]) for col in HEADER[1:])] for key, counts in totals.items()]


class Switching(unittest.TestCase):
    def verify(self, net, rows, *flags):
        p = subprocess.run([EXE, "switching", "-", *flags], input=net,
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0, f"{flags}\n{p.stderr}")
        actual = list(csv.reader(io.StringIO(p.stdout), strict=True))
        self.assertEqual(actual[0], HEADER)
        self.assertEqual(sorted(actual[1:]), sorted(rows))

    def test_repeated_loads_and_hidden_unknowns(self):
        net = """clock tick 2
input d 0
const off 0
const unk x
dff q d tick init 0
gate pulse XOR d q
gate hidden MUX pulse off unk
gate twice OR pulse pulse
dff watch pulse tick init 0 enable pulse reset pulse 0
at 2 d 1
at 6 d 0
probe pulse
until 8
"""
        # pulse has six loads: MUX select, both OR pins, D, EN and RESET.
        select = ("--signals", "pulse,hidden", "--group", "node")
        baseline = ["pulse,1,6,0,0,0,0,0,0,0".split(","), "hidden,1,0,0,0,0,0,0,0,0".split(",")]
        self.verify(net, baseline, *select)
        self.verify(net, baseline, *select, "--both-phases", "--from", "2", "--until", "2")
        self.verify(net, ["pulse,1,6,2,2,0,0,4,24,0".split(","),
                          "hidden,1,0,0,0,2,2,0,0,1".split(",")], *select, "--both-phases")
        self.verify(net, ["TOTAL,2,6,1,1,1,1,2,12,1".split(",")], "--group", "total",
                    "--signals", "pulse,hidden", "--both-phases", "--from", "2", "--until", "6")

    def test_random_primitive_circuits(self):
        for seed in range(8):
            net, kinds, loads, frames = fixture(seed)
            end = len(frames) - 1
            subset = ["a", "fast", "watch", "late", "hidden", "g3", "g8", "maybe"]
            gate_names = [name for name in kinds if kinds[name] in LOGIC]
            cases = [
                (0, end, False, "kind", list(kinds), []),
                (0, end, True, "node", list(kinds), ["--group", "node"]),
                (2, end - 1, False, "kind", gate_names, ["--group", "kind", "--gates"]),
                (seed, end - 4, True, "total", gate_names, ["--gates", "--group", "total"]),
                (4, 27, False, "node", subset, ["--group", "node", "--signals", ",".join(subset)]),
                (7, end, True, "kind", subset, ["--signals", ",".join(subset)]),
                (11, 11, True, "total", list(kinds), ["--group", "total"]),
            ]
            for start, stop, both, group, names, args in cases:
                if both:
                    args.append("--both-phases")
                if start:
                    args.extend(["--from", str(start)])
                if stop != end:
                    args.extend(["--until", str(stop)])
                with self.subTest(seed=seed, options=args):
                    self.verify(net, expected(kinds, loads, frames, start, stop, both, group, names),
                                *args)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/switching_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
