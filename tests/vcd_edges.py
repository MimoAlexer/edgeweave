"""VCD structure, identifiers, timing conversion and rejection boundaries."""

import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

MAX = 2**64 - 1
HEADER = "$timescale 1 ns $end\n$var wire 1 ! f $end\n$enddefinitions $end\n"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class VcdEdges(unittest.TestCase):
    def cli(self, waveform, *opts, status=0):
        p = subprocess.run([EXE, "activity", "-", *opts], input=waveform, text=True,
                           capture_output=True, timeout=12)
        self.assertEqual(p.returncode, status, p.stderr)
        if status == 2:
            self.assertIn("VCD", p.stderr)
            self.assertIn("line ", p.stderr)
        return p

    def test_scope_and_range_syntax(self):
        vcd = """\ufeff
    $timescale 10ps $end
    $date
        Tuesday
    $end
    $scope module top $end
      $var reg 1 ! f $end
      $scope module cell $end
        $var logic 2 # bus [4:3] $end
        $var bit 1 $ bus[1] $end
        $var integer 2 id2 word $end
      $upscope $end
    $upscope $end
    $enddefinitions $end
    #0 $dumpvars 0! b10 # 1$ bX id2 $end
    $comment No signal updates in comments. #8 0$ $end
    #100 1! #100 0! 0$ b01 # #200 $dumpall B1 id2 $end
    #500
"""
        result = self.cli(vcd, "--stats")
        self.assertIn("until_ns=5", result.stderr)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual([r["signal"] for r in rows],
                         ["f", "cell__bus[4]", "cell__bus[3]", "cell__bus[1]",
                          "cell__word[1]", "cell__word[0]"])
        self.assertEqual([r["last"] for r in rows], list("001001"))
        self.assertEqual([r["changes"] for r in rows], list("011111"))
        self.assertEqual(rows[-1]["x_samples"], "2")
        self.assertEqual(rows[-1]["high_samples"], "4")

    def test_full_unsigned_range(self):
        result = self.cli(HEADER + f"#0 0! #{MAX} 1!", "--stats")
        row = next(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual(row["low_samples"], str(MAX))
        self.assertEqual(row["high_samples"], "1")
        for scale, ticks, ns in [("100 fs", 10000, 1), ("100us", 1, 100000),
                                 ("10 ms", 2, 20000000), ("1 s", 3, 3000000000)]:
            result = self.cli(HEADER.replace("1 ns", scale) + f"1! #{ticks}", "--stats")
            self.assertIn(f"until_ns={ns} ", result.stderr)

    def test_bad_headers(self):
        for vcd in [
                "$enddefinitions $end", "$timescale 1ns $end $enddefinitions $end",
                HEADER.replace("1 ns", "3 ns"), HEADER.replace("1 ns", "1psx"),
                HEADER.replace("1 ns", "ns"), HEADER.replace("wire 1", "wire 0"),
                HEADER.replace("wire 1", "real 1"), HEADER.replace("wire 1", "wire 65537"),
                HEADER.replace(" f ", " f [3:0] "), HEADER.replace(" f ", " f [0:3] "),
                HEADER.replace("$enddefinitions", "$var reg 2 ! other $end $enddefinitions"),
                HEADER.replace("$enddefinitions", "$var reg 1 % f $end $enddefinitions"),
                HEADER.replace("$enddefinitions", "$timescale 1ns $end $enddefinitions"),
                "$upscope $end\n" + HEADER, "$scope module open $end " + HEADER,
                "$scope module a $end $upscope $end $scope module b $end $upscope $end " + HEADER,
                "$comment unclosed", "$garbage $end\n" + HEADER,
                HEADER.replace("$enddefinitions $end", "$enddefinitions broken")]:
            with self.subTest(header=vcd[:130]):
                self.cli(vcd + "\n#0 1!", status=2)

    def test_bad_changes_including_unobserved_tail(self):
        for body in ["#0", "z!", "1?", "b11 !", "b !", "#-1 0!", "#1 0! #0 1!",
                     "$dumpvars 1!", "$dumpvars #0 $end", "$dumpvars $dumpall $end",
                     "$dumpvars 1! $end $dumpvars 0! $end", "$dumpoff 1! $end",
                     "#1 $dumpvars 0! $end", "0! #1 1! #3 b101 !", "0! $end",
                     f"0! #{MAX + 1}", "0! #5 $comment truncated"]:
            with self.subTest(body=body):
                self.cli(HEADER + body, "--until", "0", status=2)
        self.cli(HEADER.replace("1 ns", "1 ps") + "1! #1001 0!", status=2)
        self.cli(HEADER.replace("1 ns", "100 s") + f"0! #{MAX}", status=2)
        self.cli(HEADER.replace("wire 1", "wire 2") + "0!", status=2)

    def test_packed_cpu_and_multicharacter_identifier_roundtrip(self):
        cells = [f"input pin{i} {i % 2}\nat {i + 1} pin{i} x" for i in range(160)]
        for net in [(EXAMPLES / "sum_cpu.ew").read_text(), "\n".join(cells)]:
            with tempfile.TemporaryDirectory() as directory:
                trace = Path(directory) / "binary waves"
                source = Path(directory) / "reference.vcd"
                run = subprocess.run([EXE, "run", "-", "--vcd", trace], input=net,
                                     text=True, capture_output=True, check=True, timeout=12)
                source.write_text(run.stdout)
                result = subprocess.run([EXE, "compare", trace, source, "--stats"], text=True,
                                        capture_output=True, timeout=12)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("mismatching_signals=0", result.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
