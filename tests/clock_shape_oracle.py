"""Cross-check clock schedules using independent, explicitly driven input edges."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


MAX = (1 << 64) - 1


def transitions(low, high, first, end):
    # Arbitrary-precision periods. Never advance through unobserved nanoseconds.
    for n in range(256):
        rise = first + n * (low + high)
        if rise > end:
            return
        yield rise, "1"
        if rise + high <= end:
            yield rise + high, "0"
    raise AssertionError("fixture has too many clock cycles")


def design(clocks, body, end, manual=False):
    lines = []
    for name, spec, shape in clocks:
        if manual:
            lines.append(f"input {name} 0")
            lines.extend(f"at {t} {name} {value}" for t, value in transitions(*shape, end))
        else:
            lines.append(f"clock {name} {spec}")
    return "\n".join([*lines, body, f"until {end}"]) + "\n"


SMALL = """input d 1
dff up d tick init 0
dff down up tick init 0 edge falling
probe tick up down"""


def dual(seed):
    rng = random.Random(5100 + seed)
    a, b = rng.sample(range(1, 10), 2)
    c, d = rng.sample(range(1, 10), 2)
    first = (a + b + c + d) + rng.randint(1, 7)
    # Coincident rises, a fall with a rise, and a rise with a fall.
    start = first + (0, b, -d)[seed % 3]
    clocks = [("tick", f"{a}/{b} first {first}", (a, b, first)),
              ("aux", f"{c}/{d} first {start}", (c, d, start))]
    end = 103 + seed
    lines = ["input data 01", "input en 1", "input clear 0",
             "dff front data tick init 10 enable en reset clear 00",
             "dff late front aux init 01 edge falling after 9",
             "gate mix XOR front data", "gate wire BUF mix after 5/2 transport",
             "dff caught wire aux init 10 enable en reset clear 11",
             "dff snag late tick init 00 edge falling",
             "probe tick aux data front late mix wire caught snag en clear"]
    times = {first, first + b, start, start + d, end, *rng.sample(range(1, end), 32)}
    for t in sorted(times):
        data = rng.choice(("00", "01", "10", "11", "x1", "0x"))
        lines.extend([f"at {t} data {data}", f"at {t} en {rng.choice('0111x')}",
                      f"at {t} clear {rng.choice('000001x')}"])
    return clocks, "\n".join(lines), end


class ClockShape(unittest.TestCase):
    def invoke(self, command, net, *opts):
        p = subprocess.run([EXE, command, "-", "--max-slots", "512", *opts], input=net,
                           text=True, capture_output=True, timeout=8)
        self.assertIn(p.returncode, (0, 1) if command == "margins" else (0,),
                      f"{command} {opts}\n{p.stderr}")
        return p.returncode, p.stdout

    def compare(self, clocks, body, end, options=(), inspect=None):
        explicit = design(clocks, body, end, manual=True)
        native = design(clocks, body, end)
        expected = self.invoke("run", explicit)
        if inspect is None:
            self.assertEqual(self.invoke("run", native, *options), expected)
            return
        with tempfile.TemporaryDirectory(prefix="edgeweave shaped clocks ") as tmp:
            path = Path(tmp) / "clock trace.vcd"
            self.assertEqual(self.invoke("run", native, *options, "--vcd", path), expected)
            trace = subprocess.run([EXE, "compare", "-", path, "--until", str(end)],
                                   input=expected[1], capture_output=True, text=True, timeout=8)
            self.assertEqual(trace.returncode, 0, trace.stderr + trace.stdout)
        self.assertEqual(self.invoke("capture", native, "--register", inspect, *options),
                         self.invoke("capture", explicit, "--register", inspect))
        opts = ("--setup", "3", "--hold", "2")
        self.assertEqual(self.invoke("margins", native, *opts, *options),
                         self.invoke("margins", explicit, *opts))

    def test_interacting_clocks(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                reg = ("front", "late", "caught", "snag")[seed % 4]
                self.compare(*dual(seed), inspect=reg)

    def test_shape_overrides(self):
        cases = [
            ("3/7", (), (3, 7, 3)),
            ("3 first 12", (), (3, 3, 12)),
            ("3/7", ("tick=4",), (4, 4, 4)),
            ("3/7 first 15", ("tick=4",), (4, 4, 15)),
            ("3/7", ("tick.low=5",), (5, 7, 5)),
            ("3/7 first 1", ("tick.low=5",), (5, 7, 1)),
            ("3/7", ("tick.high=5",), (3, 5, 3)),
            ("3/7", ("tick.first=18",), (3, 7, 18)),
            ("3/7 first 9", ("tick.first=2", "tick.high=1", "tick.low=6"), (6, 1, 2)),
        ]
        for spec, axes, resolved in cases:
            with self.subTest(spec=spec, axes=axes):
                opts = [item for axis in axes for item in ("--delay", axis)]
                self.compare([("tick", spec, resolved)], SMALL, 49, opts,
                             inspect="down" if len(axes) > 1 else None)
        # Case selection uses the same rightmost-fastest order as a sweep.
        opts = ["--delay", "tick.low=1:3:2", "--delay", "tick.high=2:5:3",
                "--delay", "tick.first=8:11:3", "--case", "5"]
        self.compare([("tick", "6/9", (3, 2, 11))], SMALL, 41, opts, inspect="up")

    def test_uint64_boundaries(self):
        for low, high, first, end in [
            (2, 3, MAX - 10, MAX),         # final rising edge at MAX
            (13, 7, MAX - 7, MAX),         # final falling edge at MAX
            (8, 9, MAX, MAX - 1),          # not yet started
            (MAX, 1, 5, MAX),              # period does not fit in uint64
            (1, MAX, 1, MAX),              # first fall would wrap to zero
            (2**62 + 1, 2**61 + 5, 9, MAX),
            (MAX - 9, 4, 2, MAX),
        ]:
            with self.subTest(low=low, high=high, first=first, end=end):
                spec = f"{low}/{high} first {first}"
                clocks = [("tick", spec, (low, high, first))]
                self.compare(clocks, SMALL, end)
                result = self.invoke("run", design(clocks, SMALL, end))
                edges = [(int(row["time_ns"]), row["tick"]) for row in
                         csv.DictReader(io.StringIO(result[1]))]
                self.assertEqual(edges, [(0, "0"), *transitions(low, high, first, end)])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/clock_shape_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
