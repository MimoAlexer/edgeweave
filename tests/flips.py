"""Timed storage changes in the ordinary sparse event simulation."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAX = str(2**64-1)
HOLD = "input c 0\ninput d 1\ndff q d c init 1\nprobe q\n"


class Flips(unittest.TestCase):
    def invoke(self, net, *args, cmd="run", status=0):
        memory = "\n" in net
        p = subprocess.run([EXE, cmd, "-" if memory else ROOT / "examples" / net, *args],
                           text=True, capture_output=True, input=net if memory else None, timeout=25)
        self.assertEqual(p.returncode, status, (cmd, net, args, p.stderr))
        if status == 2:
            self.assertEqual(p.stdout, "")
        return p

    def test_sparse_time_zero_and_last_timestamp(self):
        p = self.invoke(HOLD, "--flip", MAX+":q", "--flip", "0:1", "--stats", "--max-slots", "2")
        self.assertEqual(p.stdout, f"time_ns,q\n0,0\n{MAX},1\n")
        self.assertIn("slots=2 ", p.stderr)
        self.assertIn("flips=2 unknown_flips=0", p.stderr)
        self.invoke(HOLD, "--flip", "20:q", "--until", "19", status=2)
        self.invoke(HOLD+"until 10\n", "--flip", "11:q", cmd="check", status=2)
        self.invoke(HOLD, "--flip", "1:q", "--max-slots", "1", "--quiet", status=2)

    def test_capture_then_flip_and_no_delta_pulse(self):
        # A captured 1 flipped to 0 produces no visible change in q.
        source = """clock c 3
const hi 1
dff q hi c init 0
gate buffered BUF q after 1 transport
dff prior q c init 0
sampled q hi 1
expect 3 q 0
expect 4 buffered 0
expect 9 q 1
expect 9 prior 0
expect 10 buffered 1
probe q buffered prior
until 10
"""
        p = self.invoke(source, "--flip", "3:q", "--stats")
        self.assertEqual(p.stdout.splitlines()[1:], ["0,0,x,0", "1,0,0,0", "9,1,0,0", "10,1,1,0"])
        self.assertIn("failures=0 flips=1", p.stderr)

    def test_same_tick_all_dff_snapshot_and_hold(self):
        net = """clock c 2
input en 1
input reset 0
dff a b c init 1 enable en reset reset 0
dff b a c init 0 enable en reset reset 1
at 3 en 0
at 9 reset 1
probe a b
until 14
"""
        p = self.invoke(net, "--flip", "2:a+b", "--flip", "6:b", "--flip", "10:11")
        self.assertEqual(p.stdout.splitlines()[1:], ["0,1,0", "6,1,1", "10,1,0", "14,0,1"])
        other = self.invoke(net, "--flip", "2:b", "--flip", "10:a", "--flip", "6:01",
                            "--flip", "2:a", "--flip", "10:b")
        self.assertEqual(other.stdout, p.stdout)

    def test_ram_write_then_xor_and_idle_cell(self):
        net = """clock c 5
input address 0
input data 11
input wr 1
ram r address address data wr c init 00 01
dff prior r c init 00
at 6 wr 0
at 7 address 1
at 9 address 0
probe r prior
until 16
"""
        p = self.invoke(net, "--flip", "5:011000", "--flip", "8:000100", "--stats")
        self.assertEqual(p.stdout.splitlines()[1:],
                         ["0,00,00", "5,10,00", "7,11,00", "8,10,00", "15,10,10"])
        self.assertIn("flips=3 unknown_flips=0", p.stderr)
        mapping = self.invoke(net, "--storage", cmd="check")
        names = [r["bit"] for r in csv.DictReader(io.StringIO(mapping.stdout))]
        self.assertEqual(self.invoke(net, "--flip", f"5:{names[1]}+{names[2]}",
                                     "--flip", f"8:{names[3]}").stdout, p.stdout)

    def test_queued_samples_and_transport_order(self):
        delayed = """clock c 2
