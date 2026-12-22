"""Check register-bank controls, boundaries, aliases and structural reports."""

import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

PREFIX = """input ra 0
input wa 1
input data 10
input we 1
clock tick 5
"""

CROSSING = """clock launch 3
clock wrclk 5
clock sample 7
input bit 0
input source 01
input row 0
dff wr row launch init 0 after 4
dff data source launch init 00 after 3
dff ena bit launch init 1 after 2
ram y row wr data ena wrclk init 00 11 after 2
dff result y sample init 00
"""


class RamEdges(unittest.TestCase):
    def cli(self, command, design, *args, status=0):
        result = subprocess.run([EXE, command, "-", *args], input=design, text=True,
                                capture_output=True, timeout=12)
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertTrue(result.stderr.strip())
            self.assertEqual(result.stdout, "")
        return result

    def test_crossing_paths(self):
        result = self.cli("crossings", CROSSING, "--signals", "y[1]", "--stats")
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual([row["path"] for row in rows],
                         [f"{pin} -> y@{i}[1].{name}" for i in (0, 1)
                          for pin, name in [("data[1]", "D"), ("ena", "EN"), ("wr", "EN")]])
        self.assertIn("receivers=2 crossings=6 violations=0", result.stderr)
        outgoing = self.cli("crossings", CROSSING, "--from", "wrclk", "--min-stages", "2", status=1)
        rows = list(csv.DictReader(io.StringIO(outgoing.stdout)))
        self.assertEqual([r["path"] for r in rows],
                         [f"y@{row}[{i}] -> y[{i}] -> result[{i}].D"
                          for i in (0, 1) for row in (0, 1)])

    def test_capture_endpoints(self):
        result = self.cli("timing", CROSSING, "--captures", "--signals", "y", "--budget", "3",
                          "--top", "1", "--stats", status=1)
        self.assertIn("capture,y@0[0],wr,launch,wrclk,4,0,wr -> y@0[0].EN", result.stdout)
        self.assertIn("endpoints=4", result.stderr)
        self.assertIn("violations=4", result.stderr)
        read = self.cli("timing", CROSSING, "--signals", "y[0]")
        self.assertIn("probe,y[0],row,,,2,1,row -> y[0]", read.stdout)
        self.cli("timing", CROSSING, "--captures", "--signals", "y[1],y", status=2)
        self.cli("crossings", CROSSING, "--signals", "y@1[0]", status=2)

    def test_feedback_and_held_output(self):
        design = """clock tick 2
input addr 0
input we 1
ram out addr addr next we tick init 00 10
input one 01
gate next ADD out one
probe out
at 10 addr 1
at 14 we 0
expect 2 out 01
expect 6 out 10
expect 10 out 11
expect 14 out 11
until 14
"""
        self.assertEqual(self.cli("run", design).stdout,
                         "time_ns,out[1:0]\n0,00\n2,01\n6,10\n10,11\n")

    def test_bad_memory(self):
        base = "ram q ra wa data we tick init 00 01"
        malformed = [base.replace("init", "initial"), base + " 10",
                     base.replace("00 01", "00"), base.replace("01", "0x1"),
                     base.replace("01", "0z"), base.replace(" wa ", " data "),
                     base.replace(" ra ", " data "), base.replace(" data ", " ra "),
                     base.replace(" we ", " data "), base.replace(" tick ", " data "),
                     base.replace(" tick ", " missing "), base.replace(" we ", " missing "),
                     base.replace(" tick ", " data[2] "), base.replace(" we ", " data[2] "),
                     base.replace(" we ", " q[0] ") + "\nat 2 q[1] 0",
                     base.replace(" ra ", " q[1] ") + " after 2",
                     base.replace(" tick ", " q[1] "), base + " after -1",
                     base + " after 1 more", base + "\nprobe q@0",
                     base + "\ninput q 0", base + "\nat 1 q 01",
                     base.replace("00 01", "0 " * 512),
                     base.replace("00 01", ("1" * 65 + " ") * 2)]
        for item in malformed:
            for command in ("check", "run"):
                with self.subTest(item=item[:90], command=command):
                    self.cli(command, PREFIX + item + "\nuntil 10\n", status=2)

    def test_address_slices_and_clock_input(self):
        design = """input pins 0000
input data 01
ram q pins[3] pins[2] data pins[1] pins[0] init 11 00
at 0 pins 1111
at 1 pins 1110
at 2 pins 1111
at 3 pins 0000
expect 0 q 00
expect 2 q 01
expect 3 q 11
probe q
"""
        self.assertEqual(self.cli("run", design).stdout,
                         "time_ns,q[1:0]\n0,00\n2,01\n3,11\n")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
