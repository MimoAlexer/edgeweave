"""Control-port diagnostics, timing and crossing interactions."""

import csv
from pathlib import Path
import subprocess
import sys
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CONTROL_NET = """clock a 2
clock b 3
input data 1
dff sender data a init 0 after 4
gate valid BUF sender after 3
gate clear NOT sender after 2
dff x data b init 0 enable valid reset clear 1
dff y data b init 0 reset clear 1
dff z data b init 0 reset sender 1 enable sender
"""


class ControlEdges(unittest.TestCase):
    def execute(self, net, command, *args, status=0):
        p = subprocess.run([EXE, command, "-", *args], text=True, capture_output=True,
                           input=net, timeout=10)
        self.assertEqual(p.returncode, status, p.stderr)
        if status:
            self.assertTrue(p.stderr)
        return p

    def rows(self, net, command, *args):
        r = self.execute(net, command, *args)
        return list(csv.DictReader(r.stdout.splitlines()))

    def test_captures_include_enable_and_reset(self):
        rows = self.rows(CONTROL_NET, "timing", "--captures", "--signals", "x,y,z")
        self.assertEqual([(r["endpoint"], r["delay_ns"], r["path"]) for r in rows], [
            ("x", "7", "sender -> valid -> x.EN"),
            ("y", "6", "sender -> clear -> y.RESET"),
            ("z", "4", "sender -> z.EN"),
        ])
        self.execute(CONTROL_NET, "timing", "--captures", "--budget", "6", status=1)

    def test_distinct_crossing_sources(self):
        rows = self.rows(CONTROL_NET, "crossings", "--from", "a", "--to", "b")
        self.assertEqual([r["path"] for r in rows], [
            "sender -> valid -> x.EN", "sender -> clear -> y.RESET", "sender -> z.EN",
        ])
        self.assertEqual(len(rows), 3)

    def test_sample_chain_boundaries(self):
        prefix = """clock a 1
clock b 2
input data 1
dff src data a init 0
dff r0 src b init 0
dff r1 r0 b init 0 """
        for extra in ["edge falling", "enable data", "reset data 1",
                      "\ndff r2 data b init 0 enable r0"]:
            with self.subTest(extra=extra):
                row, = self.rows(prefix + extra, "crossings", "--signals", "r0")
                self.assertEqual(row["sample_stages"], "1")

    def test_control_demo(self):
        net = (EXAMPLES / "controls.ew").read_text()
        rows = self.rows(net, "run")
        levels = {r["time_ns"]: r for r in rows}
        for t, bits in [(8, "0000"), (10, "1011"), (14, "1011"), (18, "0101"),
                        (22, "0111"), (26, "011x"), (30, "01xx"), (34, "0101"), (38, "1110")]:
            self.assertEqual(levels[str(t)]["q[3:0]"], bits)
            self.assertEqual(levels[str(t)]["observed[3:0]"], bits)

    def test_reject_bad_control_declarations(self):
        design = "input d 01\ninput c 0\ndff q d c init 00 "
        cases = ["edge", "edge both", "edge rising edge falling", "enable",
                 "enable c enable c", "enable unknown", "enable d", "reset c",
                 "reset d 00", "reset missing 00", "reset c 1", "reset c z1",
                 "reset c 00 reset c 11", "after 0 after 5", "after -2",
                 "edge falling async c", "enable d[2]", "reset d[2] 00"]
        for options in cases:
            with self.subTest(options=options):
                result = self.execute(design + options, "check", status=2)
                self.assertIn("line 3", result.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
