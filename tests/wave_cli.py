"""Check the two published diagrams and malformed input handling."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TerminalWave(unittest.TestCase):
    def test_published_diagrams(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pulse.vcd"
            subprocess.run([EXE, "run", ROOT / "examples/pulse.ew", "--vcd", path, "--quiet"],
                           check=True, timeout=12)
            for doc, options in [("README.md", []), ("docs/traces.md", ["--width", "10"])]:
                result = subprocess.run([EXE, "wave", path, *options], stdout=subprocess.PIPE,
                                        text=True, check=True, timeout=12)
                example = re.search(r"~~~console\n(.*?)~~~", (ROOT / doc).read_text(), re.DOTALL)
                self.assertEqual(result.stdout, example[1])

    def test_selection_and_rejection(self):
        source = "time_ns,b[1:0]\n0,00\n2,11\n"
        for bad in ["--width", "--width 0", "--width 1", "--width 513", "--width -1",
                    "--width 9 --width 8", "--until 1 --from 2", "--from 3",
                    "--reject-x", "--signals b,b[0]", "--signals missing", "--min-pulse 1"]:
            with self.subTest(bad=bad):
                failed = subprocess.run([EXE, "wave", "-", *bad.split()], input=source, text=True,
                                        capture_output=True, timeout=12)
                self.assertEqual(failed.returncode, 2)
                self.assertTrue(failed.stderr)
                self.assertFalse(failed.stdout)
        failed = subprocess.run([EXE, "wave", "-", "--until", "1"], input=source + "9,bad\n",
                                capture_output=True, text=True, timeout=12)
        self.assertEqual(failed.returncode, 2)
        self.assertFalse(failed.stdout)

    def test_short_pulse_in_long_held_trace(self):
        maximum = 2**64 - 1
        result = subprocess.run([EXE, "wave", "-", "--until", str(maximum), "--width", "2"],
                                input="time_ns,pulse\n0,0\n1,1\n2,0\n",
                                text=True, capture_output=True, check=True, timeout=10)
        self.assertIn("pulse  |*_|\n", result.stdout)
        self.assertIn(f"{2**63} ns per column", result.stdout)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
