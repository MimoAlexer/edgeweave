"""Edge cases for the streaming CSV selector and event sampler."""
import subprocess
import sys
import unittest


TRACE = """time_ns,b[0],b[4],b[3],b[2],en,c
0,1,x,1,0,1,1
3,1,x,1,0,0,0
4,1,x,1,0,x,x
6,1,x,1,0,1,1
8,1,x,1,0,1,0
9,1,0,0,0,0,1
12,1,0,0,0,1,1
"""
MAX = str(2**64-1)


class SamplingLimits(unittest.TestCase):
    def sample(self, *args, source=TRACE, status=0):
        result = subprocess.run([EXE, "sample", "-", *args], input=source,
                                capture_output=True, text=True, timeout=4)
        self.assertEqual(result.returncode, status, (args, result))
        return result

    def test_group_gaps_and_gate_reopening(self):
        self.assertEqual(self.sample("--signals", "b", "--when", "en").stdout,
                         "time_ns,b[4:2],b[0]\n0,x10,1\n6,x10,1\n12,000,1\n")
        self.assertEqual(self.sample("--signals", "b[0],b[3:2]").stdout,
                         "time_ns,b[0],b[3:2]\n0,1,10\n9,1,00\n")
        self.assertEqual(self.sample().stdout, TRACE)

    def test_inclusive_edges(self):
        args = ("--clock", "c", "--signals", "b[3],en")
        self.assertEqual(self.sample(*args, "--when", "en", "--from", "9", "--before").stdout,
                         "time_ns,b[3],en\n9,1,1\n")
        self.assertEqual(self.sample(*args, "--when", "en").stdout, "time_ns,b[3],en\n")
        self.assertEqual(self.sample(*args, "--edge", "change", "--from", "3",
                                     "--until", "8", "--relative").stdout,
                         "time_ns,b[3],en\n0,1,0\n1,1,x\n3,1,1\n5,1,1\n")

    def test_bad_arguments_and_unseen_suffix(self):
        for args in (("--signals", "b,b[3]"), ("--signals", "b[4:0]"),
                     ("--clock", "b"), ("--when", "b"), ("--every", "0"),
                     ("--clock", "c", "--every", "2"), ("--before",), ("--edge", "change"),
                     ("--clock", "c", "--edge", "either"), ("--max-rows", "0"),
                     ("--clock", "c", "--from", "13"), ("--from", "4", "--until", "2"),
                     ("--quiet", "--max-rows", "3"), ("--relative", "--relative")):
            with self.subTest(args=args):
                self.assertTrue(self.sample(*args, status=2).stderr)
        self.sample("--quiet", "--until", "1", source=TRACE+"13,0,0,0,0,0,z\n", status=2)

    def test_unsigned_boundary_and_counts(self):
        source = "time_ns,y\n0,0\n" + MAX + ",1\n"
        args = ("--every", "1", "--max-rows", MAX, "--quiet", "--stats")
        self.assertIn("--max-rows", self.sample(*args, source=source, status=2).stderr)
        report = self.sample(*args, "--from", "1", source=source)
        self.assertEqual(report.stdout, "")
        self.assertIn("rows="+MAX, report.stderr)
        self.assertEqual(self.sample("--every", MAX, source=source).stdout, source)
        self.assertEqual(self.sample("--clock", "y", "--from", MAX, "--relative",
                                     "--before", source=source).stdout, "time_ns,y\n0,0\n")
        late = str(int(MAX)-2)
        self.assertEqual(self.sample("--every", "5", "--from", late, "--relative",
                                     source=source).stdout, "time_ns,y\n0,0\n")


if __name__ == "__main__":
    EXE = sys.argv.pop(1)
    unittest.main()
