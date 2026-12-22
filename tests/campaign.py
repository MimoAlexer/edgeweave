"""Inclusive time arithmetic and policy boundaries for timed error campaigns."""
import csv
import io
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = 2**64 - 1
HOLD = "input c 0\ndff q q c init 0\nprobe q\n"
ASYNC = "clock tick 5\nconst one 1\ndff q one tick init 0\ngate y BUF q after 3\nprobe y\n"


def records(process):
    return list(csv.DictReader(io.StringIO(process.stdout)))


class Campaign(unittest.TestCase):
    def invoke(self, circuit, *args, status=0):
        memory = "\n" in circuit
        p = subprocess.run([EXE, "campaign", "-" if memory else ROOT / "examples" / circuit,
                            *map(str, args)], input=circuit if memory else None,
                           text=True, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, status, f"{p.stderr}\n{args}")
        if status == 2 or "--quiet" in args:
            self.assertEqual(p.stdout, "")
        return p

    def test_baseline_only_and_trial_only_timestamps(self):
        a = self.invoke(ASYNC, "--times", 5, "--until", 20, "--stats")
        self.assertEqual(a.stdout.splitlines()[1], "5,q,8,3,8,1,10,17,0,0,0,0")
        # The clean arrival at 8 ns must still be examined when the
        # disturbed copy has no remaining event slots before the end.
        b = self.invoke(ASYNC, "--times", 5, "--until", 9)
        self.assertEqual(b.stdout.splitlines()[1], "5,q,8,3,8,1,2,9,1,0,0,0")
        c = self.invoke(ASYNC, "--times", 5, "--until", 7)
        self.assertEqual(c.stdout.splitlines()[1], "5,q,,,,0,0,,0,0,0,0")
        self.invoke(ASYNC, "--times", 5, "--until", 9, "--detect-within", 3)
        self.invoke(ASYNC, "--times", 5, "--until", 9, "--detect-within", 2, status=1)
        self.invoke(ASYNC, "--times", 5, "--until", 20, "--fail-on-difference", status=1)
        self.invoke(ASYNC, "--times", 5, "--until", 7, "--fail-on-difference")

    def test_contiguous_disturbance_on_different_lanes(self):
        net = """input clk 0
input sel 0
dff q q clk init 0
gate low NOT sel
gate first AND q low
gate second AND q sel
at 4 sel 1
at 8 sel 0
probe first second
"""
        p = self.invoke(net, "--times", "2", "--until", "10")
        self.assertEqual(p.stdout.splitlines()[1], "2,q,2,0,2,1,9,10,1,0,0,0")
        p = self.invoke(net, "--times", "2", "--until", "10", "--signals", "first")
        self.assertEqual(p.stdout.splitlines()[1], "2,q,2,0,2,2,5,10,1,0,0,0")

    def test_full_unsigned_time_domain(self):
        a = self.invoke(HOLD, "--times", f"0:{MAX}:{MAX}", "--until", MAX)
        self.assertEqual(a.stdout.splitlines()[1:],
                         [f"0,q,0,0,0,1,{MAX+1},{MAX},1,0,0,0",
                          f"{MAX},q,{MAX},0,{MAX},1,1,{MAX},1,0,0,0"])
        b = self.invoke(HOLD, "--times", f"{MAX-3}:{MAX}:2", "--until", MAX)
        self.assertEqual([r["diff_samples"] for r in records(b)], ["4", "2"])
        self.invoke(HOLD, "--times", f"0:{MAX}", "--until", MAX, "--max-trials", MAX, status=2)

    def test_semantics_of_x_and_late(self):
        delayed = HOLD.replace("init 0", "init 0 after 3")
        p = self.invoke(delayed, "--times", "6:8", "--until", 9)
        self.assertEqual([r["late"] for r in records(p)], ["0", "1", "1"])
        self.assertEqual(records(p)[0]["first_known_ns"], "9")
        p = self.invoke(delayed, "--times", 7, "--until", 9, "--state", "x",
                        "--detect-within", MAX, status=1)
        self.assertEqual(p.stdout.splitlines()[1], "7,q,,,,0,0,,0,1,1,0")
        unknown = HOLD.replace("probe q", "input a x\ngate y AND a q\nprobe y")
        p = self.invoke(unknown, "--times", 0, "--until", 8, "--detect-within", 8, status=1)
        self.assertEqual(p.stdout.splitlines()[1], "0,q,0,0,,1,9,8,1,0,0,0")

    def test_assertion_policy_and_bad_baseline(self):
        checked = HOLD + "expect 3 q 0\n"
        p = self.invoke(checked, "--times", "2:4", "--until", 5)
        self.assertEqual([r["failures"] for r in records(p)], ["1", "1", "0"])
        self.invoke(checked, "--times", "2:4", "--until", 5, "--fail-on-check", status=1)
        self.invoke(checked, "--times", "4", "--until", 5, "--fail-on-check")
        p = self.invoke(checked, "--times", 1, "--state", "1", status=1)
        self.assertIn("clean reference failed", p.stderr)
        self.assertEqual(p.stdout, "")

    def test_exact_budget_limits_no_partial_rows(self):
        opts = ["--times", "1:10:3", "--until", "23", "--stats"]
        p = self.invoke(ASYNC, *opts)
        for flag, label in (("slots", "slots"), ("work", "work"), ("changes", "changes"), ("trials", "trials")):
            amount = int(re.search(fr"\b{label}=(\d+)", p.stderr)[1])
            self.assertGreater(amount, 1)
            self.assertEqual(self.invoke(ASYNC, *opts, "--max-"+flag, amount).stdout, p.stdout)
            self.invoke(ASYNC, *opts, "--max-"+flag, amount-1, status=2)
            self.invoke(ASYNC, *opts, "--max-"+flag, amount-1, "--quiet", status=2)

    def test_work_budget_stops_before_later_diagnostics(self):
        # Just enough to initialize both runs. The first capture must
        # stop the reference before an unrelated failing check at 42.
        net = "clock c 1\ndff q q c init 0\nprobe q\nexpect 42 q 1\nuntil 100\n"
        for cap in (5, 200):
            p = self.invoke(net, "--times", 0, "--max-work", 4, "--max-slots", cap, status=2)
            self.assertIn("--max-work", p.stderr)
            self.assertNotIn("at 42 ns", p.stderr)
        # As with the work count, a bank consumes one capture per bit.
        mem = "clock c 1\nconst z 0\nram r z z z z c init 0 1\nprobe r\n"
        p = self.invoke(mem, "--times", 0, "--until", 1, "--stats")
        cap = int(re.search(r"\bwork=(\d+)", p.stderr)[1])
        self.invoke(mem, "--times", 0, "--until", 1, "--max-work", cap)
        self.invoke(mem, "--times", 0, "--until", 1, "--max-work", cap-1, status=2)

    def test_reject_malformed(self):
        for times in ("", "1:", ":1", "2:1", "0:1:0", "0:1:1:2", "11", "-1", str(MAX+1)):
            self.invoke(HOLD, "--until", 10, "--times", times, status=2)
        self.invoke(HOLD, "--until", 10, status=2)
        self.invoke("input a 1\n", "--times", 0, status=2)
        for flags in (["--bits", "q,"], ["--bits", "q,q"], ["--bits", "c"], ["--bits", ""],
                      ["--signals", "q,q"], ["--times", "1"], ["--flip", "3:q"], ["--detect-within", "-1"],
                      ["--max-trials", "0"], ["--max-slots", "0"], ["--max-changes", "0"],
                      ["--max-work", "0"], ["--stats", "--stats"], ["--fail-on-check", "--fail-on-check"]):
            self.invoke(HOLD, "--until", "10", "--times", "0", *flags, status=2)

    def test_table_override_and_alarm(self):
        image = "mask=" + str(ROOT / "examples/trust.hex")
        opts = ["--times", "5:14", "--until", "25", "--signals", "phase"]
        self.invoke("phase7.ew", *opts, "--fail-on-difference")
        p = self.invoke("phase7.ew", *opts, "--image", image, "--fail-on-difference", status=1)
        self.assertEqual(sum(int(r["different_at_end"]) for r in records(p)), 40)
        self.assertEqual(sum(int(r["diff_samples"]) for r in records(p)), 660)
        opts = ["--state", "001000000", "--bits", "ext,q[5]", "--signals", "alarm",
                "--times", "0:4", "--until", 25]
        p = self.invoke("guard8.ew", *opts, "--detect-within", 5)
        self.assertEqual([r["latency_ns"] for r in records(p)], [str(i) for i in range(5,0,-1) for _ in range(2)])
        self.invoke("guard8.ew", *opts, "--detect-within", 4, status=1)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
