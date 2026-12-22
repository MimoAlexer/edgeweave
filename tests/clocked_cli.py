"""Paired state search, replay, initialization and CLI error coverage."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
SIMPLE = "clock c 2\ninput d 0\ndff q d c init 0\nprobe q\n"


class Clocked(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="edgeweave clocked ")
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)

    def cli(self, *args, code=0, stdin=""):
        result = subprocess.run([EXE, *args], cwd=self.temp, text=True, input=stdin,
                                capture_output=True, timeout=8)
        self.assertEqual(result.returncode, code, (args, result.stderr))
        if code == 2:
            self.assertTrue(result.stderr.strip())
            self.assertEqual(result.stdout, "")
        return result

    def pair(self, left, right, *flags, code=0):
        (self.temp / "other.ew").write_text(right)
        return self.cli("equiv", "-", "other.ew", "--clocked", *flags, "--stats",
                        code=code, stdin=left)

    def test_decimal_counter_and_replay(self):
        args = ("equiv", EX/"bcd.ew", EX/"bcd_rom.ew", "--clocked", "--stats")
        correct = self.cli(*args)
        self.assertEqual(correct.stdout, "")
        self.assertIn("result=equivalent", correct.stderr)
        self.assertIn("states=10 transitions=40", correct.stderr)
        patch = f"next={EX / 'bcd_fault.hex'}"
        fault = (*args, "--right-image", patch)
        self.assertIn("result=bounded", self.cli(*fault, "--depth", "9").stderr)
        report = self.cli(*fault, code=1)
        self.assertIn("result=different depth=10 time_ns=38", report.stderr)
        self.assertTrue(report.stdout.endswith("38,1,0,0000,0001\n"))
        self.assertEqual(self.cli(*fault, "--quiet", code=1).stdout, "")
        replay = self.cli(*fault, "--replay", code=1).stdout
        self.assertEqual(len(replay.splitlines()), 12)
        ok = self.cli("run", EX/"bcd.ew", "--vectors", "-", "--quiet", "--stats", stdin=replay)
        self.assertIn("checks=44 failures=0", ok.stderr)
        bad = self.cli("run", EX/"bcd_rom.ew", "--vectors", "-", "--quiet", "--stats",
                       "--image", patch, stdin=replay, code=1)
        self.assertIn("checks=44 failures=1", bad.stderr)
        self.assertIn("at 38 ns, expected digit[0]=0, got 1", bad.stderr)

    def test_x_semantics(self):
        report = self.cli("equiv", EX/"bcd.ew", EX/"bcd_rom.ew", "--clocked",
                          "--ternary", "--stats", code=1)
        self.assertIn("depth=7 time_ns=26", report.stderr)
        self.assertTrue(report.stdout.endswith("26,1,0,xxx1,xxxx\n"))

    def test_active_edge_union_and_initial_alignment(self):
        falling = SIMPLE.replace("init 0", "init 0 edge falling")
        self.assertTrue(self.pair(SIMPLE, falling, code=1).stdout.endswith("2,1,1,0\n"))
        stable = SIMPLE.replace("q d c", "q q c")
        self.assertTrue(self.pair(stable, falling, code=1).stdout.endswith("2,0,0,0\n4,1,0,1\n"))
        differing_defaults = SIMPLE.replace("input d 0", "input d 1")
        self.assertIn("equivalent", self.pair(SIMPLE, differing_defaults, "--signals", "d,q").stderr)
        self.assertTrue(self.pair(SIMPLE, differing_defaults, "--signals", "d", "--fixed",
                                  code=1).stdout.endswith("0,0,1\n"))
        changed = SIMPLE.replace("init 0", "init 1")
        self.assertEqual(self.pair(SIMPLE, changed, "--depth", "0", "--replay", code=1).stdout,
                         "time_ns,drive.d,expect.q\n0,0,0\n")

    def test_hidden_storage_and_time_bound(self):
        stable = SIMPLE.replace("q d c", "q q c")
        chain = SIMPLE.replace("dff q d", "dff p d c init 0\ndff q p")
        diff = self.pair(stable, chain, code=1)
        self.assertTrue(diff.stdout.endswith("2,1,0,0\n6,0,0,1\n"))
        bound = self.pair(stable+"until 5\n", chain+"until 60\n")
        self.assertIn("result=bounded depth=1", bound.stderr)
        self.assertIn("result=equivalent", self.pair(chain, chain, "--fixed").stderr)
        self.pair(chain, chain, "--max-states", "1", code=2)

    def test_bad_pairs_and_flags(self):
        self.pair(SIMPLE, SIMPLE.replace("clock c 2", "clock c 3"), code=2)
        self.pair(SIMPLE, SIMPLE.replace("input d", "input e").replace("q d", "q e"), code=2)
        self.pair(SIMPLE, SIMPLE.replace("probe q", "probe c"), code=2)
        self.pair(SIMPLE, SIMPLE+"at 1 d 1\n", code=2)
        for flags in (("--limit", "1"), ("--clocked",), ("--target", "q=1"),
                      ("--inputs", "d", "--fixed"), ("--signals", "absent"),
                      ("--max-transitions", "1"), ("--max-cases", "1")):
            with self.subTest(flags=flags):
                self.pair(SIMPLE, SIMPLE, *flags, code=2)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
