"""Pairwise observation plans, budget boundaries and clocked acceptance cases."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERIAL = ROOT / "examples/serial6.ew"
HOLD = "input c 0\ndff q q c init 0\nprobe q\n"
GRID = ["--times", "0:20:4", "--until", "40"]
TAPS = ["--signals", "serial,q[3:2]"]
MAX = 2**64-1


class DistinguishCLI(unittest.TestCase):
    def invoke(self, net, *opts, status=0, mode=("--distinguish",)):
        memory = isinstance(net, str) and "\n" in net
        p = subprocess.run([EXE, "campaign", "-" if memory else net, *mode, *map(str, opts), "--stats"],
                           input=net if memory else None, capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, status, f"{p.stderr}\n{opts}")
        if status == 2 or "--quiet" in opts:
            self.assertEqual(p.stdout, "")
        return p

    def test_initial_snapshot_and_shared_prefix(self):
        net = "input c 0\ninput m 0\ndff q q c init 0\nat 2 m 1\nprobe m\nuntil 4\n"
        p = self.invoke(net, "--times", "0:4:2", "--require-unique", status=1)
        self.assertIn("pairs=6 ignored_pairs=0 separable_pairs=0 unresolved_pairs=6", p.stderr)
        self.assertEqual(p.stdout, "time_ns,expect.m\n")
        self.assertIn("first pair clean and 0:q", p.stderr)
        self.assertIn("trial_changes=3", p.stderr)
        self.invoke(net, "--times", "0:4:2", "--max-changes", 4)
        self.invoke(net, "--times", "0:4:2", "--max-changes", 3, status=2)

    def test_real_final_timestamp(self):
        p = self.invoke(HOLD, "--times", f"0:{MAX}:{MAX}", "--until", MAX, "--require-unique")
        self.assertEqual(p.stdout, f"time_ns,expect.q\n{MAX-1},0\n{MAX},0\n")
        self.assertIn("separable_pairs=3 unresolved_pairs=0", p.stderr)

    def test_scope_and_observation_cost(self):
        detect = self.invoke(SERIAL, *GRID, *TAPS, mode=("--minimum-samples",))
        self.assertEqual(detect.stdout, "time_ns,expect.serial,expect.q[3:2]\n40,1,00\n")
        expected = {"all": (666, 7), "bit": (576, 7), "time": (576, 6),
                    "known-time": (126, 2), "known-bit": (126, 2)}
        for scope, (pairs, count) in expected.items():
            with self.subTest(scope=scope):
                p = self.invoke(SERIAL, *GRID, *TAPS, "--pair-scope", scope, "--require-unique")
                self.assertIn(f"pairs={pairs} ignored_pairs={666-pairs} separable_pairs={pairs}", p.stderr)
                self.assertIn(f"scheduled_trials=36 samples={count}", p.stderr)
                self.assertEqual(len(p.stdout.splitlines()), count+1)
        # Changing the order of a --bits filter must not change the site partition.
        a = self.invoke(SERIAL, *GRID, *TAPS, "--bits", "q[3],q[2],q[0]", "--pair-scope", "bit")
        b = self.invoke(SERIAL, *GRID, *TAPS, "--bits", "q[0],q[3],q[2]", "--pair-scope", "bit")
        self.assertEqual((a.stdout, a.stderr), (b.stdout, b.stderr))

    def test_ambiguous_report_and_direct_witness(self):
        opts = [*GRID, "--signals", "serial,q[3]"]
        loose = self.invoke(SERIAL, *opts)
        strict = self.invoke(SERIAL, *opts, "--require-unique", status=1)
        self.assertEqual(loose.stdout, strict.stdout)
        self.assertIn("separable_pairs=661 unresolved_pairs=5", strict.stderr)
        self.assertIn("first pair 0:q[2] and 4:q[1]", strict.stderr)
        self.invoke(SERIAL, *opts, "--require-unique", "--quiet", status=1)
        self.invoke(SERIAL, *opts, "--require-unique", "--pair-scope", "known-bit")
        self.invoke(SERIAL, *opts, "--require-unique", "--pair-scope", "known-time")

    def test_symmetric_pair_reuses_a_sparse_snapshot(self):
        # The large nominal probe width must not be multiplied into every
        # pair's setup cost. The changing lanes agree in all cases.
        wide = "input c 0\ndff q q c init 0\nconst fixed " + "0"*4096 + "\nprobe fixed\n"
        p = self.invoke(wide, "--times", "0:199", "--until", "199", "--max-work", 1_000_000)
        self.assertIn("pairs=20100 ignored_pairs=0 separable_pairs=0", p.stderr)

    def test_preflight_and_search_limits(self):
        out = self.invoke(SERIAL, *GRID, *TAPS, "--max-pairs", 666)
        work = int(dict(field.split("=") for field in out.stderr.split())["work"])
        self.assertEqual(out.stdout, self.invoke(SERIAL, *GRID, *TAPS, "--max-work", work).stdout)
        for args in (["--max-pairs", 665], ["--max-pairs", 665, "--pair-scope", "known-time"],
                     ["--max-work", work-1], ["--max-intervals", 100], ["--max-changes", 50]):
            self.invoke(SERIAL, *GRID, *TAPS, *args, status=2)
        silent = HOLD.replace("probe q", "probe c")
        self.invoke(silent, "--times", "0:1412", "--until", "1412", "--max-pairs", 1_000_000)
        self.invoke(silent, "--times", "0:1413", "--until", "1413", "--max-pairs", 1_000_000, status=2)

    def test_invalid_options(self):
        for bad in (["--minimum-samples"], ["--distinguish"], ["--detect-within", 0],
                    ["--pair-scope", "invalid"], ["--pair-scope", "all", "--pair-scope", "all"],
                    ["--max-pairs", 1_000_001], ["--max-pairs", 0],
                    ["--require-unique", "--require-unique"], ["--max-changes", 1_000_001]):
            self.invoke(SERIAL, *GRID, *bad, status=2)
        for bad in (["--require-unique"], ["--max-pairs", 400], ["--pair-scope", "time"]):
            self.invoke(SERIAL, *GRID, *bad, mode=(), status=2)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
