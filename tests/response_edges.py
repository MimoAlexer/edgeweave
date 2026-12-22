"""Direct CLI checks of deadlines, time limits, validation and diagnostics."""

from pathlib import Path
import subprocess
import sys
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MAX = 2**64 - 1


class ResponseEdges(unittest.TestCase):
    def invoke(self, net, *options, status=0, command="run"):
        result = subprocess.run([EXE, command, "-", *options], input=net, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_handshake(self):
        net = (EXAMPLES / "handshake.ew").read_text()
        check = self.invoke(net, command="check")
        self.assertIn("3 response rules", check.stdout)
        result = self.invoke(net, "--stats", "--quiet")
        self.assertIn("triggers=6 checks=18 failures=0", result.stderr)
        self.assertEqual(result.stdout, "")
        late = self.invoke(net.replace("busy 1 12", "busy 1 11"), "--stats", status=1)
        self.assertIn("at 14 ns, trigger busy at 3 ns, expected accepted=1", late.stderr)
        self.assertIn("at 44 ns, trigger busy at 33 ns", late.stderr)
        self.assertIn("triggers=6 checks=18 failures=2", late.stderr)
        self.assertEqual(late.stdout, self.invoke(net).stdout)

    def test_validation(self):
        for bad in ["rising a 0 1 b", "rising a 0 1 b 00 extra", "up a 0 0 b 01",
                    "falling a 5 4 b 01", "rising b 0 1 b 01", "rising a 0 -1 b 01",
                    "rising a 0 1 b 0", "change a 0 1 b ?z", "change c 0 1 b 01",
                    "rising b[2] 0 1 b 01", "falling a 0 0 c 0", f"change a 0 {MAX+1} a 1"]:
            with self.subTest(rule=bad):
                net = "input a 0\ninput b 00\nrespond " + bad + "\n"
                for command in ("check", "run"):
                    result = self.invoke(net, status=2, command=command)
                    self.assertIn("line 3", result.stderr)
                    self.assertEqual(result.stdout, "")

    def test_time_limit(self):
        net = f"""input bus 0x
at {MAX - 2} bus[1] 1
respond change bus[1] 2 {MAX} bus 1x
until {MAX}
"""
        self.assertIn("slots=3 ", self.invoke(net, "--max-slots", "3", "--stats").stderr)
        failed = self.invoke(net.replace("] 2 ", "] 3 "), "--stats", status=1)
        self.assertIn(f"at {MAX} ns, trigger bus[1] at {MAX - 2} ns", failed.stderr)
        self.assertIn("window cut short by horizon", failed.stderr)
        self.assertIn("triggers=1 checks=1 failures=1", failed.stderr)

    def test_time_zero_and_last_edge(self):
        net = """input a 0
respond rising a 0 1 a 1
at 0 a 1
"""
        self.assertIn("at 0 ns, no rising edge on a", self.invoke(net, status=1).stderr)
        active = net + "at 2 a 0\nat 3 a 1\n"
        self.assertIn("checks=1 failures=0", self.invoke(active, "--stats").stderr)
        cut = self.invoke(active.replace("a 0 1 a", "a 1 1 a"), status=1)
        self.assertIn("window cut short by horizon", cut.stderr)

    def test_many_pending_shared_alarm(self):
        net = """clock clk 1
input reply 0
respond change clk 0 1000000 reply 1
at 5000 reply 1
until 5000
"""
        result = self.invoke(net, "--quiet", "--stats", "--max-slots", "5001")
        self.assertIn("triggers=5000 checks=5000 failures=0", result.stderr)
        failed = self.invoke(net.replace("5000 reply 1", "5000 reply 0"),
                             "--quiet", "--stats", status=1)
        self.assertIn("triggers=5000 checks=5000 failures=5000", failed.stderr)
        self.assertEqual(failed.stderr.count("trigger clk at"), 20)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
