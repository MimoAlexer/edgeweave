"""Direction-sensitive captures, exact sums, overlays and observed waveforms."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"


class Direction(unittest.TestCase):
    def timing(self, *args, net=None, path="-", code=0):
        p = subprocess.run([EXE, "timing", path, "--edges", *args], input=net,
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stderr)
        return list(csv.DictReader(io.StringIO(p.stdout))), p.stderr

    def test_report_matches_event_time(self):
        data = subprocess.run([EXE, "run", EX / "edge_path.ew"], check=True,
                              text=True, capture_output=True, timeout=8)
        rows = list(csv.DictReader(io.StringIO(data.stdout)))
        observed = {}
        for prior, curr in zip(rows, rows[1:]):
            t = int(curr["time_ns"])
            if t < 20:
                continue
            for signal in ("inverted", "straight"):
                if curr[signal] != prior[signal]:
                    observed[signal, "rise" if curr[signal] == "1" else "fall"] = t - (50 if t >= 50 else 20)
        report, _ = self.timing("--signals", "straight,inverted", path=EX / "edge_path.ew")
        self.assertEqual({(r["endpoint"], r["edge"]): int(r["delay_ns"]) for r in report}, observed)
        self.assertEqual(len(observed), 4)
        _, stats = self.timing("--signals", "straight,inverted", "--top", "1", "--budget", "10",
                               "--quiet", "--stats", path=EX / "edge_path.ew", code=1)
        self.assertIn("endpoints=2 reported=0 worst_ns=16 violations=3 edge_paths=4", stats)
        self.assertIn("longest to inverted rise", stats)

    def test_different_control_pins_and_ties(self):
        net = """clock clk 5
input x 1
gate en BUF x after 5/1
gate clear NOT x after 3/8
gate d BUF x after 5/4
dff out d clk init 0 enable en reset clear 1 after 50
until 20
"""
        rows, _ = self.timing("--captures", net=net)
        self.assertEqual([(r["edge"], r["delay_ns"], r["path"], r["source_edge"]) for r in rows],
                         [("fall", "8", "x -> clear -> out.RESET", "rise"),
                          ("rise", "5", "x -> d -> out.D", "rise")])
        rows, _ = self.timing("--captures", "--delay", "en.rise=6:8", "--case", "1", net=net)
        self.assertEqual(rows[1]["path"], "x -> en -> out.EN")
        self.assertEqual(rows[1]["delay_ns"], "7")

    def test_large_exact_delays_and_unsupported_arguments(self):
        high = 2**64-1
        net = f"""input a 1
gate x BUF a after {high}/2
gate y NOT x after 1/{high}
gate z BUF y after 3/{high}
probe z
"""
        rows, _ = self.timing(net=net)
        self.assertEqual([(r["edge"], r["source_edge"], int(r["delay_ns"])) for r in rows],
                         [("fall", "rise", 3*high), ("rise", "fall", 6)])
        for args in (("--edges",), ("--edge", "rise"), ("--signals", "x,x"), ("--top", "0")):
            self.timing(*args, net=net, code=2)

    def test_read_ports_and_overlays(self):
        rows, _ = self.timing("--image", f"instruction={EX / 'skip.hex'}", "--signals", "instruction[1]",
                              "--delay", "instruction.fall=6", path=EX / "cpu.ew")
        self.assertEqual([(r["edge"], r["delay_ns"], r["launch_clock"]) for r in rows],
                         [("fall", "6", "tick"), ("rise", "1", "tick")])

    def test_measured_tree(self):
        out = subprocess.run([sys.executable, ROOT / "tools/edge_study.py", EXE],
                             text=True, capture_output=True, check=True, timeout=20)
        self.assertTrue(out.stdout.endswith("40,70\n48,112\n56,56\n64,16\n72,2\n"))


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
