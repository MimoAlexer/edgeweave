"""Black-box tests for CSV stimulus, assertions, and waveform replay."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


INVERTER = "input a 0\ngate y NOT a\nprobe a y\n"


def shift_fixture():
    # q7..q0 must be the most recent eight serial bits, padded on the left.
    # Slicing the serial history avoids simulating individual registers.
    stages = [f"q{i}" for i in range(8)]
    names = ["d", "tick", *reversed(stages)]
    net = ["input d 0", "clock tick 2"]
    net += [f"dff {q} {pin} tick init 0" for q, pin in zip(stages, ["d", *stages[:-1]])]
    net.append("probe " + " ".join(names))
    data = "00000000" + "".join(random.Random(2718).choices("0011x", k=128))
    expected = [["time_ns", *names], ["0", "0", "0", *data[:8]]]
    actions = []
    for n in range(1, 129):
        t = 4 * n - 2
        window = data[n:n + 8]
        bit = window[-1]
        actions.append([t, bit, *([""] * 10)])
        actions.append([t, "", bit, "1", *window])
        expected += [[str(t), bit, "1", *window], [str(t + 2), bit, "0", *window]]
    # The final clock expectation extends the inferred horizon past the last drive.
    actions.append([512, "", "", "0", *([""] * 8)])
    vectors = io.StringIO(newline="")
    writer = csv.writer(vectors)
    writer.writerow(["time_ns", "drive.d", "expect.d", *names[1:]])
    writer.writerows(reversed(actions))
    return "\n".join(net) + "\n", vectors.getvalue(), expected


class Vectors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="edgeweave vectors ")
        self.addCleanup(temp.cleanup)
        self.net = Path(temp.name) / "design.ew"
        self.csv = Path(temp.name) / "test cases.csv"

    def cli(self, net, vectors, *options, command="run", stdin=None, code=0):
        self.net.write_bytes(net.encode("ascii"))
        self.csv.write_bytes(vectors.encode("ascii"))
        args = [EXE, command, "-" if stdin in ("net", "both") else self.net,
                "--vectors", "-" if stdin in ("csv", "both") else self.csv, *options]
        stream = {"net": net, "csv": vectors}.get(stdin, "")
        result = subprocess.run(args, input=stream, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, f"{args!r}\n{result.stderr}")
        if code:
            self.assertTrue(result.stderr.strip())
        return result

    def test_shift_register_and_replay(self):
        net, vectors, expected = shift_fixture()
        self.cli(net, vectors, command="check")
        trace = self.cli(net, vectors).stdout
        self.assertEqual(list(csv.reader(io.StringIO(trace))), expected)
        # Bare input columns drive. Bare clocks and register outputs check.
        self.assertEqual(self.cli(net, trace).stdout, trace)

    def test_stdin_and_inline_actions(self):
        net = INVERTER + "at 2 a 1\nexpect 3 a x\n"
        vectors = "time_ns,a,expect.a,expect.y\n0,0,0,1\n2,,1,0\n3,x,,x"
        for stream in ("net", "csv"):
            with self.subTest(stdin=stream):
                self.cli(net, vectors, command="check", stdin=stream)
                result = self.cli(net, vectors, stdin=stream)
                self.assertEqual(result.stdout, "time_ns,a,y\n0,0,1\n2,1,0\n3,x,x\n")
        self.cli(net, vectors, stdin="both", code=2)

    def test_latest_action_and_override(self):
        net = "input d 0\nclock c 3\nat 7 d 0\nprobe c d\n"
        vectors = "time_ns,d\n1,1\n"
        expected = "time_ns,c,d\n0,0,0\n1,0,1\n3,1,1\n6,0,1\n7,0,0\n"
        self.assertEqual(self.cli(net, vectors).stdout, expected)
        self.assertEqual(self.cli(net, vectors, "--until", "9").stdout, expected + "9,1,0\n")

    def test_mismatch_identifies_original_vector_row(self):
        vectors = "time_ns,a,y\n12,1,0\n7,x,1\n0,0,1\n"
        self.cli(INVERTER, vectors, command="check")
        result = self.cli(INVERTER, vectors, "--quiet", code=1)
        self.assertEqual(result.stdout, "")
        self.assertIn(self.csv.name, result.stderr)
        self.assertRegex(result.stderr, r"(?:line |row |:)3\b")

    def test_expectation_beyond_horizon(self):
        vectors = "time_ns,expect.a\n10,0\n"
        for command in ("check", "run"):
            self.cli(INVERTER + "until 9\n", vectors, command=command, code=2)
        self.cli(INVERTER, vectors, "--until", "9", code=2)

    def test_bad_rows_and_duplicate_actions(self):
        cases = [
            ("", "time,a\n0,1\n"),
            ("", "time_ns,absent\n0,1\n"),
            ("", "time_ns,drive.y\n0,1\n"),
            ("", "time_ns,a,y\n0,,\n"),
            ("", "time_ns,a,y\n0,1\n"),
            ("", "time_ns,a\n0,1,0\n"),
            ("", "time_ns,a\n-1,0\n"),
            ("", "time_ns,a\n0,2\n"),
            ("", "time_ns,a\n2,1\n1,0\n2,1\n"),
            ("", "time_ns,expect.y\n2,1\n2,0\n"),
            ("at 2 a 1\n", "time_ns,drive.a\n2,1\n"),
            ("expect 2 y 1\n", "time_ns,y\n2,1\n"),
        ]
        for inline, vectors in cases:
            for command in ("check", "run"):
                with self.subTest(inline=inline, vectors=vectors, command=command):
                    self.cli(INVERTER + inline, vectors, command=command, code=2)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/vectors.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
