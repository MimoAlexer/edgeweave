"""Exact sample selection, integer boundaries and independently replayed schedules."""
import csv
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = 2**64 - 1
HOLD = "input c 0\ndff q q c init 0\nprobe q\n"
MASKED = """input c 0
input mask 000000
dff q q c init 000000
gate y AND q mask
at 1 mask 111100
at 2 mask 110010
at 3 mask 001101
probe y
until 3
"""
UNCERTAIN = """input c 0
input mask x
dff q q c init 0
gate y AND q mask
at 1 mask 1
at 2 mask x
probe y
until 4
"""


class Samples(unittest.TestCase):
    def invoke(self, net, command, *args, status=0, stdin=None):
        path = "-" if isinstance(net, str) and "\n" in net else net
        p = subprocess.run([EXE, command, path, *map(str, args)], input=net if path == "-" else stdin,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, status, f"{p.stderr}\n{args}")
        if status == 2 or "--quiet" in args:
            self.assertEqual(p.stdout, "")
        return p

    def plan(self, net, *args, status=0):
        return self.invoke(net, "campaign", "--minimum-samples", *args, "--stats", status=status)

    def test_first_best_can_lose(self):
        entire = self.plan(MASKED, "--times", 0)
        self.assertEqual(entire.stdout, "time_ns,expect.y[5:0]\n2,000000\n3,000000\n")
        self.assertIn("scheduled_trials=6 samples=2", entire.stderr)
        self.assertIn("solver=cover", entire.stderr)
        early = self.plan(MASKED, "--times", 0, "--detect-within", 2, status=1)
        self.assertEqual(early.stdout, "time_ns,expect.y[5:0]\n1,000000\n2,000000\n")
        self.assertIn("scheduled_trials=5 samples=2", early.stderr)
        self.assertIn("1 trials had no known opposite", early.stderr)

    def test_only_known_opposites(self):
        self.assertEqual(self.plan(UNCERTAIN, "--times", 0).stdout, "time_ns,expect.y\n1,0\n")
        never = self.plan(UNCERTAIN, "--times", 2, "--detect-within", 1, status=1)
        self.assertEqual(never.stdout, "time_ns,expect.y\n")
        self.assertIn("differing=1 known_differences=0", never.stderr)
        self.assertIn("scheduled_trials=0 samples=0", never.stderr)
        short = self.plan(UNCERTAIN, "--times", 0, "--detect-within", 0, status=1)
        self.assertEqual(short.stdout, never.stdout)
        self.plan(UNCERTAIN, "--times", 0, "--fail-on-difference", "--quiet", status=1)

    def test_full_uint64_domain(self):
        result = self.plan(HOLD, "--times", f"0:{MAX}:{MAX}", "--until", MAX, "--detect-within", MAX)
        self.assertEqual(result.stdout, f"time_ns,expect.q\n{MAX},0\n")
        self.assertIn("solver=interval", result.stderr)
        exact = self.plan(HOLD, "--times", f"0:{MAX}:{MAX}", "--until", MAX, "--detect-within", 0)
        self.assertEqual(exact.stdout, f"time_ns,expect.q\n0,0\n{MAX},0\n")
        last = self.plan(HOLD, "--times", f"{MAX-4}:{MAX}", "--until", MAX, "--detect-within", 1)
        self.assertEqual(last.stdout, f"time_ns,expect.q\n{MAX-3},0\n{MAX-1},0\n{MAX},0\n")

    def test_cover_crosses_machine_words(self):
        # Each target i has a unique observation at 2*i. Two additional
        # lanes, one always visible and one recurring, force the cover path.
        for n in (63, 64, 65, 129):
            with self.subTest(n=n):
                zeros = "0" * (n+2)
                net = ["input c 0", f"input m {zeros}", f"dff q q c init {zeros}", "gate y AND q m",
                       "probe y", f"until {2*n-2}"]
                for i in range(n):
                    bits = format(1 << i, f"0{n}b")
                    net.append(f"at {2*i} m 11{bits}")
                    if i+1 < n:
                        net.append(f"at {2*i+1} m 10" + "0" * n)
                result = self.plan("\n".join(net)+"\n", "--times", 0)
                rows = list(csv.reader(io.StringIO(result.stdout)))[1:]
                self.assertEqual([int(row[0]) for row in rows], list(range(0, 2*n, 2)))
                self.assertIn(f"candidates={n} solver=cover", result.stderr)
                self.assertIn(f"scheduled_trials={n+2} samples={n}", result.stderr)

    def test_cover_budget_and_invalid_options(self):
        p = self.plan(MASKED, "--times", 0)
        work = int(dict(s.split("=") for s in p.stderr.split())["work"])
        self.assertEqual(self.plan(MASKED, "--times", 0, "--max-work", work).stdout, p.stdout)
        self.assertIn("--max-work", self.plan(MASKED, "--times", 0, "--max-work", work-1, status=2).stderr)
        for extra in (["--max-intervals", "1"], ["--max-intervals", 0], ["--max-intervals", 1_000_001],
                      ["--minimum-samples"], ["--max-intervals", 30, "--max-intervals", 30]):
            self.plan(MASKED, "--times", 0, *extra, status=2)
        self.invoke(MASKED, "campaign", "--times", 0, "--max-intervals", 1, status=2)

    def test_two_observations_catch_all_24(self):
        net = ROOT / "examples/serial6.ew"
        data = self.plan(net, "--times", "0:3")
        self.assertEqual(data.stdout, "time_ns,expect.serial\n31,1\n35,0\n")
        self.assertIn("scheduled_trials=24 samples=2 intervals=52", data.stderr)
        self.invoke(net, "run", "--observe", "-", "--quiet", stdin=data.stdout)
        for t in range(4):
            for i in range(6):
                p = self.invoke(net, "run", "--observe", "-", "--quiet", "--stats",
                                "--flip", f"{t}:q[{i}]", status=1, stdin=data.stdout)
                self.assertIn("opposites=1", p.stderr)
                self.assertIn(f"first_opposite_ns={35 if i % 2 else 31}", p.stderr)

    def test_independent_observations_and_existing_vectors(self):
        net = """input c 0
input d 0
dff q d c init 0
at 4 c 1
expect 4 q 1
probe q
until 12
"""
        with tempfile.TemporaryDirectory() as folder:
            vectors, schedule, wave = [Path(folder)/f for f in ("drives.csv", "samples.csv", "trace.vcd")]
            vectors.write_text("time_ns,drive.d,expect.q\n1,1,0\n7,,1\n")
            schedule.write_text("time_ns,expect.q,expect.d\n0,0,0\n1,0,1\n3,0,1\n4,1,1\n7,1,1\n12,1,1\n")
            opts = ["--vectors", vectors, "--stats", "--vcd", wave]
            clean = self.invoke(net, "run", *opts)
            original = wave.read_bytes()
            replay = self.invoke(net, "run", *opts, "--observe", schedule)
            self.assertEqual(clean.stdout, replay.stdout)
            self.assertEqual(wave.read_bytes(), original)
            self.assertIn("samples=6 observed_bits=12 observation_failures=0 opposites=0", replay.stderr)
            self.assertIn("slots=4 ", replay.stderr)
            self.assertIn("checks=15 failures=0", replay.stderr)
            bad = self.invoke(net, "run", *opts, "--observe", schedule, "--flip", "9:q", status=1)
            self.assertIn("first_opposite_ns=12", bad.stderr)

    def test_observe_header_only_unknowns_and_quiet_intervals(self):
        net = ROOT / "examples/serial6.ew"
        empty = self.invoke(net, "run", "--observe", "-", "--stats", stdin="time_ns,expect.q[0]\n")
        self.assertIn("samples=0 observed_bits=0", empty.stderr)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "schedule.csv"
            path.write_text("time_ns,expect.y\n0,0\n2,0\n4,0\n")
            p = self.invoke(UNCERTAIN, "run", "--observe", path, "--stats", "--flip", "0:q", status=1)
            self.assertIn("observation_failures=3 opposites=0", p.stderr)
            self.assertNotIn("first_opposite_ns", p.stderr)
            path.write_text(f"time_ns,expect.q\n{MAX},0\n")
            self.invoke(HOLD, "run", "--until", MAX, "--observe", path, "--max-slots", 1)
            observed = self.invoke(HOLD, "run", "--until", MAX, "--observe", path,
                                   "--flip", f"{MAX}:q", "--stats", status=1)
            self.assertIn(f"first_opposite_ns={MAX}", observed.stderr)

    def test_observation_validation_protects_inputs(self):
        net = ROOT / "examples/serial6.ew"
        for body in ("", "time_ns\n", "time_ns,serial\n1,0\n", "time_ns,drive.q\n0,1\n",
                     "time_ns,expect.q,expect.q[1]\n", "time_ns,expect.unknown\n",
                     "time_ns,expect.serial\n1,\n", "time_ns,expect.q\n1,10\n",
                     "time_ns,expect.serial\n4,0\n4,0\n", "time_ns,expect.serial\n1,x\n0,0\n",
                     "time_ns,expect.serial\n36,1\n", "time_ns,expect.serial\n0,0,1\n",
                     "time_ns,expect.serial\n0,?\n"):
            with self.subTest(body=body):
                self.invoke(net, "run", "--observe", "-", status=2, stdin=body)
        self.invoke(net, "run", "--observe", "-", "--vectors", "-", status=2)
        self.invoke(HOLD, "run", "--observe", "-", status=2)
        self.invoke(net, "run", "--observe", "-", "--observe", "-", status=2)
        self.invoke(net, "check", "--observe", "-", status=2)
        with tempfile.TemporaryDirectory() as tmp:
            plan, alias = Path(tmp)/"plan", Path(tmp)/"alias"
            original = "time_ns,expect.serial\n0,1\n"
            plan.write_text(original)
            os.link(plan, alias)
            for destination in (plan, alias):
                self.invoke(net, "run", "--observe", plan, "--vcd", destination, status=2)
                self.assertEqual(destination.read_text(), original)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
