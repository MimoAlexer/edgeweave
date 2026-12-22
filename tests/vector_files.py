"""Vector scenarios, file safety and diagnostics."""

import csv
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from release import read_vcd

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class VectorFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = EXAMPLES / "shift.ew"
        self.vectors = self.folder / "bench.csv"
        self.trace = self.folder / "trace.vcd"

    def simulate(self, vectors, *args, status=0):
        result = subprocess.run([EXE, "run", self.source, "--vectors", vectors, *args],
                                cwd=self.folder, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_scenarios_and_replay(self):
        for name, horizon, bits in [
            ("hold", 30, ["0001", "0010", "0101", "1011", "1011", "0110", "1101", "1010"]),
            ("unknown", 18, ["000x", "00x1", "0x10", "x101", "1010"]),
        ]:
            with self.subTest(scenario=name):
                result = self.simulate(EXAMPLES / (name + ".csv"), "--vcd", self.trace)
                rows = list(csv.reader(result.stdout.splitlines()))
                self.assertEqual(rows, read_vcd(self.trace.read_text(), horizon))
                self.assertEqual(["".join(x[-4:]) for x in rows[1:] if x[1] == "1"], bits)
                self.vectors.write_text(result.stdout)
                self.assertEqual(self.simulate(self.vectors).stdout, result.stdout)

    def test_quoted_bom_crlf(self):
        self.vectors.write_bytes(b'\xef\xbb\xbf"time_ns","serial", "q0"\r\n'
                                 b'# First rising edge\r\n\r\n"2","1", 1\r\n')
        result = self.simulate(self.vectors)
        self.assertTrue(result.stdout.endswith("2,1,1,0,0,0,0,1\n"))

    def test_alias_and_failure_safety(self):
        original = (EXAMPLES / "hold.csv").read_bytes()
        self.vectors.write_bytes(original)
        alias = self.folder / "alias.csv"
        os.link(self.vectors, alias)
        for path in (alias, self.vectors):
            self.simulate(self.vectors, "--vcd", path, status=2)
            self.assertEqual(path.read_bytes(), original)
        self.trace.write_text("old trace\n")
        for data in ['time_ns,serial\n2,"1\n', 'time_ns,serial\n2,1"\n',
                     'time_ns,serial\n2,1\n2,1\n', 'time_ns,q0\n3,0\n1,1\n1,1\n']:
            self.vectors.write_text(data)
            bad = self.simulate(self.vectors, "--vcd", self.trace, status=2)
            self.assertIn("bench.csv:line ", bad.stderr)
            self.assertEqual(self.trace.read_text(), "old trace\n")

    def test_check_does_not_simulate(self):
        self.vectors.write_text("time_ns,serial,q0\n2,1,0\n")
        result = subprocess.run([EXE, "check", self.source, "--vectors", self.vectors],
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        failed = self.simulate(self.vectors, "--vcd", self.trace, status=1)
        self.assertIn("bench.csv:line 2: at 2 ns, expected q0=0, got 1", failed.stderr)
        self.assertTrue(self.trace.is_file())


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
