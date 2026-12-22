"""Acceptance tests for transport collision rules, timing reports and delay axes."""
import csv
import io
import itertools
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ROOT / "examples/pulse_train.ew"
MAX = 2**64-1


class Edges(unittest.TestCase):
    def cli(self, cmd, text, *args, status=0):
        p = subprocess.run([EXE, cmd, "-", *args], input=text, text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, status, f"{text}\n{args}\n{p.stderr}")
        return p

    def test_nominal_arrival_ties_and_reversals(self):
        for width in (1, 2, 3, 4, 5, 6):
            design = f"""input a 0
gate out BUF a after 5/2 transport
at 20 a 1
at {20+width} a 0
probe out
until 35
"""
            p = self.cli("run", design, "--stats")
            expected = "time_ns,out\n0,x\n2,0\n"
            if width > 3:
                expected += f"25,1\n{22+width},0\n"
            self.assertEqual(p.stdout, expected)
            self.assertIn(f"cancellations=0 retractions={int(width <= 3)}", p.stderr)

    def test_sampling_and_post_commit_glitches(self):
        net = """input a 0
input direct 1
clock tick 5
dff q a tick init 0
gate mixed XOR q a after 2 transport
gate arriving BUF direct after 5/3 transport
dff sampled arriving tick init 0
at 5 a 1
at 15 a 0
probe mixed arriving sampled
always 2 20 mixed 0
expect 5 sampled 1
until 20
"""
        trace = self.cli("run", net).stdout
        self.assertEqual(trace, "time_ns,mixed,arriving,sampled\n0,x,x,0\n2,0,x,0\n5,0,1,1\n")

    def test_repeated_read_levels_and_explicit_mode(self):
        # RAM is held read-only. Both lookup ports track the high bit of an
        # address even when its low bit changes during a pending transition.
        net = """input addr 00
const off 0
clock clk 2
rom code addr 0 0 1 1 after 6/4 transport
ram q addr addr off off clk init 0 0 1 1 after 6/4 transport
gate ref BUF addr[1] after 6/4 transport
gate hold BUF addr[1] after 6/4 inertial
at 5 addr 10
at 6 addr 11
at 10 addr 00
at 11 addr 01
probe code q ref hold
until 20
"""
        result = self.cli("run", net, "--stats")
        self.assertEqual(result.stdout, "time_ns,code,q,ref,hold\n0,x,x,x,x\n4,0,0,0,0\n"
                                        "11,1,1,1,0\n14,0,0,0,0\n")
        self.assertIn("cancellations=1 retractions=0", result.stderr)

    def test_near_uint64_end(self):
        net = f"""input a 1
gate b BUF a after {MAX}/1 transport
at {MAX-1} a 0
probe b
until {MAX}
"""
        p = self.cli("run", net, "--stats")
        self.assertIn("retractions=1", p.stderr)
        self.assertEqual(p.stdout, f"time_ns,b\n0,x\n{MAX},0\n")
        p = self.cli("run", net.replace("input a 1", "input a 0").replace(" a 0\nprobe", " a 1\nprobe"))
        self.assertEqual(p.stdout, "time_ns,b\n0,x\n1,0\n")

    def test_edge_sweep_matches_independent_runs(self):
        net = """input a 0
gate q BUF a after 5 transport
at 12 a 1
at 15 a 0
at 16 a x
at 20 a 1
at 28 a 0
probe q
until 40
"""
        delays = ("--delay", "q.fall=2:6:2", "--delay", "q.rise=1:7:3")
        sweep = self.cli("sweep", net, *delays)
        head, *rows = list(csv.reader(io.StringIO(sweep.stdout)))
        self.assertEqual(head[1:3], ["delay.q.fall", "delay.q.rise"])
        self.assertEqual(len(rows), 9)
        for i, (fall, rise) in enumerate(itertools.product((2, 4, 6), (1, 4, 7))):
            explicit = self.cli("run", net.replace("after 5", f"after {rise}/{fall}"))
            replay = self.cli("run", net, "--case", str(i), *delays)
            self.assertEqual(explicit.stdout, replay.stdout)
            samples = self.cli("activity", explicit.stdout, "--until", "40")
            fields = list(csv.reader(io.StringIO(samples.stdout)))[1]
            self.assertEqual(rows[i], [str(i), str(fall), str(rise), "pass", "0", "0", *fields])

        for suffix, flags in (("1/5", ["--delay", "q.rise=1"]), ("5/4", ["--delay", "q.fall=4"]),
                              ("3/3", ["--delay", "q=3"])):
            explicit = self.cli("run", net.replace("after 5", "after "+suffix))
            self.assertEqual(explicit.stdout, self.cli("run", net, *flags).stdout)
        zero = net.replace("after 5", "after 0")
        for flags in (["--delay", "q.rise=5", "--delay", "q.fall=2"],
                      ["--delay", "q.fall=2", "--delay", "q.rise=5"]):
            self.assertEqual(self.cli("run", zero, *flags).stdout,
                             self.cli("run", net.replace("after 5", "after 5/2")).stdout)

    def test_delay_and_cone_reports(self):
        timing = self.cli("timing", TRAIN.read_text(), "--signals", "t3,i3,flat")
        rows = {r["endpoint"]: r["delay_ns"] for r in csv.DictReader(io.StringIO(timing.stdout))}
        self.assertEqual(rows, {"t3": "15", "i3": "15", "flat": "14"})
        cone = self.cli("cone", TRAIN.read_text(), "--signals", "t1,i1", "--format", "json")
        nodes = {n["name"]: n for n in json.loads(cone.stdout)["nodes"]}
        for name, mode in (("t1", "transport"), ("i1", "inertial")):
            self.assertEqual([nodes[name][k] for k in ("rise_ns", "fall_ns", "delay_ns", "mode")],
                             [3, 4, 4, mode])
        dot = self.cli("cone", TRAIN.read_text(), "--signals", "t1")
        self.assertIn("+3/4 ns transport", dot.stdout)

    def test_malformed_delays_and_axis_overlaps(self):
        for tail in ("transport", "after transport", "after 2/0", "after 0/1", "after /3", "after 2/",
                     "after 1//3", "after 1/3/4", "after 2/4 unknown", "after 1 transport inertial",
                     "after 1/4/ inertial", f"after 1/{MAX+1}", "after 1 transport transport"):
            with self.subTest(tail=tail):
                self.cli("check", f"input a 0\ngate b BUF a {tail}\n", status=2)
        net = "clock c 5\ninput a 00\ngate y NOT a\ndff z y c init 10\nuntil 10\n"
        for specs in (["c.fall=1"], ["z.rise=3"], ["y.rise=0"], ["y.fall=1"],
                      ["y.rise=1", "y[0].rise=2"], ["y=1", "y.fall=4"],
                      ["y[0].fall=3", "y.rise=1"], ["y.up=1"], ["y[0].rise=-1"]):
            with self.subTest(specs=specs):
                args = [word for spec in specs for word in ("--delay", spec)]
                self.cli("check", net, *args, status=2)
        self.cli("check", net.replace("init 10", "init 10 after 3/4"), status=2)
        self.cli("check", net.replace("init 10", "init 10 after 2 transport"), status=2)

    def test_full_pulse_study(self):
        result = subprocess.run([sys.executable, ROOT / "tools/pulse_study.py", EXE],
                                capture_output=True, text=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1,728 delay settings", result.stdout)
        self.assertIn("6 of 16 delay families", result.stdout)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
