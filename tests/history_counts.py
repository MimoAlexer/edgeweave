"""Exact counts at short and long horizons, checked via the CLI."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
FILTER = (ROOT / "examples/button_memory.ew").read_text()
PATCH = f"freeze={ROOT / 'examples/wrap.hex'}"
FAIR = f"flip={ROOT / 'examples/fair.hex'}"
MAX = (1 << 64) - 1
BASE = "clock tick 1\ninput a 0\ndff q a tick init 0\nsample_known q a\n"


class Histories(unittest.TestCase):
    def cli(self, net, *args, status=0):
        p = subprocess.run([EXE, "histories", "-", *args], input=net, text=True,
                           capture_output=True, timeout=15)
        self.assertEqual(p.returncode, status, p.stderr)
        if status != 0:
            self.assertEqual(p.stdout, "")
        return p

    def rows(self, net, depth, *args):
        p = self.cli(net, "--depth", str(depth), *args)
        rows = [{k: int(v) for k, v in row.items()} for row in csv.DictReader(io.StringIO(p.stdout))]
        self.assertEqual(len(rows), depth+1)
        for n, row in enumerate(rows):
            self.assertEqual(row["depth"], n)
            self.assertEqual(row["total"], row["passing"] + row["uncovered"] + row["failed"])
        return rows

    def test_failure_prefixes(self):
        design = (ROOT / "examples/debounce.ew").read_text()
        rows = self.rows(design, 64, "--image", PATCH)
        self.assertEqual(rows[31]["failed"], 0)
        self.assertEqual(rows[32]["failed"], 1)
        self.assertEqual(rows[33]["failed"], 3)
        self.assertEqual(rows[33]["new_failures"], 1)
        self.assertEqual(rows[64]["total"], 1 << 64)
        self.assertEqual(rows[64]["failed"], 73014444032)
        self.assertEqual(rows[64]["new_failures"], 1 << 31)
        for a, b in zip(rows, rows[1:]):
            self.assertEqual(2*a["failed"] + b["new_failures"], b["failed"])

    def test_persistent_source(self):
        for patch, stay in (([], 15), (["--image", FAIR], 8)):
            good = self.rows(FILTER, 64, *patch)
            bad = self.rows(FILTER, 64, *patch, "--image", PATCH)
            self.assertTrue(all(r["failed"] == 0 for r in good))
            self.assertEqual(bad[32]["failed"], 8*stay**31)
            self.assertEqual(bad[32]["total"], 16**32)
            # The first drop at 64 must be preceded by a low at 32.
            self.assertEqual(bad[64]["new_failures"], (16**32//2)*(16-stay)*stay**31)

    def test_many_guards_one_history(self):
        head = "clock clk 3\ninput b 0\ndff q q clk init 0\ngate inv NOT b\n"
        rules = "sampled q b 0 when inv\n" + "sample_known q q\n" * 128 + "sampled q b 1 when b\n"
        rows = self.rows(head+rules, 160)
        for i, row in enumerate(rows[1:], 1):
            self.assertEqual(row["uncovered"], 2)
            self.assertEqual(row["passing"], 2**i-2)

    def test_coverage_and_counts(self):
        one = self.rows((ROOT / "examples/one_shot.ew").read_text(), 20)
        self.assertTrue(all(r["total"] == r["uncovered"] for r in one))
        seq = self.rows((ROOT / "examples/serial_majority.ew").read_text(), 12)
        self.assertEqual([r["passing"] for r in seq[-4:]], [0, 16, 80, 298])
        self.assertEqual(seq[-1]["failed"], 0)

    def test_constant_path_large_counts(self):
        net = "clock tick 2\ninput a 0000000\ndff q q tick init 1\nsampled q q 1\n"
        rows = self.rows(net, 155)
        self.assertEqual(rows[-1]["passing"], 128**155)
        self.assertEqual(rows[-1]["uncovered"], 0)
        p = self.cli(net, "--depth", "155", "--stats", "--quiet")
        self.assertEqual(p.stdout, "")
        self.assertIn(f"passing={128**155} ", p.stderr)
        self.assertIn("peak_states=1 transitions=19840 ", p.stderr)

    def test_fixed_and_slices(self):
        net = "clock tick 2\ninput a 10\ndff q a tick init 00\nsampled q a 1?\n"
        fixed = self.rows(net, 11, "--fixed")
        self.assertTrue(all(r["passing"] == 1 for r in fixed[1:]))
        rows = self.rows(net, 22, "--inputs", "a[0]", "--ternary")
        self.assertEqual(rows[-1]["passing"], 3**22)
        rows = self.rows(net, 22, "--inputs", "a[1]", "--ternary")
        self.assertEqual(rows[-1]["passing"], 1)
        self.assertEqual(rows[-1]["new_failures"], 2)

    def test_zero_and_maximum_depth(self):
        self.assertEqual(self.rows(BASE, 0)[0]["uncovered"], 1)
        p = self.cli(BASE, "--fixed", "--depth", "65536", "--quiet", "--stats")
        self.assertIn("depth=65536 time_ns=131071", p.stderr)
        net = BASE.replace("tick 1", f"tick 2 first {MAX}")
        self.assertEqual(self.rows(net, 1)[-1]["time_ns"], MAX)
        self.cli(net, "--depth", "2", status=2)
        self.cli(net + f"until {MAX-1}\n", "--depth", "1", status=2)

    def test_errors(self):
        for options in ([], ["--depth", "-1"], ["--depth", "65537"], ["--depth", "0", "--depth", "4"],
                        ["--depth", "1", "--cover"], ["--depth", "4", "--signals", "q"],
                        ["--depth", "5", "--max-transitions", "17"], ["--depth", "3", "--max-states", "1"],
                        ["--depth", "3", "--inputs", "a", "--fixed"], ["--depth", "1", "--inputs", "q"]):
            with self.subTest(args=options):
                self.cli(BASE, *options, status=2)
        for net in [BASE.replace("init 0", "init 0 after 1"), BASE.split("sample_known")[0],
                    BASE+"at 2 a 0\n", BASE+"expect 1 q 0\n", BASE+"clock c 1\n"]:
            self.cli(net, "--depth", "3", status=2)
        wide = BASE.replace("input a 0", "input a 00000").replace("init 0", "init 00000")
        limit = self.cli(wide, "--depth", "65536", status=2)
        self.assertIn("growth budget", limit.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
