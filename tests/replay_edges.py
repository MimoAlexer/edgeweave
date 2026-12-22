"""Replay a selected point in a multidimensional timing grid through the public CLI."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MUX = ROOT / "examples/mux_hazard.ew"
AXES = ("--delay", "old_path=0:12", "--delay", "new_path=0:12", "--delay", "mux=0:12",
        "--delay", "tick=40:64")
MAX = 2**64 - 1


class Cases(unittest.TestCase):
    def cli(self, cmd, *args, path=MUX, status=0, data=None, cwd=ROOT):
        p = subprocess.run([EXE, cmd, path, *args], text=True, input=data, capture_output=True,
                           timeout=10, cwd=cwd)
        self.assertEqual(p.returncode, status, repr(args) + "\n" + p.stderr)
        return p

    def test_exact_case_and_delay_budgets(self):
        flags = (*AXES, "--case", "11560")
        p = self.cli("run", *flags, "--signals", "mux,sampled,guarded", "--stats")
        self.assertIn("case=11560 cases=54925 delay.old_path=2 delay.new_path=9 delay.mux=7 delay.tick=50",
                      p.stderr)
        self.assertIn("49,0,1,1\n50,0,0,1\n56,1,0,1\n", p.stdout)
        q = self.cli("run", "--delay", "mux=7", "--signals", "mux,sampled,guarded")
        self.assertEqual(q.stdout, p.stdout)
        self.assertIn("3 probes", self.cli("check", "--signals", "mux,sampled,guarded", *flags).stdout)
        t = self.cli("timing", *flags, "--signals", "mux", "--budget", "16")
        self.assertEqual(next(csv.DictReader(io.StringIO(t.stdout)))["delay_ns"], "16")
        self.cli("timing", *flags, "--signals", "mux", "--budget", "15", status=1)

    def test_suite_same_configuration_every_worker(self):
        args = ("examples/hold.csv", "examples/unknown.csv")
        opts = ("--delay", "clk=2:4", "--delay", "q0=0:2", "--case", "1")
        path = "examples/shift.ew"
        results = [self.cli("suite", *args, *opts, "--jobs", str(n), path=path, status=1)
                   for n in (1, 2)]
        fixed = self.cli("suite", "--delay", "q0=1", *args, path=path, status=1)
        for r in results:
            self.assertEqual(r.stdout, fixed.stdout)
            self.assertEqual(r.stderr, fixed.stderr)
        self.cli("suite", *args, "--delay", "q0=1:2", path=path, status=2)

    def test_random_access_last_point_and_overflow(self):
        design = "input a 0\ngate b NOT a\nprobe b\nuntil 2\n"
        p = self.cli("run", "--delay", f"b=1:{MAX}", "--case", str(MAX-1), "--stats",
                     path="-", data=design)
        self.assertIn(f"case={MAX-1} cases={MAX} delay.b={MAX}", p.stderr)
        self.assertEqual(p.stdout, "time_ns,b\n0,x\n")
        for spec, n in [(f"b=1:{MAX}", MAX), (f"b=0:{MAX}", MAX), ("b=1:9:4", 3)]:
            with self.subTest(spec=spec, n=n):
                result = self.cli("run", "--delay", spec, "--case", str(n), status=2,
                                  path="-", data=design)
                self.assertEqual(result.stdout, "")
        self.cli("check", "--delay", "new_path=0:4294967295", "--delay", "mux=0:4294967295",
                 "--case", "0", status=2)

    def test_no_truncation_on_bad_configuration(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / "prior.vcd"
            old.write_bytes(b"preserved")
            for flags in [("--case", "1"), ("--case", "0", "--case", "0", "--delay", "mux=5"),
                          ("--delay", "mux=5", "--case", "1"), ("--delay", "mux=1:2"),
                          ("--signals", "a,a"), ("--signals", "a", "--signals", "b"),
                          ("--delay", "tick=0"), ("--delay", "mux=5", "--delay", "mux=2"),
                          ("--delay", "missing=1"), ("--delay", "--case", "0"),
                          ("--delay", "mux=1", "--case", "1.0")]:
                with self.subTest(flags=flags):
                    self.assertEqual(self.cli("run", "--vcd", old, *flags, status=2).stdout, "")
                    self.assertEqual(old.read_bytes(), b"preserved")
            for flag, spec in (("--delay", "mux=5"), ("--case", "0"), ("--signals", "mux")):
                self.cli("run", "--vcd", flag, spec, old, status=2, cwd=folder)
                self.assertEqual(old.read_bytes(), b"preserved")
            self.assertEqual(list(Path(folder).iterdir()), [old])

    def test_internal_net_and_image(self):
        replay = self.cli("run", "--signals", "dut__mid,result", "--delay", "dut__mid=2",
                          "--until", "3", path="examples/ripple8.ew")
        self.assertEqual(replay.stdout.splitlines()[0], "time_ns,dut__mid,result[8:0]")
        self.assertIn("2,0,000000000", replay.stdout)
        opts = ("--signals", "instruction,pc", "--case", "1", "--delay", "instruction=0:2",
                "--image", "instruction=examples/skip.hex", "--vectors", "examples/skip.csv")
        self.cli("check", *opts, path="examples/cpu.ew")
        source = self.cli("run", *opts, path="examples/cpu.ew")
        self.assertTrue(source.stdout.startswith("time_ns,instruction[7:0],pc[2:0]\n"))


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
