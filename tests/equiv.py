"""Black-box exhaustive comparison with independent integer and ternary oracles."""

import csv
import io
import itertools
import operator
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest


def assignments(columns, ternary):
    """Treat each input column as a word, then take their Cartesian product."""
    alphabet = "01x" if ternary else "01"
    words = []
    for name in columns:
        bounds = re.search(r"\[(\d+):(\d+)\]$", name)
        width = int(bounds[1]) - int(bounds[2]) + 1 if bounds else 1
        words.append(["".join(bits) for bits in itertools.product(alphabet, repeat=width)])
    return itertools.product(*words)


OPS = {"ADD": operator.add, "SUB": operator.sub, "OR": operator.or_,
       "AND": operator.and_, "XOR": operator.xor}


def pipeline(seed, width, reverse):
    """Build a word datapath and its unsigned modular integer model together."""
    rng = random.Random(seed)
    mask = (1 << width) - 1
    ops = [(rng.choice(list(OPS)), rng.choice(("a", "b"))) for _ in range(5)]
    inputs = ["input sel 0", f"input a {'0' * width}", f"input b {'1' * width}"]
    lines = inputs[::-1] if reverse else inputs
    prev = "a"
    for i, (op, arg) in enumerate(ops):
        lines.append(f"gate stage{i} {op} {prev} {arg}")
        prev = f"stage{i}"
    # All cases with sel=0 agree. For 3-bit a and b the first possible
    # mismatch is case 64. flag can also differ in that same assignment.
    lines += [f"gate y MUX sel a {prev}", "gate flag EQ y b",
              "probe flag y" if reverse else "probe y flag"]

    def evaluate(sel, a, b):
        values = {"a": int(a, 2), "b": int(b, 2)}
        y = values["a"]
        if sel == "1":
            for op, arg in ops:
                y = OPS[op](y, values[arg]) & mask
        return [f"{y:0{width}b}", str(int(y == values["b"]))]

    return "\n".join(lines) + "\n", evaluate


