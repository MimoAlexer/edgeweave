"""Exercise per-path rule coverage through the native CLI."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "examples/serial_majority.ew"
ONE_SHOT = ROOT / "examples/one_shot.ew"
MAX = (1 << 64) - 1


class Cover(unittest.TestCase):
    def cover(self, net, *args, status=0):
        p = subprocess.run([EXE, "verify", "-", "--cover", "--stats", *args],
                           input=net, capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode, status, p.stderr)
        if status != 0:
            self.assertEqual(p.stdout, "")
        return p

    def test_stream(self):
        p = self.cover(WINDOWS.read_text())
        self.assertIn("result=covered depth=10 time_ns=95", p.stderr)
        self.assertIn("rules=8 best_covered=8", p.stderr)
        rows = list(csv.reader(io.StringIO(p.stdout)))
        self.assertEqual(rows[0], ["time_ns", "drive.serial", "expect.filtered"])
        stream = "".join(row[1] for row in rows[2:])
        self.assertEqual(stream, "0001011100")
        self.assertEqual({stream[i:i+3] for i in range(8)}, {f"{n:03b}" for n in range(8)})
        replay = subprocess.run([EXE, "run", WINDOWS, "--vectors", "-", "--until", "95",
                                 "--stats", "--quiet"], input=p.stdout, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertIn("checks=19 failures=0", replay.stderr)
        short = self.cover(WINDOWS.read_text(), "--depth", "9", status=1)
        self.assertIn("result=bounded depth=9", short.stderr)
        self.assertIn("best_covered=7", short.stderr)
        quiet = self.cover(WINDOWS.read_text(), "--quiet")
        self.assertEqual(quiet.stdout, "")
        self.assertEqual(quiet.stderr, p.stderr)

    def test_graph_pass_but_single_run_impossible(self):
        p = self.cover(ONE_SHOT.read_text(), status=1)
        self.assertIn("result=impossible", p.stderr)
        self.assertIn("rules=2 best_covered=1", p.stderr)

    def test_skip_failed_lanes_and_allow_same_state(self):
        net = """clock clk 1
input a 00
dff q q clk init 0
gate other NOT a[0]
sampled q a[1] 1 when other
sampled q a[1] 1 when a[0]
"""
        p = self.cover(net)
        self.assertEqual(p.stdout, "time_ns,drive.a[1:0],expect.q\n0,00,0\n1,10,0\n3,11,0\n")
        self.assertIn("depth=2 ", p.stderr)
        self.assertIn("result=impossible", self.cover(net, "--fixed", status=1).stderr)
        self.assertIn("best_covered=0", self.cover(net, "--depth", "0", status=1).stderr)

    def test_reject_x_guard_or_target(self):
        for rule in ("sampled q a ? when a", "sample_known q a", "sampled q a 1"):
            net = f"clock clk 1\ninput a x\ndff q q clk init 0\n{rule}\n"
            p = self.cover(net, "--fixed", status=1)
            self.assertIn("result=impossible", p.stderr)
            self.assertIn("best_covered=0", p.stderr)
        x_ok = self.cover("clock clk 1\ninput a 0\ndff q a clk init 0\nsampled q a x\n", "--ternary")
        self.assertTrue(x_ok.stdout.endswith("1,x,x\n"))
        self.assertIn("transitions=3 ", x_ok.stderr)

    def test_packed_history_and_repeated_anchors(self):
        head = """clock clk 1
input a 0
dff q q clk init 10
dff r r clk init 00
gate off NOT a
"""
        for size in (7, 8, 9, 63, 64, 65, 126, 128, 129):
            rules = ["sampled q[0] a 0 when off", "sampled r q 10"]
            rules += ["sample_known q q[1]"] * (size - 3)
            rules += ["sampled q[1] a 1 when a"]
            with self.subTest(size=size):
                p = self.cover(head + "\n".join(rules) + "\n")
                self.assertIn(f"rules={size} best_covered={size}", p.stderr)
                self.assertEqual(p.stdout, "time_ns,drive.a,expect.q[1:0],expect.r[1:0]\n"
                                           "0,0,10,00\n1,0,10,00\n3,1,10,00\n")

    def test_assignment_batches(self):
        net = """clock tick 5
input a 0000000
const last 1111111
gate go EQ a last
dff q q tick init 0
sampled q a 1?????? when go
"""
        p = self.cover(net)
        self.assertIn("transitions=128 ", p.stderr)
        self.assertTrue(p.stdout.endswith("5,1111111,0\n"))
        self.cover(net, "--max-transitions", "127", status=2)
        self.cover(net, "--max-cases", "127", status=2)

    def test_clock_limit_and_phase(self):
        design = f"""clock tick 1/3 first {MAX-3}
dff r r tick init 0
dff f f tick init 1 edge falling
sampled r tick 1
sampled f tick 0
"""
        p = self.cover(design)
        self.assertIn(f"depth=2 time_ns={MAX}", p.stderr)
        self.assertEqual(p.stdout, f"time_ns,expect.r,expect.f\n0,0,1\n{MAX-3},0,1\n{MAX},0,1\n")
        p = self.cover(design + f"until {MAX-1}\n", status=1)
        self.assertIn("result=bounded", p.stderr)
        self.assertIn("best_covered=1", p.stderr)

    def test_invalid_invocations(self):
        for opts in (["--cover"], ["--replay"], ["--signals", "filtered"], ["--max-states", "1"]):
            with self.subTest(opts=opts):
                self.cover(WINDOWS.read_text(), *opts, status=2)
        for command in ("reach", "check", "run"):
            p = subprocess.run([EXE, command, WINDOWS, "--cover"], text=True, capture_output=True, timeout=10)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertEqual(p.stdout, "")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
