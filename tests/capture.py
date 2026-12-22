"""Compare capture CSV with dense, independently computed pre/post-edge frames."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import unittest


PHASES = ("prior", "sample", "settled")
PROBES = ("mix", "sink", "late", "en", "rst", "pulse", "tick", "back", "recur", "tail")
SLICES = ("sink[2:1]", "din[0]", "mix[2]", "mix[1:0]", "stage", "late", "tail", "recur", "tick")


def mux(select, a, b):
    return a if select == "0" or a == b else b if select == "1" else "x"


def xor(a, b):
    return "x" if "x" in (a, b) else str(int(a != b))


def fixture(seed):
    rng = random.Random(9460 + seed)
    half = 2 + seed % 3
    delay = (half, 2 * half, 2 * half + 1)[(seed // 2) % 3]
    end = 51 + seed
    net = [f"clock tick {half}", "input pulse 0", "input din 000", "input en 1", "input rst 0",
           "dff stage din tick init 000", "gate mix XOR din stage",
           "dff sink mix pulse init 010 enable en reset rst 101",
           "dff tail sink pulse init 001 edge falling", f"dff late din tick init 111 after {delay}",
           "gate recur XOR back din[1]", "dff back recur tick init 0", "probe " + " ".join(PROBES)]
    stage, sink, tail, back = "000", "010", "001", "0"
    pulse, din, en, rst = "0", "000", "1", "0"
    history, frames = [], []
    for t in range(end + 1):
        previous = pulse
        if t == half:
            pulse, din, en = "1", "111", "0"
        elif t == half + 1:
            pulse, en = "0", "1"
        elif t == half + 2:
            pulse, din, rst = "1", "100", "1"
        elif t > half + 2:
            pulse = rng.choice("0011x")
            din = rng.choice(["000", "101", "110", "01x", "x01", "1x0", din])
            en, rst = rng.choice("0011x"), rng.choice("000001x")
        history.append(din)
        for name, value in (("pulse", pulse), ("din", din), ("en", en), ("rst", rst)):
            net.append(f"at {t} {name} {value}")
        # Read the last input captured sufficiently far in the past.
        edges = range(half, t - delay + 1, 2 * half)
        late = history[edges[-1]] if edges else "111"

        def view():
            return {"tick": str(t // half % 2), "pulse": pulse, "din": din, "en": en, "rst": rst,
                    "stage": stage, "sink": sink, "tail": tail, "late": late, "back": back,
                    "mix": "".join(map(xor, din, stage)), "recur": xor(back, din[1])}

        sample = view()
        if previous + pulse == "01":
            sink = "".join(mux(rst, mux(en, q, d), r)
                           for q, d, r in zip(sink, sample["mix"], "101"))
        if previous + pulse == "10":
            tail = sample["sink"]
        if t % (2 * half) == half:
            stage, back = din, sample["recur"]
        frames.append((sample, view()))
    net.append(f"until {end}")
    return "\n".join(net) + "\n", frames, half


def read(frame, ref):
    if "[" not in ref:
        return frame[ref]
    name, indices = ref[:-1].split("[")
    bounds = list(map(int, indices.split(":")))
    return "".join(frame[name][-1 - i] for i in range(bounds[0], bounds[-1] - 1, -1))


def projection(frames, reg, signals, start, end, phase, only):
    keys = [s if "[" in s or len(frames[0][0][s]) == 1 else s + "[2:0]" for s in signals]
    table = [["time_ns", *(["@phase"] if phase == "all" else []), *keys]]
    name = reg.split("[")[0]
    clock = "pulse" if name in ("sink", "tail") else "tick"
    active = "10" if name == "tail" else "01"
    detected = False
    for t in range(max(1, start), end + 1):
        prior = frames[t - 1][1]
        sample, settled = frames[t]
        if prior[clock] + sample[clock] != active:
            continue
        values = [[read(frame, s) for s in signals] for frame in (prior, sample, settled)]
        # Flatten only for the per-lane comparison. CSV must preserve the words.
        hidden = any(a == c != b for a, b, c in zip(*map("".join, values)))
        detected |= hidden
        if only and not hidden:
            continue
        for label, cells in zip(PHASES, values):
            if phase == "all":
                table.append([str(t), label, *cells])
            elif phase == label:
                table.append([str(t), *cells])
    return table, detected


class Capture(unittest.TestCase):
    def verify(self, net, reg, table, status, *opts):
        result = subprocess.run([EXE, "capture", "-", "--register", reg, *opts, "--stats"],
                                input=net, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, f"{reg} {opts}\n{result.stderr}")
        self.assertTrue(result.stderr.strip())
        if "--quiet" in opts:
            self.assertEqual(result.stdout, "")
        else:
            self.assertEqual(list(csv.reader(io.StringIO(result.stdout), strict=True)), table)

    def test_per_lane_hidden_and_unknowns(self):
        net = """clock tick 2
