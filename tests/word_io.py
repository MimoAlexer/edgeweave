"""Independent checks of packed CSV, VCD, vector replay and lane analysis."""

import csv
import io
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest


DESIGN = """\
input a[3:0] 0000
clock clk 2
gate inv NOT a
dff q[3:0] inv clk init 0000
until 10
"""
DRIVES = "at 2 a 0011\nat 6 a[2:1] 1x\n"
PROBES = "probe clk a inv q\n"
GOLDEN = """\
time_ns,clk,a[3:0],inv[3:0],q[3:0]
0,0,0000,1111,0000
2,1,0011,1100,1100
4,0,0011,1100,1100
6,1,01x1,10x0,10x0
8,0,01x1,10x0,10x0
10,1,01x1,10x0,10x0
"""


class WordIO(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave words ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vcd = self.root / "word trace.vcd"

    def file(self, name, data):
        path = self.root / name
        path.write_text(data, encoding="ascii")
        return path

    def cli(self, *args, code=0):
        result = subprocess.run([EXE, *args], cwd=self.root, capture_output=True,
                                text=True, timeout=10)
        self.assertEqual(result.returncode, code, f"{args!r}\n{result.stderr}")
        return result.stdout

    def decode(self, horizon):
        """Read scalar and packed changes independently, retaining leading zeros."""
        header, body = re.split(r"\$enddefinitions\s+\$end", self.vcd.read_text())
        pattern = (r"\$var\s+wire\s+(\d+)\s+(\S+)\s+([A-Za-z_]\w*)"
                   r"(?:\s+(\[(\d+)(?::(\d+))?\]))?\s+\$end")
        signals = {}
        for size, code, name, suffix, hi, lo in re.findall(pattern, header):
            self.assertNotIn(code, signals)
            self.assertEqual(int(size), int(hi) - int(lo) + 1 if lo else 1)
            signals[code] = (name + suffix, int(size))
        self.assertEqual(len(signals), header.count("$var"))
        rows = [["time_ns", *(name for name, _ in signals.values())]]
        chunks = re.split(r"(?m)^#(\d+)[ \t]*$", body)
        self.assertFalse(chunks[0].strip())
        self.assertEqual(chunks[1], "0")
        levels = {}
        last = -1
        for stamp, block in zip(chunks[1::2], chunks[2::2]):
            self.assertLess(last, int(stamp))
            self.assertLessEqual(int(stamp), horizon)
            last = int(stamp)
            tokens = iter(block.split())
            if last == 0:
                self.assertEqual(next(tokens), "$dumpvars")
            touched = set()
            for token in tokens:
                if token == "$end":
                    self.assertEqual(last, 0)
                    self.assertEqual(list(tokens), [])
                    break
                if token.startswith("b"):
                    value, code = token[1:], next(tokens)
                    self.assertGreater(signals[code][1], 1)
                else:
                    value, code = token[0], token[1:]
                    self.assertEqual(signals[code][1], 1)
                self.assertEqual(len(value), signals[code][1])
                self.assertRegex(value, r"^[01x]+$")
                self.assertNotIn(code, touched)
                self.assertNotEqual(levels.get(code), value)
                touched.add(code)
                levels[code] = value
            else:
                self.assertNotEqual(last, 0, "unterminated $dumpvars")
            if not touched:
                self.assertEqual(last, horizon)
                continue
            self.assertEqual(levels.keys(), signals.keys())
            rows.append([stamp, *(levels[code] for code in signals)])
        return rows

    def test_clocked_replay(self):
        net = self.file("timed.ew", DESIGN + PROBES + DRIVES)
        trace = self.cli("run", net, "--vcd", self.vcd)
        self.assertEqual(trace, GOLDEN)
        self.assertEqual(self.decode(10), list(csv.reader(io.StringIO(GOLDEN))))
        original = self.vcd.read_bytes()

        design = self.file("clean.ew", DESIGN + PROBES)
        replay = self.file("captured.csv", trace)
        self.cli("check", design, "--vectors", replay)
        self.assertEqual(self.cli("run", design, "--vectors", replay, "--vcd", self.vcd), trace)
        self.assertEqual(self.vcd.read_bytes(), original)

        mismatch = self.file("failed.csv", trace.replace("6,1,01x1,10x0,10x0", "6,1,01x1,10x0,1000"))
        self.assertEqual(self.cli("run", design, "--vectors", mismatch, code=1), trace)

        # A full drive and a partial drive reuse the same design in separate files.
        full = self.file("full.csv", "time_ns,drive.a,expect.a,inv,expect.q\n"
                         "2,0011,0011,1100,1100\n6,01x1,01x1,10x0,10x0\n")
        self.assertEqual(self.cli("run", design, "--vectors", full), GOLDEN)
        partial = self.file("parts.csv", "time_ns,a[3],drive.a[2:1],a[0],expect.q[2:1]\n"
                            "2,0,01,1,10\n6,,1x,,0x\n")
        self.assertEqual(self.cli("run", design, "--vectors", partial), GOLDEN)

    def test_slice_probe_encoding(self):
        net = self.file("slice.ew", DESIGN + DRIVES + "probe a[2] inv[3:1] q[3]\n")
        expected = [["time_ns", "a[2]", "inv[3:1]", "q[3]"],
                    ["0", "0", "111", "0"], ["2", "0", "110", "1"], ["6", "1", "10x", "1"]]
        result = self.cli("run", net, "--vcd", self.vcd)
        self.assertEqual(list(csv.reader(io.StringIO(result))), expected)
        self.assertEqual(self.decode(10), expected)

    def test_random_widths_and_unknowns(self):
        invert = str.maketrans("01x", "10x")
        for width in (7, 17, 65):
            with self.subTest(width=width):
                rng = random.Random(9801 + width)
                suffix = f"[{width - 1}:0]"
                net = self.file("invert.ew", f"input d{suffix} {'0' * width}\n"
                                "gate y NOT d\nprobe d y\n")
                rows = [["time_ns", "d" + suffix, "y" + suffix]]
                for i in range(20):
                    value = "01x"[i % 3] * 2 + "".join(rng.choices("0011x", k=width - 2))
                    rows.append([str(i * 3), value, value.translate(invert)])
                vectors = self.file("words.csv", "time_ns,d,expect.y\n" +
                                    "".join(",".join(row) + "\n" for row in rows[1:]))
                result = self.cli("run", net, "--vectors", vectors, "--vcd", self.vcd)
                self.assertEqual(list(csv.reader(io.StringIO(result))), rows)
                self.assertEqual(self.decode(57), rows)

                # Alphabetical sorting would put d[10] before d[2]. Require numeric order.
                packed = self.file("result.csv", result)
                names = [f"d[{i}]" for i in range(width)]
                report = self.cli("activity", packed, "--signals", "d")
                self.assertEqual([line.split(",")[0] for line in report.splitlines()[1:]],
                                 names[::-1])
                lanes = [["time_ns", *names]] + [[t, *d[::-1]] for t, d, _ in rows[1:]]
                lanes[10][-1] = "1"  # d[width - 1] was 0 from time 27 through 29.
                split = self.file("lanes.csv", "".join(",".join(row) + "\n" for row in lanes))
                diff = self.cli("compare", packed, split, "--signals", "d", code=1)
                self.assertEqual(diff.splitlines()[1:], [f"{names[-1]},27,29,0,1"])

    def test_packed_and_split_analysis(self):
        packed = self.file("packed.csv", "time_ns,a[3:0],hold\n"
                           "0,0000,1\n2,1010,1\n5,1x10,0\n8,0011,0\n10,0000,0\n")
        # Same values, different column order and an extra sample at t=3.
        columns = ("time_ns,hold,a[0],a[1],a[2],a[3]\n"
                   "0,1,0,0,0,0\n2,1,0,1,0,1\n3,1,0,1,0,1\n"
                   "5,0,0,1,x,1\n8,0,1,1,0,0\n10,0,0,0,0,0\n")
        split = self.file("split.csv", columns)
        self.cli("compare", packed, split)
        self.cli("compare", split, packed, "--signals", "a")
        wrong = self.file("wrong.csv", columns.replace("5,0,0,1,x,1", "5,0,0,0,x,1"))
        self.cli("compare", packed, wrong, "--signals", "a[0]")
        for selection in ("a", "a[1]"):
            report = self.cli("compare", packed, wrong, "--signals", selection, code=1)
            self.assertEqual(report.splitlines()[1:], ["a[1],5,7,1,0"])

        for trace in (packed, split):
            report = self.cli("activity", trace, "--signals", "a")
            self.assertEqual(report.splitlines()[1:], [
                "a[3],0,0,2,1,1,0,5,6,0,,6,0",
                "a[2],0,0,2,0,0,2,8,0,3,,,0",
                "a[1],0,0,2,1,1,0,3,8,0,,8,0",
                "a[0],0,0,2,1,1,0,9,2,0,,2,0",
            ])
            pulse = self.cli("activity", trace, "--signals", "a[0]", "--min-pulse", "3", code=1)
            self.assertEqual(pulse.splitlines()[1:], ["a[0],0,0,2,1,1,0,9,2,0,,2,1"])
            self.cli("activity", trace, "--signals", "a[2]", "--reject-x", code=1)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/word_io.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
