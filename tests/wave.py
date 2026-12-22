"""Compare terminal waveform columns with a dense integer-time reference."""

from pathlib import Path
import random
import re
import subprocess
import sys
import unittest


ROW = re.compile(r"^([A-Za-z_][\w\[\]]*) +\|([-_x*]+)\|$")
LEVEL = {"0": "_", "1": "-", "x": "x"}


def columns(lanes, start, end, width):
    size = end - start + 1
    required = (size + width - 1) // width
    step = 1 << (required - 1).bit_length()
    chart = {}
    for name, values in lanes.items():
        window = values.ljust(end + 1, values[-1])[start:end + 1]
        cells = []
        for i in range(0, size, step):
            group = window[i:i + step]
            cells.append(LEVEL[group[0]] if len(set(group)) == 1 else "*")
        chart[name] = "".join(cells)
    return step, chart


def fixture(seed):
    rng = random.Random(seed)
    end = rng.randint(104, 215)
    names = ["flag", *(f"word[{i}]" for i in range(4, -1, -1)), "status_x"]
    levels = ["x"] * len(names)
    samples = []
    csv_rows = ["time_ns,flag,word[4:0],status_x"]
    vcd = ["$timescale 100 ps $end", "$scope module DUT $end", "$var wire 1 ! flag $end",
           "$var wire 5 @ word [4:0] $end", "$var wire 1 % status_x $end",
           "$upscope $end", "$enddefinitions $end"]
    for t in range(end + 1):
        if t < end - 9 and (not t or rng.random() < 0.33):
            for lane in rng.sample(range(len(names)), rng.randint(1, len(names))):
                levels[lane] = rng.choice("0011x")
        state = "".join(levels)
        if not t or state != samples[-1] or t == end:
            csv_rows.append(f"{t},{state[0]},{state[1:6]},{state[-1]}")
            vcd.append(f"#{10*t}")
            if not t:
                vcd.append("$dumpvars")
            # Keep the final VCD timestamp empty to mark a quiet tail.
            if t != end:
                vcd += [state[0] + "!", "b" + state[1:6] + " @", state[-1] + "%"]
            if not t:
                vcd.append("$end")
        samples.append(state)
    lanes = {name: "".join(bits) for name, bits in zip(names, zip(*samples))}
    return "\n".join(csv_rows) + "\n", "\n".join(vcd) + "\n", lanes, end


class Wave(unittest.TestCase):
    def verify(self, trace, start, end, step, chart, *options):
        result = subprocess.run([EXE, "wave", "-", *options, "--stats"], input=trace,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = {"signals": len(chart), "from_ns": start, "until_ns": end,
                    "columns": len(next(iter(chart.values()))), "step_ns": step,
                    "mixed_cells": sum(s.count("*") for s in chart.values())}
        stats = dict(re.findall(r"\b([a-z_]+)=(\d+)\b", result.stderr))
        for key, value in expected.items():
            self.assertEqual(stats.get(key), str(value), result.stderr)
        if "--quiet" in options:
            self.assertEqual(result.stdout, "")
        else:
            rows = [line for line in result.stdout.splitlines() if ROW.fullmatch(line)]
            width = max(map(len, chart))
            self.assertEqual(rows, [f"{name:<{width}}  |{data}|" for name, data in chart.items()])

    def test_random_sparse_encodings(self):
        for seed in range(12):
            csv_trace, vcd, lanes, end = fixture(seed)
            start = 1 + seed * 3
            stop = end + (23 if seed % 2 else -17)
            width = [2, 3, 5, 13, 32, 79][seed % 6]
            selected = {k: lanes[k] for k in ["status_x", "word[3]", "word[2]", "word[1]", "flag"]}
            options = ["--from", str(start), "--until", str(stop), "--width", str(width),
                       "--signals", "status_x,word[3:1],flag"]
            for encoding, trace in [("CSV", csv_trace), ("VCD", vcd)]:
                with self.subTest(seed=seed, encoding=encoding):
                    self.verify(trace, 0, end, *columns(lanes, 0, end, 80))
                    self.verify(trace, start, stop, *columns(selected, start, stop, width), *options)
                    if not seed:
                        self.verify(trace, start, stop, *columns(selected, start, stop, width),
                                    *options, "--quiet")

    def test_clipped_bins_and_hidden_pulses(self):
        trace = "time_ns,pulse\n0,0\n2,1\n3,0\n8,1\n12,x\n16,0\n18,0\n"
        self.verify(trace, 0, 18, 4, {"pulse": "*_-x_"}, "--width", "5")
        self.verify(trace, 1, 17, 4, {"pulse": "****_"},
                    "--from", "1", "--until", "17", "--width", "6")
        # Transitions immediately outside the clipped interval do not count.
        self.verify(trace, 3, 7, 4, {"pulse": "__"},
                    "--from", "3", "--until", "7", "--width", "2")
        self.verify(trace, 12, 12, 1, {"pulse": "x"}, "--from", "12", "--until", "12")
        self.verify(trace, 30, 42, 8, {"pulse": "__"},
                    "--from", "30", "--until", "42", "--width", "2")

    def test_width_transitions_and_holding(self):
        trace = "time_ns,v\n0,0\n1,1\n2,x\n3,0\n"
        for width in (2, 3, 7, 80, 512):
            for size in (width - 1, width, width + 1, 2 * width, 2 * width + 1):
                with self.subTest(width=width, size=size):
                    expected = columns({"v": "01x0"}, 0, size - 1, width)
                    self.verify(trace, 0, size - 1, *expected, "--width", str(width),
                                "--until", str(size - 1))

    def test_full_unsigned_range_without_dense_expansion(self):
        half = 1 << 63
        end = (1 << 64) - 1
        trace = f"time_ns,a\n0,0\n{half-2},1\n{half-1},0\n{half},1\n{end},1\n"
        self.verify(trace, 0, end, half, {"a": "*-"}, "--width", "2")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/wave.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
