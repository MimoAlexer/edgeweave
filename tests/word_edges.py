"""Bus inference, bit-level feedback, delay and example acceptance tests."""

import csv
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class WordEdges(unittest.TestCase):
    def cli(self, *args, text="", status=0):
        p = subprocess.run([EXE, *args], input=text, text=True, timeout=12, capture_output=True)
        self.assertEqual(p.returncode, status, f"{args!r}: {p.stderr}")
        if status:
            self.assertTrue(p.stderr)
        return p

    def test_word_counter_matches_scalar(self):
        old = self.cli("run", EXAMPLES / "counter.ew")
        new = self.cli("run", EXAMPLES / "counter_word.ew")
        scalar = list(csv.reader(old.stdout.splitlines()))
        packed = list(csv.reader(new.stdout.splitlines()))
        self.assertEqual(packed[0], ["time_ns", "tick", "en", "q[3:0]"])
        self.assertEqual(packed[1:], [[*row[:3], "".join(row[3:])] for row in scalar[1:]])

    def test_alu_acceptance_and_replay(self):
        alu = EXAMPLES / "alu.ew"
        result = self.cli("run", alu, "--vectors", EXAMPLES / "alu.csv", "--stats")
        self.assertIn("checks=110 failures=0", result.stderr)
        self.assertIn("6,000000x1,00000011,00,000001x0,x,0\n", result.stdout)
        self.assertEqual(self.cli("run", alu, "--vectors", "-", text=result.stdout).stdout,
                         result.stdout)

    def test_bitwise_inertial_delays(self):
        # At t=1 only bit 0 of the sum changes. Other lanes must keep their
        # time-3 timers. Arithmetic helpers must not add multiple gate delays.
        text = """input a 0000
input b 0000
gate out ADD a b after 3
at 1 a[0] 1
at 10 b 1111
at 12 b 0000
at 15 a 1111
at 20 b 0001
probe out
until 24
"""
        result = self.cli("run", "-", text=text)
        self.assertEqual(result.stdout, "time_ns,out[3:0]\n0,xxxx\n3,000x\n4,0001\n18,1111\n23,0000\n")

    def test_feedback_and_witness(self):
        # The shift breaks all self-dependencies by grounding bit zero.
        net = "gate q[3:0] SHL q 1\nprobe q\n"
        self.assertEqual(self.cli("run", "-", text=net).stdout, "time_ns,q[3:0]\n0,0000\n")
        bad = "gate q[3:0] CAT q[3:1] input_bit\ninput input_bit 0\n"
        result = self.cli("check", "-", text=bad, status=2)
        self.assertIn("combinational cycle: q[1] -> q[1]", result.stderr)
        self.assertIn("cycle", self.cli("check", "-", status=2,
                      text="gate loop ADD loop a\ninput a 000\n").stderr)

    def test_backward_width_inference(self):
        result = self.cli("run", "-", text="""input bit 1
gate x SHL x 1
gate pair CAT x bit
gate word[4:0] CAT pair bit
probe x pair word
""")
        self.assertEqual(result.stdout,
                         "time_ns,x[2:0],pair[3:0],word[4:0]\n0,000,0001,00011\n")
        result = self.cli("run", "-", text="gate x SHR x 1\ngate pair[7:0] CAT x x\n")
        self.assertIn("x[3:0],pair[7:0]", result.stdout)

    def test_arithmetic_carry_dependencies(self):
        legal = """input bit 0
input b 11
gate a CAT sum[0] bit
gate sum ADD a b after 4
probe sum
until 12
"""
        self.assertEqual(self.cli("run", "-", text=legal).stdout,
                         "time_ns,sum[1:0]\n0,xx\n4,x1\n8,01\n")
        illegal = legal.replace("CAT sum[0] bit", "CAT bit sum[1]")
        failed = self.cli("check", "-", text=illegal, status=2)
        self.assertIn("cycle", failed.stderr)
        self.assertIn("a[0]", failed.stderr)
        self.assertIn("sum[1]", failed.stderr)

    def test_delayed_feedback_lanes(self):
        text = "gate q[3:0] SHR q 1 after 1\nprobe q\nuntil 4\n"
        result = self.cli("run", "-", text=text)
        self.assertEqual(result.stdout,
                         "time_ns,q[3:0]\n0,xxxx\n1,0xxx\n2,00xx\n3,000x\n4,0000\n")

    def test_forward_concat_and_shifts(self):
        result = self.cli("run", "-", text="""gate raw CAT hi lo
gate hi CAT a b
gate lo CAT b c
gate out NOT raw
gate all_zero SHL raw 18446744073709551615
gate all_zero2 SHR raw 6
input a 0
input b 10
input c 1
probe raw out all_zero all_zero2
""")
        self.assertEqual(result.stdout.splitlines()[-1], "0,010101,101010,000000,000000")

    def test_select_clock_lane(self):
        result = self.cli("run", "-", text="""input pins 00
dff q pins[1] pins[0] init 0
at 3 pins 11
at 4 pins 00
at 5 pins[0] 1
probe q
""")
        self.assertEqual(result.stdout, "time_ns,q\n0,0\n3,1\n5,0\n")

    def test_malformed_buses(self):
        prefix = "input a[3:0] 0000\ninput b 0\n"
        bad = [
            "input v[0:3] 0000", "input v[3:0] 000", "input v[3:0] 00z0",
            "input v[2:1] 00", "input v[2] 0", "clock c[1:0] 1",
            "gate g BUF a[4]", "gate g BUF a[0:3]", "gate g BUF a[:2]",
            "gate g BUF a[[1]]", "gate g BUF a[1:0:0]", "gate g BUF missing[2:0]",
            "gate g BUF b[0]", "gate g MUX a a a", "gate g XOR a b",
            "gate g SHL a -1", "gate g SHR a 1.5", "gate g SHL a b",
            "gate g CAT g a", "gate g CAT x a\ngate x BUF g",
            "gate g[1:0] EQ a a", "dff state a a init 0000",
            "at 5 a 1", "at 5 a 0000\nat 5 a[2] 1", "at 0 a[2:1] xx0",
            "expect 0 a[3:0] 0000\nexpect 0 a[1:0] 00", "probe a a[0]",
            "probe a[3:2] a[2:0]", "probe a[65536]", "input v[65536:0] 0",
        ]
        for statement in bad:
            with self.subTest(statement=statement):
                result = self.cli("check", "-", text=prefix + statement, status=2)
                self.assertIn("line ", result.stderr)

    def test_invalid_trace_ranges_and_cells(self):
        bad = [
            "time_ns,q[1:0],q[1]\n0,10,1\n", "time_ns,q[1],q\n0,1,0\n",
            "time_ns,q,q[0]\n0,1,0\n", "time_ns,q[3:0]\n0,x\n",
            "time_ns,q[1:0]\n0,00\n1,01z\n", "time_ns,q[1:2]\n0,11\n",
            "time_ns,q[1:0]\n0,00\n1,z1\n",
        ]
        for trace in bad:
            with self.subTest(trace=trace):
                self.cli("activity", "-", text=trace, status=2)
        valid = "time_ns,q[3:0]\n0,0011\n"
        for names in ("q,q[0]", "q[3:2],q[2:1]", "q[4]"):
            self.cli("activity", "-", "--signals", names, text=valid, status=2)
        rows = self.cli("activity", "-", "--signals", "q[2:1]", text=valid).stdout
        self.assertEqual([row["signal"] for row in csv.DictReader(rows.splitlines())],
                         ["q[2]", "q[1]"])

    def test_vector_overlap(self):
        with tempfile.TemporaryDirectory() as folder:
            design = Path(folder) / "design.ew"
            design.write_text("input a 0000\ngate q NOT a\n")
            for data in ["time_ns,a,a[2:1]\n0,0001,00\n", "time_ns,q,q[0]\n0,1111,1\n",
                         "time_ns,a\n0,00\n", "time_ns,drive.q[1]\n0,0\n"]:
                self.cli("run", design, "--vectors", "-", text=data, status=2)

    def test_hidden_helpers_are_not_probes(self):
        text = "input a 1111\ninput b 0001\ngate sum ADD a b\ngate low SHR sum 3\n"
        result = self.cli("run", "-", text=text)
        self.assertEqual(result.stdout,
                         "time_ns,a[3:0],b[3:0],sum[3:0],low[3:0]\n0,1111,0001,0000,0000\n")


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
