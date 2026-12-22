"""Capture phase CLI and study boundary tests."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
DEMO = EX / "hidden.ew"
MAX = 2**64-1


class Snapshots(unittest.TestCase):
    def capture(self, *args, path=DEMO, text=None, code=0):
        p = subprocess.run([EXE, "capture", path, *args], input=text, text=True,
                           capture_output=True, timeout=20)
        self.assertEqual(p.returncode, code, p.stderr)
        if code:
            self.assertTrue(p.stderr.strip())
        if code == 2 or "--quiet" in args:
            self.assertEqual(p.stdout, "")
        return list(csv.reader(io.StringIO(p.stdout))), p.stderr

    def test_guide_sample_and_hidden_filter(self):
        rows, log = self.capture("--register", "seen", "--stats", "--fail-on-hidden",
                                 "--only-hidden", code=1)
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0], ["time_ns", "@phase", "d", "launch", "skew", "seen"])
        self.assertEqual([r[0] for r in rows[1::3]], ["2", "6", "14"])
        self.assertIn("edges=4 hidden_edges=3 hidden_bits=3 rows=9 checks=5 failures=0", log)
        for phase, value in (("prior", "0"), ("sample", "1"), ("settled", "0")):
            rows, _ = self.capture("--register", "seen", "--from", "6", "--phase", phase,
                                   "--signals", "skew", "--only-hidden")
            self.assertEqual(rows, [["time_ns", "skew"], ["6", value], ["14", value]])
        rows, _ = self.capture("--register", "seen", "--signals", "seen", "--phase", "all",
                               "--only-hidden", "--fail-on-hidden")
        self.assertEqual(rows, [["time_ns", "@phase", "seen"]])

    def test_whole_words_images_and_snapshots(self):
        cmd = ["--register", "pc[2:1]", "--phase", "sample", "--stats", "--signals", "instruction,pc",
               "--image", f"instruction={EX / 'skip.hex'}", "--vectors", "-",
               "--delay", "instruction=0:2", "--case", "1"]
        rows, info = self.capture(*cmd, text=(EX / "skip.csv").read_text(), path=EX / "cpu.ew")
        self.assertEqual(rows[0], ["time_ns", "instruction[7:0]", "pc[2:0]"])
        self.assertIn("register=pc[2:1] clock=tick edge=rising", info)
        self.assertTrue(all(len(r[1]) == 8 and len(r[2]) == 3 for r in rows[1:]))
        self.assertEqual(rows[1][0], "5")

    def test_inclusive_max_time_and_no_events(self):
        net = f"input d 0\nclock t {MAX}\ndff q d t init 0\nat {MAX} d 1\nuntil {MAX}\n"
        rows, _ = self.capture("--register", "q", "--signals", "d,q", "--from", str(MAX),
                               path="-", text=net)
        self.assertEqual(rows[1:], [[str(MAX), phase, *values] for phase, values in
                                    [("prior", "00"), ("sample", "10"), ("settled", "11")]])
        rows, stats = self.capture("--register", "q", "--until", "0", "--stats",
                                   "--phase", "sample", path="-", text=net)
        self.assertEqual(rows, [["time_ns", "d", "t", "q"]])
        self.assertIn("edges=0 hidden_edges=0 hidden_bits=0 rows=0", stats)

    def test_register_is_selected_by_pin_and_edge(self):
        net = """clock tick 3
input phase 1
dff q phase tick init 0 edge falling after 2
dff r q tick init 0
until 13
"""
        rows, stats = self.capture("--register", "q", "--signals", "phase,q,r", "--stats",
                                   path="-", text=net)
        self.assertEqual(rows[0], ["time_ns", "@phase", "phase", "q", "r"])
        self.assertEqual(rows[3], ["6", "settled", "1", "0", "0"])
        self.assertEqual(rows[4], ["12", "prior", "1", "1", "1"])
        self.assertIn("edge=falling edges=2", stats)

    def test_invalid_selection_flags_and_earlier_expectations(self):
        for flags in ([], ["--register", "skew"], ["--register", "seen", "--register", "seen"],
                      ["--register", "seen", "--phase", "bad"], ["--register", "missing"],
                      ["--register", "seen", "--signals", "d,d"], ["--register", "seen", "--from", "17"],
                      ["--register", "seen", "--only-hidden", "--only-hidden"],
                      ["--register", "seen", "--phase", "sample", "--phase", "all"],
                      ["--register", "seen", "--max-slots", "0"]):
            with self.subTest(flags=flags):
                self.capture(*flags, code=2)
        _, info = self.capture("--register", "seen", "--quiet", "--from", "14",
                               path="-", text=DEMO.read_text().replace("expect 2 seen 1", "expect 2 seen 0"),
                               code=1)
        self.assertIn("at 2 ns, expected seen=0", info)
        self.capture("--register", "seen", "--vectors", "-", text=DEMO.read_text(), path="-", code=2)

    def test_experiment_and_replay(self):
        cmd = [sys.executable, ROOT / "tools/capture_study.py", EXE, "--cycles", "4"]
        output = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=15)
        self.assertIn("256 binary input histories across 1,024 register samples", output.stdout)
        net = subprocess.run([*cmd, "--history", "108"], check=True, capture_output=True,
                             text=True, timeout=15).stdout
        rows, log = self.capture("--register", "seen", "--only-hidden", "--stats", text=net, path="-")
        self.assertEqual([r[0] for r in rows[1::3]], ["2", "6"])
        self.assertIn("edges=4 hidden_edges=2 hidden_bits=2", log)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
