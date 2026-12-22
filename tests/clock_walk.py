"""Check period and first-offset sweeps through the CLI."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "tools/clock_study.py"
DESIGN = ROOT / "examples/pulse_sampler.ew"
OVERRIDES = ["--delay", "tick=24:25", "--delay", "tick.first=2:48:2"]


class ClockWalk(unittest.TestCase):
    def test_deadline(self):
        report = subprocess.run([EXE, "sweep", DESIGN, *OVERRIDES, "--signals", "seen",
                                 "--only-failures", "--stats"], text=True, capture_output=True, timeout=10)
        self.assertEqual(report.returncode, 1, report.stderr)
        self.assertIn("cases=48 failed_cases=22", report.stderr)
        rows = list(csv.DictReader(io.StringIO(report.stdout)))
        self.assertEqual([int(r["case"]) for r in rows], list(range(2, 24)))
        self.assertEqual([int(r["delay.tick.first"]) for r in rows], list(range(6, 49, 2)))
        self.assertTrue(all((r["status"], r["changes"], r["delay.tick"]) == ("fail", "0", "24")
                            for r in rows))

    def test_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            for case, status in ((3, 1), (27, 0)):
                vcd = Path(tmp) / f"case{case}.vcd"
                p = subprocess.run([EXE, "run", DESIGN, *OVERRIDES, "--case", str(case),
                                    "--signals", "seen", "--vcd", vcd], timeout=10, text=True, capture_output=True)
                self.assertEqual(p.returncode, status, p.stderr)
                self.assertEqual(("1058,1" in p.stdout), case == 27)
                self.assertEqual(("#1058" in vcd.read_text()), case == 27)

    def test_entire_study(self):
        p = subprocess.run([sys.executable, STUDY, EXE], timeout=60, text=True, capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("600 schedules and 14,400 samples", p.stdout)

    def test_stdin(self):
        p = subprocess.run([sys.executable, STUDY, "--emit", "50"], timeout=10, text=True,
                           capture_output=True, check=True)
        report = subprocess.run([EXE, "run", "-", "--quiet", "--stats"], input=p.stdout,
                                capture_output=True, text=True, timeout=10, check=True)
        self.assertEqual(report.stdout, "")
        self.assertIn("checks=576 failures=0", report.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
