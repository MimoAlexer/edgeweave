"""CSV-defined fault grading and timestamp-preserving compaction."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = 2**64 - 1
NET = "input x 0011\ngate y NOT x\ngate zero XOR y y\nprobe y\n"
HEADER = "site,stuck_at,detecting_times,first_time_ns\n"
BUS = f"""time_ns,drive.x[3:2],drive.x[1:0],expect.y[3:2],expect.y[1:0]
20,,00,,11
0,01,,10,
{MAX},,11,,00
0,,10,,
10,11,,,
30,,,00,
"""
COMPRESSED = f"""time_ns,drive.x[3:0],expect.y[3:2],expect.y[1:0]
0,0110,10,
20,1100,,11
30,1100,00,
{MAX},1111,,00
"""


class Grade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave sparse vectors ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.net = self.root / "top.ew"
        self.net.write_text(NET)

    def grade(self, vectors, *opts, code=0, command="faults"):
        p = subprocess.run([EXE, command, self.net, "--vectors", "-", *opts],
                           text=True, capture_output=True, input=vectors, timeout=10)
        self.assertEqual(p.returncode, code, (opts, p.stderr))
        if code:
            self.assertEqual(p.stdout, "")
        return p

    def test_shuffled_time_coalescence_and_bus_blanks(self):
        p = self.grade(BUS, "--sites", "y", "--stats")
        self.assertIn("cases=5 sites=4 faults=8 detected=7 undetected=1", p.stderr)
        self.assertEqual(p.stdout, HEADER + f"""y[3],0,1,0
