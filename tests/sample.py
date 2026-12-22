"""Dense integer-time references for sampling packed CSV and VCD traces."""

import csv
import io
from pathlib import Path
import random
import re
import subprocess
import sys
import unittest


NAMES = ["clk", "data[4:0]", "ctrl[2:0]", "flag"]


def waveform(seed):
    rng = random.Random(seed)
    csv_lines = ["time_ns," + ",".join(NAMES)]
    vcd = ["$timescale 100 ps $end", "$scope module test $end",
           "$var wire 1 ! clk $end", "$var wire 5 D data [4:0] $end",
           "$var wire 3 M ctrl [2:0] $end", "$var wire 1 @ flag $end",
           "$upscope $end", "$enddefinitions $end"]
    samples = []
    end = 95 + seed % 5
    levels = ["0", "00000", "000", "x"]
    for t in range(end + 1):
        if t < end - 7:
            for i, width in enumerate((1, 5, 3, 1)):
                if not t or rng.random() < 0.29:
                    levels[i] = "".join(rng.choices("0011x", k=width))
        clk, data, ctrl, flag = levels
        state = dict(zip(NAMES, levels))
        state.update({"data[4:2]": data[:3], "data[0]": data[-1],
                      "ctrl[0]": ctrl[-1], "ctrl[2]": ctrl[0]})
        if not t or samples[-1] != state or t == end:
            csv_lines.append(",".join([str(t), *levels]))
            vcd.append(f"#{10*t}")
            if t == 0:
                vcd.append("$dumpvars")
            if t != end:
                vcd.extend([clk + "!", f"b{data} D", f"b{ctrl} M", flag + "@"])
            if t == 0:
                vcd.append("$end")
        samples.append(state)
    return samples, "\n".join(csv_lines) + "\n", "\n".join(vcd) + "\n"


def reference(samples, names, start, end, *, every=None, clock=None, edge="rising",
              before=False, when=None, relative=False):
    def at(t):
        return samples[min(t, len(samples) - 1)]

    rows = [["time_ns", *names]]
    for t in range(start, end + 1):
        if clock:
            if t == 0:
                continue
            transition = at(t - 1)[clock] + at(t)[clock]
            if edge == "change":
                take = transition[0] != transition[1]
            else:
                take = transition == {"rising": "01", "falling": "10"}[edge]
        elif every:
            take = (t - start) % every == 0
        else:
            take = t == start or any(at(t)[n] != at(t - 1)[n] for n in names)
        if not take:
            continue
        state = at(t - 1 if before else t)
        if when and state[when] != "1":
            continue
        rows.append([str(t - start if relative else t), *(state[n] for n in names)])
    return rows


class Sample(unittest.TestCase):
    def verify(self, trace, end, rows, *options):
        result = subprocess.run([EXE, "sample", "-", *options, "--stats"], input=trace,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, f"{options!r}\n{result.stderr}")
        self.assertRegex(result.stderr, rf"\brows={len(rows)-1}\b")
        self.assertRegex(result.stderr, rf"\buntil_ns={end}\b")
        if "--quiet" in options:
            self.assertEqual(result.stdout, "")
        else:
            self.assertEqual(list(csv.reader(io.StringIO(result.stdout), strict=True)), rows)

    def test_random_streams(self):
        for seed in range(10):
            samples, csv_data, vcd = waveform(seed)
            last = len(samples) - 1
            start, end = 3 * seed + 1, last + (17 if seed % 2 else -8)
            bounds = ["--from", str(start), "--until", str(end)]
            names = ["flag", "data[4:2]", "ctrl[0]"]
            selection = ["--signals", ",".join(names)]
            edge = ("rising", "falling", "change")[seed % 3]
            for fmt, trace in [("csv", csv_data), ("vcd", vcd)]:
                with self.subTest(seed=seed, fmt=fmt):
                    self.verify(trace, last, reference(samples, NAMES, 0, last))
                    expected = reference(samples, ["data[4:0]", "flag"], start, end)
                    self.verify(trace, end, expected, *bounds, "--signals", "data,flag")
                    grid = reference(samples, names, start, end, every=7, when="ctrl[2]", relative=True)
                    self.verify(trace, end, grid, *bounds, *selection, "--every", "7",
                                "--when", "ctrl[2]", "--relative")
                    for before in (False, True):
                        expected = reference(samples, names, start, end, clock="ctrl[2]",
                                             edge=edge, before=before, when="ctrl[0]")
                        self.verify(trace, end, expected, *bounds, *selection, "--clock", "ctrl[2]",
                                    "--edge", edge, "--when", "ctrl[0]", *(["--before"] if before else []))

    def test_edge_on_from_and_gate_at_sample_time(self):
        trace = """time_ns,clk,d[1:0],valid
0,0,00,1
2,1,01,0
4,x,10,x
5,1,11,1
7,0,00,x
10,1,10,1
11,0,11,1
13,1,10,1
18,1,10,1
"""
        opts = ["--signals", "d", "--from", "2", "--until", "13", "--clock", "clk", "--relative"]
        header = ["time_ns", "d[1:0]"]
        # At t=2 the gate closes on the rising edge. The prior sample still
        # passes. At t=10 the prior level is x, so only the new sample passes.
        self.verify(trace, 13, [header, ["0", "00"], ["11", "11"]], *opts, "--when", "valid", "--before")
        self.verify(trace, 13, [header, ["8", "10"], ["11", "10"]], *opts, "--when", "valid")
        changes = [["0", "01"], ["2", "10"], ["3", "11"], ["5", "00"],
                   ["8", "10"], ["9", "11"], ["11", "10"]]
        self.verify(trace, 13, [header, *changes], *opts, "--edge", "change")
        self.verify(trace, 13, [header, ["5", "00"], ["9", "11"]], *opts, "--edge", "falling")

    def test_held_grid_and_row_limit(self):
        trace = "time_ns,signal\n0,1\n8,0\n"
        opts = ["--from", "3", "--until", "23", "--every", "4"]
        rows = [["time_ns", "signal"], ["3", "1"], ["7", "1"], ["11", "0"],
                ["15", "0"], ["19", "0"], ["23", "0"]]
        self.verify(trace, 23, rows, *opts, "--max-rows", "6")
        self.verify(trace, 23, rows, *opts, "--quiet")
        result = subprocess.run([EXE, "sample", "-", *opts, "--max-rows", "5"], input=trace,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.strip())

    def test_grid_at_unsigned_limit(self):
        end = (1 << 64) - 1
        trace = f"time_ns,data\n0,0\n{end-2},1\n{end},x\n"
        self.verify(trace, end, [["time_ns", "data"], ["0", "1"], ["2", "x"]],
                    "--from", str(end - 2), "--every", "2", "--relative")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/sample.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
