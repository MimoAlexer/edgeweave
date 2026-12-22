"""Replay state-search witnesses on the scalar engine, including limit cases."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LATCH = "clock c 3\ninput d 0\ndff q d c init 0\n"
MAX = str(2**64 - 1)


class ReachEdges(unittest.TestCase):
    def check(self, net, *args, status=0, images=()):
        with tempfile.TemporaryDirectory(prefix="edgeweave path ") as root:
            flags = []
            for name, image in images:
                filename = Path(root) / f"{name}.hex"
                filename.write_text(image)
                flags += ["--image", f"{name}={filename}"]
            def cli(*cmd):
                return subprocess.run([EXE, *cmd, *flags], input=net, capture_output=True,
                                      text=True, timeout=10)
            result = cli("reach", "-", *args, "--stats")
            self.assertEqual(result.returncode, status, (net[:200], args, result.stderr))
            if status or "--quiet" in args:
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr)
            else:
                self.assertIn("result=hit", result.stderr)
                witness = Path(root) / "witness.csv"
                witness.write_text(result.stdout)
                replay = cli("run", "-", "--vectors", witness, "--quiet", "--stats")
                self.assertEqual(replay.returncode, 0, (args, result.stdout, replay.stderr))
                self.assertIn("failures=0", replay.stderr)
            return result

    def test_batch_boundaries(self):
        for width, mode, pattern, bits, count in [
            (7, [], "1000000", "1000000", 65),
            (4, ["--ternary"], "xx?1", "xx01", 74),
            (4, ["--ternary"], "xxxx", "xxxx", 81),
        ]:
            net = LATCH.replace("d 0", "d " + "0"*width).replace("init 0", "init " + "0"*width)
            result = self.check(net, "--target", f"q={pattern}", *mode)
            self.assertTrue(result.stdout.endswith(f"3,{bits},{bits}\n"))
            self.assertIn(f"transitions={count} ", result.stderr)

    def test_initial_and_combinational_match_on_duplicate(self):
        net = "clock c 3\ninput req 0\ndff q q c init 0\ngate y AND req c\n"
        initial = self.check(net, "--target", "q=0", "--depth", "0")
        self.assertEqual(initial.stdout, "time_ns,req,expect.q\n0,0,0\n")
        target = self.check(net, "--target", "y=1", "--target", "req=1")
        self.assertTrue(target.stdout.endswith("3,1,1,1\n"))
        self.assertIn("states=1 ", target.stderr)
        self.assertIn("result=exhausted", self.check(net, "--target", "y=1", "--fixed",
                                                     status=1).stderr)

    def test_constant_controls_and_selected_input_slices(self):
        net = "clock c 5\ninput data 1010\ndff q data c init 0000\n"
        choice = self.check(net, "--inputs", "data[2],data[0]", "--target", "q=1?11")
        self.assertEqual(choice.stdout, "time_ns,data[2],data[0],expect.q[3:0]\n"
                                       "0,0,0,0000\n5,0,1,1011\n")
        fixed = self.check(net, "--target", "q=1010", "--fixed")
        self.assertEqual(fixed.stdout, "time_ns,expect.q[3:0]\n0,0000\n5,1010\n")
        self.check(net, "--target", "q=1111", "--fixed", status=1)

    def test_tied_paths_order(self):
        net = """clock tick 3
input d 0
const one 1
dff cur d tick init 0
dff prev cur tick init 0
dff warm one tick init 0
dff ready warm tick init 0
gate diff XOR prev cur
"""
        hit = self.check(net, "--target", "ready=1", "--target", "diff=1")
        self.assertTrue(hit.stdout.endswith("3,0,0,0\n9,1,1,1\n"))

    def test_mixed_phase_and_clock_as_data(self):
        net = "clock t 3\nconst one 1\ndff r r t init 0\ndff f one t init 0 edge falling\n"
        both = self.check(net, "--target", "f=1")
        self.assertEqual(both.stdout, "time_ns,expect.f\n0,0\n3,0\n6,1\n")
        self.assertIn("bounded", self.check(net+"until 5\n", "--target", "f=1", status=1).stderr)
        falling = "clock t 3\ndff f t t init 1 edge falling\n"
        self.assertTrue(self.check(falling, "--target", "f=0").stdout.endswith("6,0\n"))
        rising = "clock t 3\ndff r t t init 0\n"
        self.assertTrue(self.check(rising, "--target", "r=1").stdout.endswith("3,1\n"))

    def test_ram_hidden_state_and_preloaded_data(self):
        net = """clock t 3
