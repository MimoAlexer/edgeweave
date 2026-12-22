"""Compare delay sweeps with fresh run + activity invocations for each case."""

import csv
import io
import itertools
from pathlib import Path
import re
import subprocess
import sys
import unittest


ACTIVITY = ("signal,first,last,changes,rises,falls,unknown_changes,low_samples,high_samples,"
            "x_samples,shortest_low_ns,shortest_high_ns,short_pulses").split(",")


class Sweep(unittest.TestCase):
    def cli(self, command, data, *options):
        result = subprocess.run([EXE, command, "-", *options], input=data, text=True,
                                capture_output=True, timeout=15)
        self.assertIn(result.returncode, (0, 1), f"{command} {options!r}\n{result.stderr}")
        return result

    def verify(self, template, axes, horizon, *, start=0, until=None, signals=None,
               reject=False, minimum=None):
        # The supplied case lists are explicit, independent of native range parsing.
        base = {name: initial for name, _, _, _, initial in axes}
        original = template.format(**base)
        delay_flags = [flag for name, _, spec, _, _ in axes for flag in ("--delay", f"{name}={spec}")]
        header = ["case", *("delay." + canonical for _, canonical, _, _, _ in axes),
                  "status", "checks", "failures", *ACTIVITY]
        overrides = [] if until is None else ["--until", str(until)]
        activity = ["--from", str(start)]
        if signals:
            activity += ["--signals", signals]
        if reject:
            activity.append("--reject-x")
        if minimum is not None:
            activity += ["--min-pulse", str(minimum)]
        rows, failed_rows = [], []
        for index, values in enumerate(itertools.product(*(axis[3] for axis in axes))):
            arguments = dict(zip(base, values))
            explicit = template.format(**arguments)
            run = self.cli("run", explicit, *overrides, "--stats")
            stats = dict(re.findall(r"\b([a-z_]+)=(\d+)\b", run.stderr))
            self.assertEqual(run.returncode, int(int(stats["failures"]) > 0))
            # CSV ends at the final change, so explicitly include the quiet tail.
            end = horizon if until is None else until
            report = self.cli("activity", run.stdout, *activity, "--until", str(end))
            samples = list(csv.reader(io.StringIO(report.stdout), strict=True))
            self.assertEqual(samples[0], ACTIVITY)
            self.assertGreater(len(samples), 1)
            failed = bool(run.returncode or report.returncode)
            prefix = [str(index), *map(str, values), "fail" if failed else "pass",
                      stats["checks"], stats["failures"]]
            for lane in samples[1:]:
                rows.append(prefix + lane)
                if failed:
                    failed_rows.append(prefix + lane)

        flags = [*delay_flags, *overrides, *activity]
        for extra, expected in [([], [header, *rows]),
                                (["--only-failures"], [header, *failed_rows]),
                                (["--quiet", "--stats"], [])]:
            with self.subTest(options=flags + extra):
                result = self.cli("sweep", original, *flags, *extra)
                self.assertEqual(result.returncode, int(bool(failed_rows)), result.stderr)
                actual = list(csv.reader(io.StringIO(result.stdout), strict=True))
                for i, (got, want) in enumerate(itertools.zip_longest(actual, expected)):
                    self.assertEqual(got, want, f"CSV row {i}")
                if "--stats" in extra:
                    self.assertRegex(result.stderr, r"\d+")
        return rows

    def test_reconvergent_pulse_thresholds(self):
        # A falling input creates a pulse whose width is the inverse delay.
        # A buffer delay equal to its width passes it. Only widths <3 violate
        # the activity threshold, and the other selected lane shares status.
        net = """input a 1
gate inverse NOT a after {inverse}
gate combined OR a inverse
gate clean BUF combined after {clean}
at 8 a 0
at 21 a 1
probe a combined clean
known 6 25 clean
until 30
"""
        axes = [("inverse", "inverse", "1:4", [1, 2, 3, 4], 6),
                ("clean", "clean", "0:4:2", [0, 2, 4], 1)]
        rows = self.verify(net, axes, 30, start=6, signals="clean,a", minimum=3)
        for row in rows:
            inv, buf = map(int, row[1:3])
            self.assertEqual(row[3], "fail" if buf <= inv < 3 else "pass")
            self.assertEqual(row[4:6], ["1", "0"])

    def test_word_gate_and_transport_register(self):
        net = """clock tick 2
input d 000
gate filtered BUF d after {filtered}
dff saved filtered tick init 101 after {saved}
at 2 d 101
at 5 d 111
at 6 d 000
at 10 d 111
at 16 d 010
at 20 d 100
probe d filtered saved
expect 0 saved 101
expect 4 saved 101
known 12 24 saved
until 24
"""
        # Axis order intentionally differs from declaration order. The final
        # stride skips 5. A time-zero check still counts when --from is 2.
        axes = [("saved", "saved[2:0]", "0:5:2", [0, 2, 4], 7),
                ("filtered", "filtered[2:0]", "0:3", [0, 1, 2, 3], 5)]
        rows = self.verify(net, axes, 24, start=2, until=26, signals="saved,filtered[2:1]", reject=True)
        self.assertEqual([r[6] for r in rows[:5]],
                         ["saved[2]", "saved[1]", "saved[0]", "filtered[2]", "filtered[1]"])
        self.assertEqual({r[3] for r in rows}, {"pass", "fail"})
        self.assertTrue(any(r[3] == "fail" and r[5] == "0" for r in rows))
        self.assertTrue(any(int(r[5]) > 0 for r in rows))

    def test_clock_and_falling_edge_register(self):
        net = """clock tick {tick}
input d 1
dff held d tick init 0 edge falling after {held}
at 5 d 0
at 10 d 1
at 15 d 0
at 22 d 1
probe tick held
respond rising tick 0 0 tick 1
expect 8 held 1
until 27
"""
        axes = [("tick", "tick", "1:5:2", [1, 3, 5], 2),
                ("held", "held", "1:4:3", [1, 4], 0)]
        rows = self.verify(net, axes, 27, start=1)
        self.assertEqual(len({r[4] for r in rows}), 3)
        self.assertEqual({r[3] for r in rows}, {"pass", "fail"})

    def test_single_value_and_empty_failure_filter(self):
        net = """input a 0
gate y NOT a after {y}
at 8 a 1
probe y
expect 0 y 1
until 16
"""
        rows = self.verify(net, [("y", "y", "0", [0], 2)], 16)
        self.assertEqual(rows[0][:5], ["0", "0", "pass", "1", "0"])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/sweep.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
