"""Negative parser tests and deep graph validation through the public CLI."""

from pathlib import Path
import subprocess
import sys
import unittest


BAD = [
    ("# only comments", "empty netlist"),
    ("wire a 0", "unknown statement"),
    ("input", "incomplete"),
    ("input ? 0", "invalid signal"),
    ("input 1clk 0", "invalid signal"),
    ("input a.b 0", "invalid signal"),
    ("input time_ns 0", "reserved"),
    ("input a 0 extra", "expected input"),
    ("input a Z", "expected 0"),
    ("input a 0\ninput a 1", "multiple drivers"),
    ("clock c 0", "positive"),
    ("clock c -1", "decimal"),
    ("clock c 2 3", "expected clock"),
    ("clock c 18446744073709551616", "decimal"),
    ("input a 1\ngate a NOT a", "multiple drivers"),
    ("gate p NOP a", "unknown gate"),
    ("gate p NOT missing", "unknown signal"),
    ("gate p NOT a b", "operand"),
    ("gate p XOR a", "operand"),
    ("gate p MUX a b", "operand"),
    ("gate p BUF a sleep 3", "malformed"),
    ("gate p BUF a after -1", "decimal"),
    ("gate p BUF a after 20ns", "decimal"),
    ("gate p NOT p", "cycle: p -> p"),
    ("gate p NOT q after 1\ngate q BUF p", "cycle"),
    ("dff q a c", "expected dff"),
    ("dff q a c init 2", "expected 0"),
    ("dff q a c init 1 after 5.5", "decimal"),
    ("input a 1\ndff q a c init 0", "unknown signal"),
    ("input a 1\ngate b NOT a\ndff q a b init 0", "must be an input or clock"),
    ("input a 1\ndff q a q init 0", "must be an input or clock"),
    ("input a 1\nat 5 a", "expected at"),
    ("input a 1\nat 1 b 1", "unknown signal"),
    ("clock c 1\nat 2 c 1", "only inputs"),
    ("input a 1\ngate y NOT a\nat 0 y 0", "only inputs"),
    ("input a 1\nat 1 a 0\nat 2 a 1\nat 1 a 0", "duplicate drive"),
    ("input a 1\nat +1 a 1", "decimal"),
    ("input a 1\nexpect 0 a 0\nexpect 0 a x", "duplicate expect"),
    ("input a 1\nexpect 5 a 1\nuntil 4", "beyond"),
    ("input a 1\nprobe", "at least one"),
    ("input a 1\nprobe a\nprobe a", "duplicate probe"),
    ("input a 1\nprobe z", "unknown signal"),
    ("input a 1\nuntil 0\nuntil 4", "single until"),
    ("input a 1\nuntil 18446744073709551616", "decimal"),
    ("input a 1\nuntil 2x", "decimal"),
]


class Validation(unittest.TestCase):
    def invoke(self, text, command="check", *options):
        return subprocess.run([EXE, command, "-", *options], input=text, capture_output=True,
                              text=True, timeout=10)

    def test_invalid_circuits(self):
        for text, expected in BAD:
            for command in ["check", "run"]:
                with self.subTest(design=text, command=command):
                    result = self.invoke(text, command)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(expected, result.stderr)
                    self.assertEqual(result.stdout, "")
                    if "empty" not in expected:
                        self.assertRegex(result.stderr, r"line [0-9]+:")

    def test_witness_excludes_blocked_descendants(self):
        result = self.invoke("""gate blocked NOT a
gate a NOT b
gate b NOT c
gate c NOT a
""")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("blocked", result.stderr)
        self.assertIn("a -> c -> b -> a", result.stderr)

    def test_deep_reversed_graph(self):
        # A recursive DFS or recursive evaluator risks overflowing the stack.
        depth = 30_000
        lines = [f"gate n{i} NOT n{i-1}" for i in range(depth, 0, -1)]
        good = "\n".join([*lines, "input n0 1", "at 10 n0 0", f"probe n{depth}"])
        result = self.invoke(good, "run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"time_ns,n{depth}\n0,1\n10,0\n")
        bad = "\n".join([*lines, "gate n0 NOT n1"])
        result = self.invoke(bad)
        self.assertEqual(result.returncode, 2)
        self.assertIn("cycle", result.stderr)
        self.assertLess(len(result.stderr), 100)

    def test_forward_refs_crlf_and_unsorted_drives(self):
        text = "# heading\r\nprobe y A\r\nat 9 A 1\r\ngate y NOT A# comment\r\nat 0 A 0\r\ninput A 1"
        result = self.invoke(text, "run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "time_ns,y,A\n0,1,0\n9,0,1\n")

    def test_duplicate_or_malformed_flags(self):
        for args in [("--quiet", "--quiet"), ("--until", "0", "--until", "0"),
                     ("--max-slots", "0"), ("--max-slots", "abc"), ("--vcd", "--stats")]:
            with self.subTest(args=args):
                self.assertEqual(self.invoke("input a 0", "run", *args).returncode, 2)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    print(f"validating {len(BAD)} malformed circuits via both check and run")
    unittest.main()