class Equivalence(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="edgeweave equivalence ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def invoke(self, left, right, *options):
        paths = [self.root / "left design.ew", self.root / "right design.ew"]
        for path, design in zip(paths, (left, right)):
            path.write_text(design, encoding="ascii")
        return subprocess.run([EXE, "equiv", *paths, *options], cwd=self.root,
                              capture_output=True, text=True, timeout=15)

    def verify(self, left, right, inputs, outputs, evaluate, *options,
               ternary=False, limit=None, quiet=False):
        header = ["case", *("drive." + name for name in inputs)]
        for name in outputs:
            header.extend(["left." + name, "right." + name])
        differences = []
        for index, drive in enumerate(assignments(inputs, ternary)):
            a, b = evaluate(*drive)
            self.assertEqual((len(a), len(b)), (len(outputs), len(outputs)))
            if a != b:
                pairs = list(itertools.chain.from_iterable(zip(a, b)))
                differences.append([str(index), *drive, *pairs])
        cases = index + 1
        args = [*options, "--stats"]
        if ternary:
            args.append("--ternary")
        if limit is not None:
            args.extend(["--limit", str(limit)])
        if quiet:
            args.append("--quiet")
        result = self.invoke(left, right, *args)
        self.assertEqual(result.returncode, int(bool(differences)),
                         f"{args!r}\n{result.stderr}\n{left}\n{right}")
        shown = [] if quiet else differences[:10 if limit is None else limit]
        if quiet:
            self.assertEqual(result.stdout, "")
        else:
            rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
            self.assertEqual(rows, [header, *shown])
        for key, count in (("cases", cases), ("differing_cases", len(differences)),
                           ("reported", len(shown))):
            self.assertRegex(result.stderr, rf"\b{key}={count}\b")

    def test_reordered_inputs_and_probes(self):
        left = """input s 0
input b[2:0] 000
gate flip NOT b
gate y MUX s b flip
gate x XOR b[2] b[0]
probe s x b y
at 0 b 111
expect 0 y 000
"""
        right = """input b 111
input s 1
gate x XOR b[0] b[2]
gate y MUX s b neg
gate neg NOT b
probe y b x
"""

        def model(s, b):
            parity = str(int(b[0] != b[2]))
            neg = b.translate(str.maketrans("01", "10"))
            return [parity, b if s == "0" else neg], [parity, neg if s == "0" else b]

        inputs, outputs = ["s", "b[2:0]"], ["x", "y[2:0]"]
        self.verify(left, right, inputs, outputs, lambda *d: (model(*d)[0],) * 2)
        swapped = right.replace("MUX s b neg", "MUX s neg b")
        self.verify(left, swapped, inputs, outputs, model)
        self.verify(left, swapped, inputs, outputs, model, limit=0)
        self.verify(left, swapped, inputs, outputs, model, quiet=True)

    def test_exact_binary_batches(self):
        # A single mismatch on lane 63 of the last complete batch.
        for width in (6, 7):
            with self.subTest(width=width):
                ones = "1" * width
                pins = f"input word {'0' * width}\ninput mask {ones}\ninput zero 0\nprobe y\n"
                left = pins + "gate y EQ word mask\n"
                right = pins + "gate y BUF zero\n"
                self.verify(left, right, [f"word[{width - 1}:0]"], ["y"],
                            lambda word: ([str(int(word == ones))], ["0"]),
                            "--inputs", "word", "--max-cases", str(1 << width), limit=1)

    def test_ternary_only_across_batch_boundary(self):
        # A MUX with identical arms preserves d. A sum of products loses
        # the known 1 when s=x, precisely at assignments 63 through 71.
        pins = "input s 0\ninput d 0\ninput pad 00\nprobe y\n"
        left = pins + "gate y MUX s d d\n"
        right = pins + "gate n NOT s\ngate lo AND n d\ngate hi AND s d\ngate y OR lo hi\n"

        def model(s, d, pad):
            return [d], ["x" if (s, d) == ("x", "1") else d]

        inputs = ["s", "d", "pad[1:0]"]
        self.verify(left, right, inputs, ["y"], model)
        self.verify(left, right, inputs, ["y"], model, ternary=True)
        self.verify(left, right, inputs, ["y"], model, ternary=True, limit=2)

    def test_last_ternary_case(self):
        # Each known lane makes y=1. Only case 80, the all-x word, differs.
        pins = "input w 0000\ninput one 1\nprobe y\n"
        left = pins + """gate n NOT w
gate both OR w n
gate hi OR both[3] both[2]
gate lo OR both[1] both[0]
gate y OR hi lo
"""
        right = pins + "gate y BUF one\n"
        self.verify(left, right, ["w[3:0]"], ["y"],
                    lambda w: (["x" if w == "xxxx" else "1"], ["1"]),
                    "--inputs", "w", "--max-cases", "81", ternary=True)
        self.invalid(left, right, "--inputs", "w", "--ternary", "--max-cases", "80")

    def test_explicit_slices_hold_unselected_bits(self):
        # Different private pins and probes are irrelevant. The undriven
        # outer bits retain each side's initial levels, despite inline drives.
        left = """input s 0
input w 1001
input spare 0
gate inv NOT w
gate y MUX s w inv
gate hidden BUF spare
probe hidden
at 0 w 0000
"""
        right = left.replace("1001", "0000").replace("spare", "extra").replace("hidden", "side")

        def model(middle, s):
            def outputs(bits):
                if s == "1":
                    bits = bits.translate(str.maketrans("01", "10"))
                return [bits[:2], bits[-1]]
            return outputs("1" + middle + "1"), outputs("0" + middle + "0")

        self.verify(left, right, ["w[2:1]", "s"], ["y[3:2]", "y[0]"], model,
                    "--inputs", "w[2:1],s", "--signals", "y[3:2],y[0]")

    def test_rom_permutation(self):
        pins = "input addr 00\nprobe y\n"
        left = pins + "rom y addr 00 10 01 11\n"
        right = pins + "gate y CAT addr[0] addr[1]\n"
        self.verify(left, right, ["addr[1:0]"], ["y[1:0]"],
                    lambda address: ([address[::-1]], [address[::-1]]), ternary=True)

    def test_random_integer_datapaths(self):
        for seed in range(12):
            width = 2 + seed % 3
            with self.subTest(seed=seed, width=width):
                left, first = pipeline(seed, width, False)
                right, second = pipeline(seed if seed % 5 == 0 else seed + 100, width, True)
                suffix = f"[{width - 1}:0]"
                self.verify(left, right, ["sel", "a" + suffix, "b" + suffix],
                            ["y" + suffix, "flag"], lambda *d: (first(*d), second(*d)), limit=512)

    def invalid(self, left, right, *options):
        result = self.invoke(left, right, *options)
        self.assertEqual(result.returncode, 2, f"{options!r}\n{left}\n{right}\n{result.stderr}")
        self.assertTrue(result.stderr.strip())

    def test_invalid_domains_and_options(self):
        base = "input a 0\ninput b 0\ngate y XOR a b\nprobe y\n"
        for options in [("--inputs", "y"), ("--inputs", "missing"), ("--signals", "z"),
                        ("--inputs", "a,a"), ("--signals", "y,y"), ("--limit", "-1"),
                        ("--max-cases", "3"), ("--unknown",), ("--signals",)]:
            with self.subTest(options=options):
                self.invalid(base, base, *options)
        self.invalid(base, base + "input extra 0\n")
        self.invalid(base, base.replace("y", "z"))
        self.invalid(base, base.replace("input a 0", "input a 00").replace("input b 0", "input b 00"))
        for design in [base.replace("XOR a b", "XOR a b after 1"),
                       "input d 0\ninput c 0\ndff y d c init 0\nprobe y\n",
                       "clock c 4\ngate y NOT c\nprobe y\nuntil 8\n"]:
            with self.subTest(design=design):
                self.invalid(design, design)
        huge = "input huge " + "0" * 65 + "\ngate y BUF huge\nprobe y\n"
        self.invalid(huge, huge, "--max-cases", "1000")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/equiv.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