input a 0
input tag 0
const low 0
const unknown x
dff q a tick init 0
gate glitch XOR a q
gate combo CAT glitch tag
gate fog MUX glitch low unknown
gate lift MUX glitch unknown low
at 2 a 1
at 2 tag 1
at 10 a 0
probe combo fog lift
until 10
"""
        all_rows = [
            ["time_ns", "@phase", "combo[1:0]", "fog", "lift"],
            ["2", "prior", "00", "0", "x"], ["2", "sample", "11", "x", "0"],
            ["2", "settled", "01", "0", "x"],
            ["6", "prior", "01", "0", "x"], ["6", "sample", "01", "0", "x"],
            ["6", "settled", "01", "0", "x"],
            ["10", "prior", "01", "0", "x"], ["10", "sample", "11", "x", "0"],
            ["10", "settled", "01", "0", "x"],
        ]
        self.verify(net, "q", all_rows, 0)
        self.verify(net, "q", all_rows[:4] + all_rows[7:], 1, "--only-hidden", "--fail-on-hidden")
        for signal, value in (("combo", "11"), ("fog", "x"), ("lift", "0")):
            label = "combo[1:0]" if signal == "combo" else signal
            self.verify(net, "q", [["time_ns", label], ["2", value]], 1,
                        "--phase", "sample", "--signals", signal, "--until", "2",
                        "--only-hidden", "--fail-on-hidden")
        # Hidden changes elsewhere must not leak into the selected low bit.
        opts = ["--signals", "combo[0]", "--only-hidden", "--fail-on-hidden"]
        header = [["time_ns", "@phase", "combo[0]"]]
        self.verify(net, "q", header, 0, *opts)
        self.verify(net + "expect 0 q 1\n", "q", header, 1, *opts)
        self.verify(net, "q", all_rows[:1], 0, "--from", "3", "--until", "9",
                    "--only-hidden", "--fail-on-hidden")
        self.verify(net, "q", [], 1, "--phase", "settled", "--fail-on-hidden", "--quiet")

    def test_dense_capture_model(self):
        for seed in range(10):
            net, frames, half = fixture(seed)
            end = len(frames) - 1
            # Include a rising edge exactly at the lower bound and before
            # the next observed instant. Each clipped run still starts at t=0.
            cases = [
                ("sink", PROBES, 0, end, "all", False, False),
                ("sink[2:1]", SLICES, half, end - 3, "sample", False, True),
                ("tail[0]", SLICES, half + 1, end, "prior", False, False),
                ("late", PROBES, 0, end - 1, "settled", True, True),
                ("back", SLICES, half, end, "all", True, seed % 2 == 0),
            ]
            for reg, signals, start, stop, phase, only, fail in cases:
                with self.subTest(seed=seed, reg=reg):
                    table, detected = projection(frames, reg, signals, start, stop, phase, only)
                    opts = ["--from", str(start), "--until", str(stop), "--phase", phase]
                    if signals != PROBES:
                        opts += ["--signals", ",".join(signals)]
                    if only:
                        opts.append("--only-hidden")
                    if fail:
                        opts.append("--fail-on-hidden")
                    self.verify(net, reg, table, int(fail and detected), *opts)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/capture.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
