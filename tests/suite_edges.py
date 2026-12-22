"""Command boundaries and ordered diagnostics for parallel vector runs."""

import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / "examples"
DESIGN = ROOT / "shift.ew"
HOLD = ROOT / "hold.csv"
UNKNOWN = ROOT / "unknown.csv"


class BatchEdges(unittest.TestCase):
    def suite(self, *args, status=0, stdin="", cwd=None):
        result = subprocess.run([EXE, "suite", *args], cwd=cwd, capture_output=True, text=True,
                                input=stdin, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_stdin_limits(self):
        files = self.suite(DESIGN, HOLD, UNKNOWN, "--stats", "--jobs", "2")
        design = self.suite("-", HOLD, UNKNOWN, "--stats", stdin=DESIGN.read_text())
        self.assertEqual((design.stdout, design.stderr), (files.stdout, files.stderr))
        vectors = self.suite(DESIGN, HOLD, "-", "--jobs", "2", "--stats", stdin=UNKNOWN.read_text())
        self.assertEqual(vectors.stdout, files.stdout.replace(str(UNKNOWN), "-"))
        self.assertEqual(vectors.stderr, files.stderr)
        self.assertIn("scenarios=2 passed=2 failed=0 errors=0 checks=56 failures=0", files.stderr)
        for args in [("-", "-"), (DESIGN, "-", HOLD, "-")]:
            self.assertIn("stdin", self.suite(*args, status=2).stderr)

    def test_option_validation(self):
        for flags in ["--jobs 0", "--jobs 33", "--jobs -1", "--jobs 1 --jobs 2", "--jobs",
                      "--until 0 --until 2", "--until x", "--max-slots 0", "--stats --stats",
                      "--vectors file", "--vcd out", "--quiet --quiet"]:
            with self.subTest(flags=flags):
                self.assertEqual(self.suite(DESIGN, HOLD, *flags.split(), status=2).stdout, "")
        self.assertEqual(self.suite(DESIGN, "--stats", status=2).stdout, "")
        self.assertEqual(self.suite(DESIGN, status=2).stdout, "")
        invalid = self.suite("-", HOLD, status=2, stdin="gate broken NOT broken\n")
        self.assertIn("cycle", invalid.stderr)
        self.assertFalse(invalid.stdout)

    def test_literal_paths_and_ordered_diagnostics(self):
        with tempfile.TemporaryDirectory() as folder:
            files = ["--negative.csv", 'escaped,"case".csv', 'line\nbreak.csv']
            for i, name in enumerate(files):
                (Path(folder) / name).write_text(f"time_ns,q0\n{i+1},1\n")
            result = self.suite(DESIGN, "--jobs", "3", "--stats", "--", *files, cwd=folder, status=1)
            rows = list(csv.DictReader(io.StringIO(result.stdout)))
            self.assertEqual([r["scenario"] for r in rows], files)
            self.assertEqual([r["status"] for r in rows], ["fail"] * 3)
            self.assertEqual([r["failures"] for r in rows], ["1"] * 3)
            offsets = [result.stderr.index(f"scenario {i} (") for i in (1, 2, 3)]
            self.assertEqual(offsets, sorted(offsets))
            self.assertIn("checks=3 failures=3", result.stderr)

    def test_embedded_drives_do_not_leak(self):
        net = """input a 0
gate y NOT a
at 1 a 1
expect 1 y 0
until 3
"""
        with tempfile.TemporaryDirectory() as folder:
            vectors = {"good.csv": "time_ns,a,y\n2,0,1\n3,,1\n",
                       "clash.csv": "time_ns,a\n1,0\n",
                       "other.csv": "time_ns,y\n2,0\n3,0\n"}
            for name, contents in vectors.items():
                (Path(folder) / name).write_text(contents)
            serial = self.suite("-", *vectors, "--stats", cwd=folder, stdin=net, status=2)
            parallel = self.suite("-", *vectors, "--stats", "--jobs", "3",
                                  cwd=folder, stdin=net, status=2)
            self.assertEqual((serial.stdout, serial.stderr), (parallel.stdout, parallel.stderr))
            self.assertIn("duplicate drive", serial.stderr)
            self.assertIn("passed=2 failed=0 errors=1 checks=6 failures=0", serial.stderr)
            self.assertEqual([r["status"] for r in csv.DictReader(io.StringIO(serial.stdout))],
                             ["pass", "error", "pass"])


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
