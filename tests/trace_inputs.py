"""Bad waveform handling and an end-to-end static hazard example."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
VALID = "time_ns,z\n0,0\n2,1\n"


class TraceInputs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.known = self.root / "expected.csv"
        self.known.write_text(VALID)

    def compare(self, actual, *flags, status=2, expected=None):
        result = subprocess.run([EXE, "compare", expected or self.known, "-", *flags],
                                input=actual, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertTrue(result.stderr)
        return result

    def test_reject_bad_traces(self):
        for bad in ["", "time_ns,z\n", "time_ns\n0\n", "time,z\n0,0\n",
                    "time_ns,z,z\n0,0,1\n", "time_ns,z.x\n0,1\n",
                    "time_ns,time_ns\n0,1\n", "time_ns,z\n1,0\n",
                    "time_ns,z\n0,\n", "time_ns,z\n0,2\n", "time_ns,z\n0,0,1\n",
                    "time_ns,z\n0,0\n0,1\n", "time_ns,z\n0,0\n3,1\n1,0\n",
                    "time_ns,z\n0,0\n18446744073709551616,1\n",
                    "time_ns,y\n0,0\n", "time_ns,z,a\n0,0,1\n"]:
            with self.subTest(trace=bad):
                self.compare(bad)

    def test_bad_arguments(self):
        for flags in [("--signals", ""), ("--signals", "z,z"), ("--signals", "z,"),
                      ("--signals", "y"), ("--signals", "z", "--signals", "z"),
                      ("--quiet", "--quiet"), ("--stats", "--stats"),
                      ("--from", "-1"), ("--from", "3"), ("--from", "2", "--until", "1"),
                      ("--until", "1", "--until", "2"), ("--from",), ("--window", "5")]:
            with self.subTest(flags=flags):
                self.compare(VALID, *flags)
        self.compare(VALID, expected="-")
        self.compare(VALID, expected=self.root / "missing.csv")

    def test_reject_even_unobserved_errors(self):
        # Check the tail despite clipping and every column despite selection.
        self.compare(VALID + "4,0\n8,error\n", "--until", "1")
        self.compare("time_ns,z,k\n0,0,z\n", "--signals", "z")

    def test_documented_hazard(self):
        result = subprocess.run([EXE, "run", EXAMPLES / "hazard.ew"], capture_output=True,
                                text=True, check=True, timeout=10)
        ideal = EXAMPLES / "hazard_ideal.csv"
        comparison = self.compare(result.stdout, "--until", "20", "--stats",
                                  status=1, expected=ideal)
        self.assertEqual(comparison.stdout,
                         "signal,start_ns,end_ns,expected,actual\ny,5,7,1,0\n")
        self.assertIn("mismatching_signals=1 intervals=1", comparison.stderr)
        safe = self.compare(result.stdout, "--signals", "stable", "--quiet",
                            status=0, expected=ideal)
        self.assertEqual(safe.stdout, "")

    def test_window_clips_and_holds_tail(self):
        result = self.compare("time_ns,z\n0,0\n", "--from", "10", "--until", "12", status=1)
        self.assertTrue(result.stdout.endswith("z,10,12,1,0\n"))
        self.compare(VALID, "--from", "0", "--until", "0", status=0)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
