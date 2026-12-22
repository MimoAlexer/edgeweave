"""End-to-end checks of state ordering, exact bounds and convergence."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = (1 << 64) - 1


class BasinTests(unittest.TestCase):
    def invoke(self, net, *args, status=0, command="basins"):
        path = ROOT / "examples" / net if net.endswith(".ew") else "-"
        p = subprocess.run([EXE, command, path, *args], input=net if path == "-" else None,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, status, p.stderr)
        if status == 2:
            self.assertEqual(p.stdout, "")
        return p

    def test_ram_first_and_simultaneous_read_write(self):
        source = """clock c 2
input a 00
input data 1
input write 1
ram q a a data write c init 0 1 1 0
dff m q c init 0
"""
        p = self.invoke(source, "--orbit", "initial", "--stats")
        self.assertIn("state_order=q@0,q@1,q@2,q@3,m", p.stderr)
        self.assertEqual(p.stdout.splitlines()[1:], ["0,0,01100,2,11101", "1,2,11100,1,11101",
                                                   "2,6,11101,0,11101", "3,10,11101,0,11101"])
        p = self.invoke(source, "--set", "a=10", "--set", "data=0", "--states")
        for row in csv.DictReader(io.StringIO(p.stdout)):
            s = row["state"]
            self.assertEqual(row["next"], s[:2] + "0" + s[3] + s[2])

    def test_unknown_initial_and_choices(self):
        source = "clock c 1\ninput d 11\ndff q d c init xx\n"
        p = self.invoke(source, "--set", "d[1]=0", "--set", "d[0]=1", "--converge", "01")
        self.assertEqual(p.stdout.splitlines()[1:], ["01,1,4,1,3,"])
        self.invoke(source, "--orbit", "initial", status=2)
        p = self.invoke(source, "--orbit", "01")
        self.assertIn("1,1,11,0,11", p.stdout)
        p = self.invoke(source, "--set", "d=x1", status=2)
        self.assertIn("unknown successor bit q[1]", p.stderr)
        # x may occur internally if every successor is still binary.
        masked = "clock c 1\ninput a x\nconst b 0\ngate d AND a b\ndff q d c init x\n"
        self.invoke(masked, "--converge", "0")

    def test_complete_state_space_and_work_limits(self):
        source = "clock c 1\ninput d 11\ndff q d c init 10\n"
        self.invoke(source, "--max-states", "4", "--max-work", "2")
        self.invoke(source, "--max-states", "3", status=2)
        self.invoke(source, "--max-work", "1", status=2)
        huge = f"clock c 1\ndff q q c init {'0'*23}\n"
        self.assertIn("22 storage bits", self.invoke(huge, "--max-states", str(MAX), status=2).stderr)

    def test_orbit_traces_complete_cycle_despite_run_horizon(self):
        net = "clock c 10\ninput d 101\ndff q d c init 001\nuntil 1\n"
        p = self.invoke(net, "--orbit", "initial")
        self.assertTrue(p.stdout.endswith("1,10,101,0,101\n2,30,101,0,101\n"))

    def test_orbit_preflights_timestamp(self):
        single = f"clock c 1 first {MAX}\ndff q q c init 1\n"
        self.assertTrue(self.invoke(single, "--orbit", "initial").stdout.endswith(f"1,{MAX},1,0,1\n"))
        toggle = f"clock c 1 first {MAX}\ngate d NOT q\ndff q d c init 0\n"
        self.invoke(toggle, "--orbit", "initial", status=2)
        self.invoke(toggle, "--orbit", "initial", "--quiet", status=2)
        self.assertTrue(self.invoke(toggle).stdout.endswith("0,2,2,0,0,0\n"))

    def test_reject_malformed_and_unsupported(self):
        net = "clock c 1\ninput d 00\ndff q d c init 11\n"
        for args in (["--states", "--cycles"], ["--orbit", "00", "--cycles"], ["--orbit", "xx"],
                     ["--orbit", "0"], ["--converge", "012"], ["--set", "q=10"], ["--set", "c=0"],
                     ["--set", "d=00", "--set", "d[1]=0"], ["--set", "d=0"], ["--set", "d=12"],
                     ["--set", "d"], ["--set", "nope=0"], ["--max-work", "0"], ["--max-states", "0"]):
            with self.subTest(args=args):
                self.invoke(net, *args, status=2)
        for tail in ("at 1 d 11", "clock b 3", "gate z NOT d after 1",
                     "expect 1 q 00", "sample_known q d"):
            self.invoke(net+tail+"\n", status=2)

    def test_unreachable_fixed_points_still_count(self):
        net = "clock c 1\ndff q q c init 00\n"
        p = self.invoke(net, "--converge", "00", "--stats", status=1)
        self.assertIn("state 01 enters cycle 01", p.stderr)
        self.assertIn("cycles=4 fixed_points=4", p.stderr)
        self.assertEqual(len(p.stdout.splitlines()), 5)

    def test_signed_decay(self):
        self.assertTrue(self.invoke("fade.ew", "--converge", "00000000").stdout.endswith(
            "00000000,1,256,8,1708,8\n"))
        p = self.invoke("fade.ew", "--set", "gain=10111111", "--converge", "00000000", status=1)
        self.assertTrue(p.stdout.endswith("00000001,2,255,8,1532,8\n"))
        p = self.invoke("fade.ew", "--set", "gain=10000001", "--set", "mode=10")
        self.assertTrue(p.stdout.endswith("00000000,1,256,255,32640,255\n"))

    def test_spiral_and_sampled_replay(self):
        p = self.invoke("spiral.ew", "--converge", "0"*16, "--quiet", "--stats")
        self.assertIn("states=65536 batches=1024", p.stderr)
        self.assertIn("cycles=1 fixed_points=1 max_period=1 max_distance=8", p.stderr)
        p = self.invoke("spiral.ew", "--set", "gain=01000001", "--stats")
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        self.assertEqual([int(r["basin"]) for r in rows], [1, 510, 65025])
        self.assertEqual([int(r["period"]) for r in rows], [1, 4, 4])
        for gain in (64, 65):
            orbit = self.invoke("spiral.ew", "--set", f"gain={gain:08b}", "--orbit", "initial")
            states = list(csv.DictReader(io.StringIO(orbit.stdout)))
            net = (ROOT / "examples/spiral.ew").read_text() + f"\nat 0 gain {gain:08b}\n"
            for row in states:
                t, word = row["time_ns"], row["state"]
                net += f"expect {t} x {word[:8]}\nexpect {t} y {word[8:]}\n"
            self.invoke(net, "--until", states[-1]["time_ns"], "--quiet", command="run")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