input read 0
const one 1
ram bank read one one one t init fill 2 0
dff obs bank t init 0
"""
        hit = self.check(net, "--target", "obs=1")
        self.assertEqual(hit.stdout, "time_ns,read,expect.obs\n0,0,0\n3,0,0\n9,1,1\n")
        preloaded = self.check(net, "--target", "obs=1", images=[("bank", "@1 1")])
        self.assertTrue(preloaded.stdout.endswith("3,1,1\n"))
        self.assertIn("registers=3 ", preloaded.stderr)

    def test_resource_limits_are_distinct_from_misses(self):
        for depth, result in [(0,"bounded"), (1,"bounded"), (2,"exhausted")]:
            miss = self.check(LATCH, "--target", "q=x", "--depth", str(depth), status=1)
            self.assertIn(f"result={result}", miss.stderr)
        for flag in ("--max-cases", "--max-states", "--max-transitions"):
            miss = self.check(LATCH, "--target", "q=x", flag, "1", status=2)
            self.assertIn(flag, miss.stderr)
            self.check(LATCH, "--target", "q=x", flag, "0", status=2)
        self.check(LATCH, "--target", "q=1", "--max-transitions", "2", "--quiet")

    def test_time_domain(self):
        net = LATCH.replace("clock c 3", "clock c "+MAX)
        result = self.check(net, "--target", "q=1")
        self.assertTrue(result.stdout.endswith(f"{MAX},1,1\n"))
        miss = self.check(net, "--target", "q=x", status=1)
        self.assertIn("result=bounded depth=1", miss.stderr)
        self.assertIn("result=bounded depth=0",
                      self.check(net.rstrip()+" edge falling\n", "--target", "q=1", status=1).stderr)

    def test_reject_non_synchronous_design(self):
        for net in (LATCH + "at 1 d 1\n", LATCH+"expect 3 q 1\n", LATCH+"known 0 1 q\n",
                    LATCH+"respond rising c 0 0 q 1\n", LATCH+"clock other 3\n",
                    LATCH.replace("q d c", "q d d"), LATCH.rstrip()+" after 1\n",
                    LATCH+"gate out BUF q after 1\n", "input q 0\n"):
            self.check(net, "--target", "q=1", status=2)
        for args in ((), ("--target",), ("--fixed", "--inputs", "d", "--target", "q=0"),
                     ("--target", "q"), ("--target", "q="), ("--target", "q=2"),
                     ("--target", "q=00"), ("--target", "missing=0"),
                     ("--target", "d=0", "--target", "d=1"),
                     ("--inputs", "q", "--target", "q=1")):
            self.check(LATCH, *args, status=2)

    def test_examples(self):
        vending = (EXAMPLES/"vending.ew").read_text()
        result = self.check(vending, "--target", "vend=1", "--target", "credit=000")
        self.assertEqual(result.stdout, "time_ns,coin[1:0],expect.vend,expect.credit[2:0]\n"
                                       "0,00,0,000\n5,01,0,001\n15,10,0,011\n25,10,1,000\n")
        arbiter = (EXAMPLES/"arbiter.ew").read_text()
        miss = self.check(arbiter, "--target", "grant_left=1", "--target", "grant_right=1", status=1)
        self.assertIn("states=4 transitions=16", miss.stderr)
        self.assertIn("exhausted", miss.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
