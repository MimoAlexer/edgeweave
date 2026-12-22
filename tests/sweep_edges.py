"""Boundaries, validation, analytic handoff model and exact sample counts."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MUX = ROOT / "examples/mux_hazard.ew"
MAX = 2**64 - 1
MODEL = """input a 0
const c 0
rom b a 00 11
clock tick 2
dff q b tick init 00
at 5 a 1
probe a
until 8
"""


class Edges(unittest.TestCase):
    def sweep(self, *args, data=MODEL, path="-", code=0):
        result = subprocess.run([EXE, "sweep", path, *args], text=True, input=data,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, f"{args} {result.stderr}")
        if code == 2:
            self.assertTrue(result.stderr.strip())
        return result

    def test_invalid_axes(self):
        for spec in ("", "=1", "q", "q=", "q=-1", "q=1:0", "q=1:2:0", "q=1:2:3:4",
                     "q=1::2", "q=1:", "q=1:1:", "q=+1", "tick=0", "tick=0:1",
                     "a=1", "c=0", "missing=1", "q[2]=1", "q[0:1]=1", "b=1.2",
                     "q=0:65536", f"q={MAX+1}", f"q=0:{MAX}", f"q=1:{MAX}:2"):
            with self.subTest(spec=spec):
                self.assertEqual(self.sweep("--delay", spec, code=2).stdout, "")
        for args in ((), ("--delay",), ("--delay", "b=1", "--delay", "b[0]=2"),
                     ("--delay", "q[1]=1", "--delay", "q=2"),
                     ("--delay", "q=0:2", "--delay", "tick=1:2", "--max-cases", "5"),
                     ("--delay", "q=0:4294967295", "--delay", "b=0:4294967295",
                      "--max-cases", str(MAX))):
            with self.subTest(args=args):
                self.assertEqual(self.sweep(*args, code=2).stdout, "")

    def test_option_errors(self):
        for args in (("--reject-x", "--reject-x"), ("--signals", "b,b[1]"),
                     ("--signals", "tick", "--signals", "q"), ("--signals", "missing"),
                     ("--vectors", "-"), ("--from", "9"), ("--until", "7", "--from", "8"),
                     ("--max-cases", "0"), ("--max-slots", "0"), ("--min-pulse", "0"),
                     ("--only-failures", "--only-failures"), ("--quiet", "--quiet"),
                     ("--unknown", "word"), ("--stats", "--stats")):
            with self.subTest(args=args):
                self.assertEqual(self.sweep("--delay", "q=1", *args, code=2).stdout, "")
        limited = self.sweep("--delay", "b=1:2", "--max-slots", "1", code=2)
        self.assertIn("sweep case 0", limited.stderr)
        self.assertIn("slot limit", limited.stderr)

    def test_sliced_rom_read_with_image_and_stdin_vectors(self):
        with tempfile.TemporaryDirectory() as folder:
            design, image = (Path(folder) / name for name in ("test.ew", "rom.hex"))
            design.write_text(MODEL, encoding="ascii")
            image.write_text("@1 2\n", encoding="ascii")
            p = self.sweep("--delay", "b[1]=1:2", "--delay", "b[0]=0", "--signals", "b",
                           "--stats", "--image", f"b={image}", "--vectors", "-", "--max-cases", "2",
                           path=design, data="time_ns,b\n6,10\n8,10\n", code=1)
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        self.assertEqual([(r["signal"], r["last"], r["high_samples"], r["x_samples"],
                           r["status"], r["checks"], r["failures"]) for r in rows],
                         [("b[1]", "1", "3", "1", "pass", "4", "0"),
                          ("b[0]", "0", "0", "0", "pass", "4", "0"),
                          ("b[1]", "1", "2", "2", "fail", "4", "1"),
                          ("b[0]", "0", "0", "0", "fail", "4", "1")])
        self.assertIn("cases=2 failed_cases=1 reported_cases=2 signals=2", p.stderr)

    def test_full_time_domain(self):
        design = f"input a 0\ngate b NOT a\nprobe b\nuntil {MAX}\n"
        p = self.sweep("--delay", f"b=0:{MAX}:{MAX}", "--max-cases", "2", data=design)
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        self.assertEqual([(r["delay.b"], r["high_samples"], r["x_samples"], r["last"])
                          for r in rows], [("0", str(MAX+1), "0", "1"), (str(MAX), "1", str(MAX), "1")])

    def test_filtering_preserves_indices_and_case_wide_status(self):
        p = self.sweep("--delay", "mux=6:8", "--from", "30", "--signals", "mux,sampled",
                       "--min-pulse", "8", "--only-failures", "--stats", path=MUX, code=1)
        self.assertIn("cases=3 failed_cases=2 reported_cases=2 signals=2 from_ns=30 until_ns=70", p.stderr)
        self.assertIn("2 of 3 sweep cases failed", p.stderr)
        self.assertEqual([(r["case"], r["signal"], r["short_pulses"], r["status"], r["failures"])
                          for r in csv.DictReader(io.StringIO(p.stdout))],
                         [(i, name, short, "fail", "0") for i in ("0", "1")
                          for name, short in (("mux", "1"), ("sampled", "0"))])
        q = self.sweep("--delay", "mux=7:8", "--from", "30", "--signals", "mux",
                       "--min-pulse", "7", "--only-failures", "--stats", path=MUX)
        self.assertEqual(len(q.stdout.splitlines()), 1)
        self.assertIn("cases=2 failed_cases=0 reported_cases=0", q.stderr)

    def test_handoff_model(self):
        out = subprocess.run([sys.executable, ROOT / "tools/hazard_study.py", EXE, "--quick"],
                             text=True, capture_output=True, timeout=30, check=True)
        self.assertIn("Checked 325 cases and 1,300 signal rows", out.stdout)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
