"""Differential VCD import tests against independently sampled dense CSV."""

import csv
import io
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest


def compact(word):
    # Retain a leading zero before x so the VCD reader extends with zeros.
    if word.startswith("x"):
        return "x" + word.lstrip("x")
    tail = word.lstrip("0")
    return "0" + tail if not tail or tail.startswith("x") else tail


def dense(names, events, end):
    rows = ["time_ns," + ",".join(names)]
    for t in range(end + 1):
        levels = events[max(when for when in events if when <= t)]
        rows.append(",".join([str(t), *levels]))
    return "\n".join(rows) + "\n"


def random_waveform(seed, timescale, tick_ps):
    rng = random.Random(seed)
    step = max(1, tick_ps // 1000)
    lines = ["$date Generated test data $end", "$version independent writer $end",
             "$comment Two names refer to the same packed signal. $end",
             f"$timescale {timescale} $end", "$scope module bench $end",
             "$var wire 1 ! flag $end", "$var wire 7 b1 word [6:0] $end",
             "$var wire 3 @ tag [2:0] $end", "$var wire 7 b1 alias_word [6:0] $end",
             "$upscope $end", "$enddefinitions $end"]
    changes = {}
    for i in sorted({0, 2, 4, 8, 25, *rng.sample(range(1, 25), 10)}):
        t = i * step
        stamp = f"#{t * 1000 // tick_ps}"
        lines.append(stamp)
        if not i:
            lines.append("$dumpvars")
        flag = rng.choice("01x")
        word = "".join(rng.choices("0011x", k=7))
        tag = "".join(rng.choices("0011x", k=3))
        if i and i % 2 == 0:
            # A second block at the same physical time replaces both changes.
            lines.extend(["b1 b1", "0!", stamp])
        lines.extend([flag + "!", f"b{compact(word)} b1", "bx @", f"b{compact(tag)} @"])
        if not i:
            lines.append("$end")
        changes[t] = (flag, word, tag, word)
    end = 31 * step
    lines.append(f"#{end * 1000 // tick_ps}")
    names = ["flag", "word[6:0]", "tag[2:0]", "alias_word[6:0]"]
    return "\n".join(lines) + "\n", dense(names, changes, end)


class VcdImport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave waveforms ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def save(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="ascii")
        return path

    def report(self, *args, stream=""):
        p = subprocess.run([EXE, *args, "--stats"], input=stream, text=True,
                           capture_output=True, timeout=12)
        self.assertIn(p.returncode, (0, 1), f"{args!r}\n{p.stderr}")
        stats = dict(re.findall(r"\b([a-z_]+)=(\d+)\b", p.stderr))
        self.assertIn("until_ns", stats)
        return p.returncode, p.stdout, stats

    def equivalent(self, vcd, reference):
        # Extensions are intentionally uninformative. Stdin has no suffix.
        imported = self.save("observed.csv", vcd)
        native = self.save("reference.vcd", reference)
        same = self.report("compare", native, native)
        self.assertEqual(same[0], 0)
        self.assertEqual(self.report("compare", native, imported), same)
        self.assertEqual(self.report("compare", "-", native, stream=vcd), same)
        baseline = self.report("activity", native)
        self.assertEqual(self.report("activity", imported), baseline)
        self.assertEqual(self.report("activity", "-", stream=vcd), baseline)
        return imported, native

    def test_nonzero_first_timestamp_aliases_and_extension(self):
        vcd = """$comment No initial dump. Unassigned nets are x. $end
$timescale 100 ps $end
$scope module test $end
$var wire 1 ! flag $end
$var wire 4 F data [3:0] $end
$var wire 4 F mirror [3:0] $end
$upscope $end
$enddefinitions $end
#20
1!
b1 F
#40
b1110 F
0!
#40
1!
bx10 F
#70
b0x F
#90
b0 F
#130
"""
        levels = {0: ("x", "xxxx"), 2: ("1", "0001"), 4: ("1", "xx10"),
                  7: ("1", "000x"), 9: ("1", "0000")}
        events = {t: (flag, word, word) for t, (flag, word) in levels.items()}
        reference = dense(["flag", "data[3:0]", "mirror[3:0]"], events, 13)
        waveform, _ = self.equivalent(vcd, reference)
        code, text, stats = self.report("activity", waveform, "--signals", "flag")
        self.assertEqual((code, stats["until_ns"]), (0, "13"))
        row = next(csv.DictReader(io.StringIO(text)))
        self.assertEqual((row["high_samples"], row["x_samples"]), ("12", "2"))

    def test_random_scales_and_mismatches(self):
        scales = [("1ns", 1000), ("10 ns", 10000), ("1 ps", 1), ("100ps", 100)]
        for seed in range(8):
            scale, period = scales[seed % len(scales)]
            with self.subTest(seed=seed, timescale=scale):
                left, csv_left = self.equivalent(*random_waveform(seed, scale, period))
                other, sample = random_waveform(seed + 100, scale, period)
                right = self.save("other waveform", other)
                csv_right = self.save("other samples", sample)
                bounds = ["--from", "3", "--until", "28", "--signals", "word[5:2],tag[1],flag"]
                baseline = self.report("compare", csv_left, csv_right, *bounds)
                self.assertEqual(baseline[0], 1)
                self.assertEqual(self.report("compare", left, right, *bounds), baseline)
                self.assertEqual(self.report("compare", left, "-", *bounds, stream=other), baseline)
                options = [*bounds, "--min-pulse", "3", "--reject-x"]
                self.assertEqual(self.report("activity", left, *options),
                                 self.report("activity", csv_left, *options))

    def test_exporter_to_importer(self):
        net = """clock tick 4
input d[4:0] 00000
dff q[4:0] d tick init 10010
at 4 d 11001
at 7 d 0xx10
at 20 d 10101
probe tick d[4:2] d[0] q
until 23
"""
        vcd = self.root / "exported.vcd"
        run = subprocess.run([EXE, "run", "-", "--vcd", vcd], input=net, text=True,
                             capture_output=True, timeout=12)
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = list(csv.reader(io.StringIO(run.stdout)))
        changes = {int(t): values for t, *values in rows[1:]}
        self.assertLess(max(changes), 23)
        self.equivalent(vcd.read_text(encoding="ascii"), dense(rows[0][1:], changes, 23))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/vcd.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