const hi 1
dff q hi c init 0 after 7
probe q
until 14
"""
        # The rise at 2 queues 1 for 9, a flip at 3 queues 0 for 10,
        # and the rise at 6 queues 1 for 13. No earlier arrival is lost.
        p = self.invoke(delayed, "--flip", "3:q")
        self.assertEqual(p.stdout.splitlines()[1:], ["0,0", "9,1", "10,0", "13,1"])
        # Flipping on the sampling edge cancels that edge's change only.
        p = self.invoke(delayed, "--flip", "2:q")
        self.assertEqual(p.stdout.splitlines()[1:], ["0,0", "13,1"])
        hold = HOLD.replace("init 1", "init 1 after 5") + "until 8\n"
        self.assertEqual(self.invoke(hold, "--flip", "0:q").stdout, "time_ns,q\n0,1\n5,0\n")

    def test_invalid_schedule_preflight_and_vcd_preservation(self):
        net = "clock c 2\ninput d 11\ndff q d c init 00\nuntil 4\n"
        for mask in ("", ":", "1", ":q[0]", "-1:11", str(2**64)+":11", "1:00", "1:1",
                     "1:0x", "1:c", "1:d[0]", "1:q", "1:q[2]", "1:q[0]+q[0]", "1:q[0]+", "5:11"):
            with self.subTest(mask=mask):
                self.invoke(net, "--flip", mask, status=2)
                self.invoke(net, "--flip", mask, cmd="check", status=2)
        self.invoke(net, "--flip", "2:10", "--flip", "2:q[1]", status=2)
        self.invoke("input a 0\n", "--flip", "1:a", status=2)
        self.invoke(net, "--flip", "1:11", cmd="basins", status=2)
        self.invoke(net, "--flip", "1:11", cmd="timing", status=2)
        self.invoke(net, "--flip", "1:11", cmd="reach", status=2)
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder) / "kept.vcd"
            trace.write_text("existing file")
            self.invoke(net, "--vcd", trace, "--flip", "3:10", "--flip", "3:q[1]", status=2)
            self.assertEqual(trace.read_text(), "existing file")

    def test_capture_sampling_and_delayed_arrivals(self):
        args = ["--flip", "13:q[4]", "--flip", "15:q[5]", "--until", "25"]
        p = self.invoke("phase7.ew", *args, "--register", "q", "--signals", "q,phase,syndrome,next",
                        cmd="capture")
        self.assertIn("15,sample,0100001,0001,001,1010010", p.stdout)
        self.assertIn("15,settled,1110010,0010,010,1100011", p.stdout)
        events = ["--flip", "12:q[4]", "--flip", "14:q[5]", "--until", "27"]
        for delay, rows in [(0, ["14,0000001,0000,011", "25,1010010,0010,000"]),
                            (1, ["15,0000001,0000,011", "26,1010010,0010,000"]),
                            (2, ["16,0000001,0000,011", "17,1010010,0010,000", "27,1100011,0011,000"])]:
            p = self.invoke("phase7.ew", *events, "--delay", f"q={delay}")
            for row in rows:
                self.assertIn(row, p.stdout.splitlines())

    def test_checks_and_activity_share_schedule(self):
        output = self.invoke(HOLD, "--flip", "3:q", "--flip", "8:q", cmd="check")
        self.assertIn("2 storage flips", output.stdout)
        p = self.invoke(HOLD, "--flip", "3:q", "--flip", "8:q", "--signals", "q",
                        "--group", "total", cmd="switching")
        self.assertEqual(next(csv.DictReader(io.StringIO(p.stdout)))["toggles"], "2")
        # A flip that introduces the only non-clock timestamp must
        # contribute to the automatic horizon, including vector runs.
        p = self.invoke(HOLD+"expect 3 q 0\n", "--flip", "3:q", "--stats")
        self.assertIn("until_ns=3 slots=2", p.stderr)
        self.assertIn("checks=1 failures=0 flips=1", p.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
