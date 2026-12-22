"""Unequal clock phases in state search, delay grids and graph reports."""
import csv
import io
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

MAX = (1 << 64) - 1
TOP = """clock t 3/7 first 11
const one 1
dff a one t init 0
dff b a t init 0 edge falling
dff q b t init 0
probe q
"""
CLOCK = "clock t 4\nprobe t\nuntil 25\n"


def cmd(*args, stdin=None):
    return subprocess.run([EXE, *args], input=stdin, capture_output=True, text=True, timeout=10)


def times(p):
    return [int(row["time_ns"]) for row in csv.DictReader(io.StringIO(p.stdout))]


class Shapes(unittest.TestCase):
    def invoke(self, command, design, *args, code=0):
        p = cmd(command, "-", *args, stdin=design)
        self.assertEqual(p.returncode, code, (design, args, p.stderr))
        return p

    def test_period_start_and_shape_guards(self):
        for spec in ("0/5", "5/0", "3//7", "2//", "/2", "4/", "4/1/2", "1 / 2", "2 3",
                     "1 first 0", "2/3 first -1", "3 first", "2 last 5", "2 first 2 first 7",
                     f"1/{MAX+1}", f"1 first {MAX+1}"):
            with self.subTest(spec=spec):
                self.invoke("check", f"clock t {spec}\n", code=2)
        for specs in (["t.first=0"], ["t.low=0"], ["t.high=0:1"], ["t.phase=4"],
                      ["t.rise=4"], ["t.first=1", "t.first=2"], ["t.low=3", "t.low=2"],
                      ["t=3", "t.high=7"], ["t.low=7", "t=3"], ["y.high=2"],
                      ["d.first=5"], ["y.low=1"], ["q.first=5"]):
            args = [x for spec in specs for x in ("--delay", spec)]
            design = CLOCK + "input d 0\ngate y NOT d\ndff q d t init 0\n"
            with self.subTest(specs=specs):
                self.invoke("check", design, *args, code=2)

    def test_reachability_timestamps_and_horizons(self):
        for net, edges in [(TOP, [0, 11, 18, 21]),
                           (TOP.replace(" edge falling", ""), [0, 11, 21, 31]),
                           (TOP.replace("init 0\n", "init 0 edge falling\n"), [0, 18, 28, 38]),
                           (TOP.replace("first 11", f"first {MAX-10}"), [0, MAX-10, MAX-3, MAX])]:
            with self.subTest(edges=edges):
                args = ["--target", "q=1", "--fixed", "--stats"]
                out = self.invoke("reach", net + f"until {edges[-1]}\n", *args)
                self.assertEqual(times(out), edges)
                self.assertIn(f"time_ns={edges[-1]}", out.stderr)
                bounded = self.invoke("reach", net + f"until {edges[-1]-1}\n", *args, code=1)
                self.assertIn("bounded", bounded.stderr)
                self.assertFalse(bounded.stdout)
                with tempfile.TemporaryDirectory() as tmp:
                    witness = Path(tmp) / "reach.csv"
                    witness.write_text(out.stdout)
                    self.invoke("run", net, "--vectors", witness, "--quiet")

    def test_unrepresentable_clock_period(self):
        body = f"clock t {MAX}/{MAX-1} first 1\nconst one 1\ndff f one t init 0 edge falling\n"
        p = self.invoke("reach", body, "--fixed", "--target", "f=1")
        self.assertEqual(times(p), [0, MAX])
        too_late = body.replace(f"/{MAX-1}", f"/{MAX}")
        p = self.invoke("reach", too_late, "--fixed", "--target", "f=1", "--stats", code=1)
        self.assertIn("depth=0", p.stderr)
        multi = TOP.replace("3/7 first 11", f"{MAX}/3 first 5")
        p = self.invoke("reach", multi, "--fixed", "--target", "q=1", "--stats", code=1)
        self.assertIn("depth=2", p.stderr)
        self.assertIn("time_ns=8", p.stderr)

    def test_clocked_equivalence_and_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "other.ew"
            args = ["--clocked", "--fixed", "--replay"]
            for other in ("4/7 first 11", "3/8 first 11", "3/7 first 12"):
                path.write_text(TOP.replace("3/7 first 11", other))
                self.invoke("equiv", TOP, path, *args, code=2)
            path.write_text(TOP.replace(" first 11", ""))
            self.invoke("equiv", TOP.replace("first 11", "first 3"), path, *args)
            path.write_text(TOP.replace("dff q b", "dff q one"))
            p = self.invoke("equiv", TOP, path, *args, code=1)
            self.assertEqual(times(p), [0, 11])
            vectors = Path(temp) / "difference.csv"
            vectors.write_text(p.stdout)
            self.invoke("run", TOP, "--vectors", vectors)
            self.invoke("run", path.read_text(), "--vectors", vectors, code=1)

    def test_shape_metadata(self):
        for spec in ("3", "3/7", "3 first 12", "3/7 first 11"):
            body = f"clock t {spec}\n"
            p = self.invoke("cone", body, "--format", "json", "--signals", "t")
            node = json.loads(p.stdout)["nodes"][0]
            if "/" in spec:
                self.assertNotIn("half_period_ns", node)
                self.assertEqual((node["low_ns"], node["high_ns"]), (3, 7))
            else:
                self.assertEqual(node["half_period_ns"], 3)
            if spec != "3":
                self.assertEqual(node["first_rise_ns"], int(spec.split()[-1]) if "first" in spec else 3)
            else:
                self.assertNotIn("first_rise_ns", node)
        dot = self.invoke("cone", TOP, "--signals", "t")
        self.assertIn("low 3 ns  high 7 ns  first 11 ns", dot.stdout)

    def test_replay_grid_order_and_defaults(self):
        grid = ["--delay", "t.low=2:4:2", "--delay", "t.high=1:5:4", "--delay", "t.first=3:9:6"]
        report = self.invoke("sweep", CLOCK, *grid, "--signals", "t")
        rows = list(csv.DictReader(io.StringIO(report.stdout)))
        self.assertEqual(len(rows), 8)
        for case, (low, high, first) in enumerate(itertools.product((2, 4), (1, 5), (3, 9))):
            row = rows[case]
            self.assertEqual([int(row["delay.t." + k]) for k in ("low", "high", "first")],
                             [low, high, first])
            p = self.invoke("run", CLOCK, *grid, "--case", str(case))
            direct = CLOCK.replace("t 4", f"t {low}/{high} first {first}")
            self.assertEqual(p.stdout, self.invoke("run", direct).stdout)
        a = self.invoke("run", CLOCK, "--delay", "t.low=8")
        self.assertEqual(times(a), [0, 8, 12, 20, 24])
        b = self.invoke("run", CLOCK, "--delay", "t.first=7", "--delay", "t=3")
        self.assertEqual(times(b), [0, 7, 10, 13, 16, 19, 22, 25])


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
