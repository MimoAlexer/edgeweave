"""Timing contracts that can be obscured by a long randomized trace."""

import csv
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

MAX = 2**64 - 1


class Timing(unittest.TestCase):
    def run_net(self, net, *args, status=0):
        result = subprocess.run([EXE, "run", "-", *args], input=net,
                                capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, status, (net, result.stderr, result.stdout))
        return result

    def rows(self, net, expected):
        out = self.run_net(net)
        rows = list(csv.reader(out.stdout.splitlines()))
        self.assertEqual([(int(t), "".join(bits)) for t, *bits in rows[1:]], expected)

    def test_inertial_threshold(self):
        self.rows("""input a 0
gate y BUF a after 3
at 5 a 1
at 7 a 0
at 10 a 1
at 13 a 0
probe y
until 20
""", [(0, "x"), (3, "0"), (13, "1"), (16, "0")])

    def test_delta_transient_does_not_reset_timer(self):
        # At 2 ns the XOR momentarily sees (1,0), then (1,1). The actual
        # output has remained low throughout, so the initial timer survives.
        self.rows("""input a 0
clock c 2
dff q a c init 0
gate y XOR a q after 5
at 2 a 1
probe y
until 9
""", [(0, "x"), (5, "0")])

    def test_unchanged_desired_value_preserves_due_time(self):
        self.rows("""input a 1
input b 0
gate y OR a b after 5
at 2 b 1
at 3 a 0
at 7 b 0
probe y
until 14
""", [(0, "x"), (5, "1"), (12, "0")])

    def test_unknown_cancels_pending_and_propagates(self):
        self.rows("""input a 0
gate y BUF a after 3
at 4 a 1
at 6 a x
at 10 a 0
probe y
until 14
""", [(0, "x"), (3, "0"), (9, "x"), (13, "0")])

    def test_transport_and_redundant_samples(self):
        # At t=3 the sampled zero equals current Q, but must undo t=1.
        self.rows("""input a 1
clock c 1
dff q a c init 0 after 5
at 3 a 0
probe q
until 10
""", [(0, "0"), (6, "1"), (8, "0")])
        same = self.run_net("""input a 0
clock c 1
dff q a c init 0 after 1001
until 2002
""", "--quiet", "--stats")
        self.assertIn("peak_pending=1 ", same.stderr)
        self.assertIn("captures=1001 ", same.stderr)

    def test_delayed_q_arrival_precedes_new_sample(self):
        self.rows("""clock c 1
input a 1
dff first a c init 0 after 2
dff second first c init 0
probe first second
until 6
""", [(0, "00"), (3, "11")])

    def test_swap_order_independent(self):
        lines = ["dff a b clk init 1", "dff b a clk init 0"]
        for order in (lines, list(reversed(lines))):
            self.rows("\n".join([*order, "clock clk 2", "probe a b", "until 10"]),
                      [(0, "10"), (2, "01"), (6, "10"), (10, "01")])

    def test_no_invented_edges(self):
        self.rows("""input c 0
input a 1
dff q a c init 0
at 0 c 1
at 1 c x
at 2 c 1
at 3 c 0
at 4 c x
at 5 c 0
at 6 c 1
probe q
""", [(0, "0"), (6, "1")])

    def test_sparse_uint64_boundary(self):
        self.rows(f"""clock c {MAX}
input a 1
gate y BUF a after 1
gate z XOR y y
dff q a c init 0
at {MAX - 1} a 0
at {MAX} a 1
expect {MAX} z 0
probe c a y z q
until {MAX}
""", [(0, "01xx0"), (1, "01100"), (MAX - 1, "00100"), (MAX, "11001")])

    def test_expectations_and_failed_waveform(self):
        net = """input a 0
at 9 a 1
probe a
expect 2 a 1
expect 9 a x
expect 15 a 1
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.vcd"
            result = self.run_net(net, "--vcd", path, "--quiet", status=1)
            self.assertEqual(result.stdout, "")
            self.assertIn("line 4: at 2 ns, expected a=1, got 0", result.stderr)
            self.assertIn("2 of 3 expectations failed", result.stderr)
            self.assertTrue(path.read_text().endswith("#15\n"))
            recorded = path.read_bytes()
            self.run_net(net, "--vcd", path, "--until", "10", status=2)
            self.run_net(net, "--vcd", path, "--max-slots", "2", status=2)
            self.assertEqual(path.read_bytes(), recorded)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_duplicate_pins_and_idle_fanout(self):
        net = ["input a 0", "input b 1", "gate c BUF a", "gate d XOR c c",
               "at 1 a 1", "at 2 a 1", "at 3 a 0", "probe d"]
        net += [f"gate idle{i} NOT b" for i in range(500)]
        result = self.run_net("\n".join(net), "--stats")
        self.assertEqual(result.stdout, "time_ns,d\n0,0\n")
        self.assertIn("gate_evals=506 ", result.stderr)

    def test_signed_off_horizon(self):
        net = "input a 1\ngate y BUF a after 4\n"
        self.assertEqual(self.run_net(net).stdout, "time_ns,a,y\n0,1,x\n")
        self.assertTrue(self.run_net(net, "--until", "4").stdout.endswith("4,1,1\n"))
        self.run_net("clock a 1", status=2)
        self.assertEqual(self.run_net("clock a 2", "--until", "2").stdout,
                         "time_ns,a\n0,0\n2,1\n")

    def test_stream_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared"
            for name in ("stdout", "stderr"):
                with path.open("w") as output:
                    streams = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
                               name: output}
                    r = subprocess.run([EXE, "run", "-", "--vcd", path],
                                       input="input a 1\n", text=True, timeout=5, **streams)
                self.assertEqual(r.returncode, 2)
                self.assertNotIn("$dumpvars", path.read_text())
            path.write_text("input a 1\n")
            with path.open() as stream:
                r = subprocess.run([EXE, "run", "-", "--vcd", path], stdin=stream,
                                   capture_output=True, timeout=5)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(path.read_text(), "input a 1\n")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
