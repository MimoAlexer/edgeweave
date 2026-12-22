"""Window endpoints, diagnostics, quiet signals and sparse scheduling."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MAX = 2**64 - 1


class WindowEdges(unittest.TestCase):
    def cli(self, net, *options, status=0, command="run"):
        result = subprocess.run([EXE, command, "-", *options], input=net, text=True,
                                timeout=15, capture_output=True)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertTrue(result.stderr)
        return result

    def test_demo(self):
        net = (EXAMPLES / "windows.ew").read_text()
        result = self.cli(net, "--stats")
        self.assertIn("until_ns=16", result.stderr)
        self.assertIn("checks=9 failures=0", result.stderr)
        self.assertEqual(result.stdout, "time_ns,launch,pair[1:0]\n0,0,0x\n1,1,0x\n3,1,00\n"
                                        "5,1,10\n7,0,10\n8,0,11\n11,0,01\n14,0,00\n")

    def test_deadline_and_endpoint(self):
        net = """input a 0
at 5 a 1
at 7 a x
always 3 5 a 0
eventually 1 4 a 1
eventually 1 5 a 1
known 3 7 a
always 7 7 a x
known 1 6 a
"""
        with tempfile.TemporaryDirectory() as folder:
            vcd = Path(folder) / "failing.vcd"
            result = self.cli(net, "--stats", "--vcd", vcd, status=1)
            self.assertTrue(vcd.read_text().endswith("#7\nx!\n"))
            self.assertIn("line 4: at 5 ns, a must stay 0", result.stderr)
            self.assertIn("line 5: at 4 ns, a never matched 1", result.stderr)
            self.assertIn("line 7: at 7 ns, a contains x", result.stderr)
            self.assertIn("checks=6 failures=3", result.stderr)
            self.assertEqual(result.stdout, "time_ns,a\n0,0\n5,1\n7,x\n")

    def test_sparse_and_held(self):
        net = f"""input a 10x1
always 0 {MAX} a ?0x?
eventually {MAX - 2} {MAX - 1} a[2:1] 0x
known {MAX} {MAX} a[0]
"""
        result = self.cli(net, "--max-slots", "4", "--stats")
        self.assertIn("slots=4 ", result.stderr)
        self.assertIn("checks=3 failures=0", result.stderr)
        self.assertEqual(result.stdout, "time_ns,a[3:0]\n0,10x1\n")

    def test_transient_not_sampled(self):
        net = """clock clk 2
input a 0
dff q a clk init 0
gate transient XOR a q
at 2 a 1
at 6 a 0
always 0 10 transient 0
eventually 2 6 transient 1
probe q
"""
        result = self.cli(net, "--stats", status=1)
        self.assertIn("checks=2 failures=1", result.stderr)
        self.assertIn("transient never matched 1", result.stderr)

    def test_validation(self):
        for line in ["known 1 2", "known 2 1 a", "known 0 2 a 0", "always 0 5 a",
                     "always 1 2 a x", "eventually 2 3 a ?z", "eventually -1 3 a 01",
                     "always 1 5 missing 1", "known 1 2 a[2]", "always 1 8 a 11\nuntil 7"]:
            with self.subTest(line=line):
                self.cli("input a 01\n" + line + "\n", status=2, command="check")
        self.cli("input a 01\nknown 0 3 a\n", "--until", "2", status=2)

    def test_many_overlaps_one_failure_per_check(self):
        net = "input a 1\n" + "always 3 9 a 0\n" * 200
        net += "at 6 a 0\nat 8 a 1\n"
        result = self.cli(net, "--quiet", "--stats", status=1)
        self.assertEqual(result.stderr.count("a must stay"), 20)
        self.assertIn("checks=200 failures=200", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