y[3],1,1,30
y[2],0,0,
y[2],1,2,0
y[1],0,1,20
y[1],1,1,{MAX}
y[0],0,1,20
y[0],1,1,{MAX}
""")
        compact = self.grade(BUS, "--sites", "y", "--compact").stdout
        self.assertEqual(compact, COMPRESSED)
        self.grade(compact, "--quiet", command="run")
        self.assertEqual(self.grade(compact, "--sites", "y").stdout, p.stdout)
        self.assertEqual(self.grade(BUS, "--signals", "y[3]", "--sites", "y[3]").stdout,
                         HEADER + "y[3],0,1,0\ny[3],1,4,10\n")

    def test_drive_only_and_empty_check_columns(self):
        data = "time_ns,x,y\n5,0000,\n6,1111,\n"
        p = self.grade(data, "--sites", "y[0]")
        self.assertEqual(p.stdout, HEADER + "y[0],0,1,5\ny[0],1,1,6\n")
        p = self.grade(data, "--compact", "--sites", "y[0]")
        self.assertEqual(p.stdout, "time_ns,drive.x[3:0],expect.y[3:0]\n5,0000,1111\n6,1111,0000\n")
        self.grade(p.stdout, "--quiet", command="run")

    def test_inputs_as_observers_and_no_variables(self):
        self.net.write_text("input a 0\n")
        data = "time_ns,a,expect.a\n20,1,1\n12,,0\n"
        p = self.grade(data)
        self.assertEqual(p.stdout, HEADER + "a,0,1,20\na,1,1,12\n")
        self.net.write_text("const v 0\ngate q NOT v\n")
        p = self.grade("time_ns,q\n12,1\n4,1\n", "--compact")
        self.assertEqual(p.stdout, "time_ns,expect.q\n4,1\n")
        self.grade(p.stdout, "--quiet", command="run")

    def test_inactive_columns_do_not_expand_the_fault_cone(self):
        self.net = ROOT / "examples/majority.ew"
        args = ["--sites", "vote", "--signals", "ab", "--stats"]
        base = self.grade("time_ns,a\n0,0\n1,1\n", *args, "--max-work", "7")
        blank = self.grade("time_ns,a,expect.vote\n0,0,\n1,1,\n", *args, "--max-work", "7")
        self.assertEqual((blank.stdout, blank.stderr), (base.stdout, base.stderr))
        checked = self.grade("time_ns,a,expect.vote\n0,0,0\n1,1,0\n", *args)
        self.assertIn("injections=0", checked.stderr)
        self.assertEqual(checked.stdout, base.stdout)
        p = self.grade("time_ns,a,expect.vote,expect.ab\n0,0,,0\n1,1,,0\n", "--compact", "--sites", "ab")
        self.assertEqual(p.stdout, "time_ns,drive.a,drive.b,drive.c,expect.vote,expect.ab\n0,0,0,0,,0\n")
        self.grade(p.stdout, "--quiet", command="run")

    def test_bad_expectation_on_an_unselected_wire(self):
        data = "time_ns,x,zero[2]\n25,0001,1\n"
        for mode in ([], ["--quiet"], ["--compact"]):
            p = self.grade(data, "--signals", "y", *mode, code=1)
            self.assertIn("-:line 2: at 25 ns, expected zero[2]=1, got 0", p.stderr)
        late = "time_ns,y\n" + "".join(f"{i},1100\n" for i in range(130)) + "500,xx11\n"
        p = self.grade(late, "--compact", code=1)
        self.assertIn("line 132: at 500 ns", p.stderr)
        p = self.grade("time_ns,x,y\n2,011x,100x\n", "--sites", "y[0]")
        self.assertEqual(p.stdout, HEADER + "y[0],0,0,\ny[0],1,0,\n")

    def test_malformed_vectors_and_bounds(self):
        for args in (["--vectors", "other.csv"], ["--ternary"], ["--inputs", "x"],
                     ["--max-cases", "4"], ["--signals", "ghost"], ["--max-work", "2"]):
            with self.subTest(args=args):
                self.grade(BUS, *args, code=2)
        self.grade(BUS, "--max-cases", "5")
        for data in ("time_ns,x\n", "time_ns,x\n0,00\n", "time_ns,y,y\n0,1111,1111\n",
                     "time_ns,x\n4,1000\n4,1000\n", "time_ns,x\n5,\n"):
            with self.subTest(data=data):
                self.grade(data, code=2)
        for suffix in ("until 30", "at 2 x 1000", "expect 3 y 0101"):
            self.net.write_text(NET + suffix)
            self.grade(BUS, code=2)
        p = subprocess.run([EXE, "faults", "-", "--vectors", "-"], input=NET, text=True,
                           capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 2)
        self.assertIn("stdin", p.stderr)

    def test_wide_fixed_inputs_do_not_require_enumeration(self):
        width = 256
        self.net.write_text(f"input w {'0' * width}\ngate y BUF w\nprobe y\n")
        data = "time_ns,w[255],y[255]\n" + "".join(f"{i*5},{i%2},{i%2}\n" for i in range(129))
        p = self.grade(data, "--sites", "w[255]")
        self.assertEqual(p.stdout, HEADER + "w[255],0,64,5\nw[255],1,65,0\n")
        replay = self.grade(data, "--compact", "--sites", "w[255]").stdout
        self.assertEqual(replay.splitlines()[1:], [f"0,{'0'*width},0", f"5,1{'0'*(width-1)},1"])
        self.grade(replay, "--quiet", command="run")

    def test_regrade_full_adder_examples(self):
        self.net = ROOT / "examples/ripple8.ew"
        data = (ROOT / "examples/ripple_tests.csv").read_text()
        p = self.grade(data, "--stats", "--compact")
        self.assertEqual(p.stdout, data)
        self.assertIn("faults=188 detected=185 undetected=3", p.stderr)
        p = self.grade(data, "--signals", "result[8]", "--stats", "--quiet")
        self.assertIn("faults=188 detected=40 undetected=148", p.stderr)
        p = self.grade((ROOT / "examples/ripple.csv").read_text(), "--stats")
        self.assertIn("faults=188 detected=167 undetected=21", p.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
