"""Check compilation of ROMs through graph, trace and timing interfaces."""

import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class TableEdges(unittest.TestCase):
    def invoke(self, design, *options, command="run", status=0):
        result = subprocess.run([EXE, command, "-", *options], input=design, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_partial_address_and_visibility(self):
        net = """rom q[3:0] bus[2:1] 0101 1101 1110 1111
input bus 1000
at 3 bus 10x0
at 6 bus 1xx0
at 9 bus 1110
"""
        with tempfile.TemporaryDirectory() as temp:
            vcd = Path(temp) / "test.vcd"
            result = self.invoke(net, "--vcd", vcd)
            self.assertEqual(result.stdout, "time_ns,q[3:0],bus[3:0]\n0,0101,1000\n"
                                            "3,x101,10x0\n6,x1xx,1xx0\n9,1111,1110\n")
            self.assertEqual(vcd.read_text().count("$var "), 2)
            self.assertIn("b1111 ", vcd.read_text())
            self.assertIn("2 signals, 2 probes", self.invoke(net, command="check").stdout)

    def test_address_timing_and_clock_crossing(self):
        net = """clock a 3
clock b 5
input next 01
dff addr next a init 00 after 2
rom q addr 0 1 1 0 after 4
dff y q b init 0
probe q
until 30
"""
        result = self.invoke(net, "--captures", "--signals", "y", "--budget", "6",
                             command="timing")
        records = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["delay_ns"], "6")
        self.assertEqual(records[0]["path"], "addr[0] -> q -> y.D")
        crossing = self.invoke(net, command="crossings")
        rows = list(csv.DictReader(io.StringIO(crossing.stdout)))
        self.assertEqual([row["path"] for row in rows],
                         ["addr[0] -> q -> y.D", "addr[1] -> q -> y.D"])

    def test_invalid_connections(self):
        for net, why in [
                ("input a 00\nrom q a 1 0", "width mismatch"),
                ("input a 1\nrom q[1:0] a 1 0", "width mismatch"),
                ("input a 001\nrom q a[2:0] 1 0 0 1", "width mismatch"),
                ("rom q q 0 1 after 2", "combinational cycle"),
                ("rom q addr 0 1 0 1\ngate addr CAT q q", "combinational cycle"),
                ("input a 1\nrom q a 1 0\ndff y a q init 0", "clock source"),
                ("input a 1\nrom q a 1 0\nat 2 q 0", "only inputs"),
                ("input a 1\nrom q a 1 0\ninput q 0", "multiple drivers"),
                ("input a 0\nrom q a 0 1 after 0 after 3", "memory")]:
            for command in ("check", "run"):
                with self.subTest(net=net, command=command):
                    result = self.invoke(net, command=command, status=2)
                    self.assertIn(why, result.stderr)
                    self.assertEqual(result.stdout, "")

    def test_capacity_before_expansion(self):
        image = ("0" * 2048 + " ") * 1024
        net = "input a 0000000000\nrom q a " + image
        failed = self.invoke(net, command="check", status=2)
        self.assertIn("2000000 primitive nodes", failed.stderr)
        failed = self.invoke("input a 0\nrom q a " + "0 " * 65537, command="check", status=2)
        self.assertIn("65536", failed.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
