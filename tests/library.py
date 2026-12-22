"""Exercise module libraries across netlist commands and isolated equiv sides."""

import csv
import io
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PRIMITIVES = """# Two independent definitions in one file.
module decode addr -> out
rom table addr fill 4 000
gate out BUF table
end

module flip p -> y
gate y NOT p
end
"""
MIDDLE = """module middle word -> result
use leaf decode word[2:1] -> code
use complement flip code -> result
end
"""
OUTER = """module pair octet -> combined
use hi middle octet[7:4] -> upper
use lo middle octet[3:0] -> lower
gate combined CAT upper lower
end
"""
TOP = """input raw 00000000
use device pair raw -> joined
probe joined
"""
HIGH = ("000", "100", "111", "011")
LOW = ("110", "010", "001", "101")

STAGE = """module stage d clk -> q
dff q d clk init 0
end
"""
PIPE = """module pipe d clk -> y
use first stage d clk -> hidden
use second stage hidden clk -> y
end
"""
CLOCKED = """clock tick 3
input a 0
use shift pipe a tick -> out
probe out
until 21
"""

COMMON = """module fold a b -> z
gate z XOR a b
end
"""
LEFT = """module operation a b -> y
use normal fold a b -> y
end
"""
RIGHT = """module operation a b -> y
use reversed fold b a -> y
end
"""
FAULT = """module operation a b -> y
use reversed fold b a -> partial
gate both AND a b
gate y OR partial both
end
"""


def lookup(bits, words):
    matches = [word for i, word in enumerate(words)
               if all(a in (b, "x") for a, b in zip(bits, f"{i:02b}"))]
    return "".join("x" if len(set(column)) > 1 else str(1 - int(column[0]))
                   for column in zip(*matches))


def library_flags(paths):
    return [item for path in paths for item in ("--library", path)]


class Libraries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edgeweave library tests ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, body):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body, encoding="ascii")
        return path

    def invoke(self, *args, code=0):
        result = subprocess.run([EXE, *args], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, f"{args}\n{result.stderr}")
        return result.stdout

    def compare(self, command, top, inline, libraries, *opts):
        expected = self.invoke(command, inline, *opts)
        actual = self.invoke(command, top, *opts, *library_flags(libraries))
        if command == "cone":
            def structure(text):
                obj = json.loads(text)
                return (sorted((n["name"], n["kind"], n["depth"]) for n in obj["nodes"]),
                        sorted((e["from"], e["to"], e["pin"]) for e in obj["edges"]))
            self.assertEqual(structure(actual), structure(expected))
        else:
            self.assertEqual(actual, expected)
        return actual

    def test_nested_slices_images_and_library_orders(self):
        libs = [self.write("cells/leaf gates.ew", PRIMITIVES.rstrip()),
                self.write("pairs/middle level.ew", MIDDLE),
                self.write("pairs/top pair.ew", OUTER)]
        top = self.write("main design.ew", TOP)
        inline = self.write("flat source.ew", PRIMITIVES + MIDDLE + OUTER + TOP)
        images = []
        for name, words in (("hi", HIGH), ("lo", LOW)):
            path = self.write(f"images/data {name}.hex", "\n".join(format(int(w, 2), "X") for w in words))
            images += ["--image", f"device__{name}__leaf__table={path}"]
        expected = [["time_ns", "drive.raw[6:5]", "drive.raw[2:1]", "expect.joined[5:0]"]]
        for bits in itertools.product("01x", repeat=4):
            hi, lo = "".join(bits[:2]), "".join(bits[2:])
            expected.append([str(len(expected) - 1), hi, lo, lookup(hi, HIGH) + lookup(lo, LOW)])
        opts = ["--inputs", "raw[6:5],raw[2:1]", "--ternary", *images]
        for order in itertools.permutations(libs):
            with self.subTest(libraries=[p.name for p in order]):
                actual = self.compare("truth", top, inline, order, *opts)
                self.assertEqual(list(csv.reader(io.StringIO(actual))), expected)
        vectors = self.write("sample inputs.csv", actual)
        self.compare("check", top, inline, libs, "--vectors", vectors, *images)
        self.compare("run", top, inline, libs[::-1], "--vectors", vectors, *images,
                     "--signals", "device__hi__code,device__lo__code,joined")
        self.compare("suite", top, inline, libs, vectors, vectors, "--jobs", "2", *images)
        self.compare("sweep", top, inline, libs, "--delay", "device__hi__code=0:2",
                     "--until", "8", *images)
        self.compare("xprop", top, inline, libs, "--inputs", "raw[6:5],raw[2:1]", *images)
        self.compare("timing", top, inline, libs, "--edges", "--delay", "device__hi__code=4")
        self.compare("cone", top, inline, libs, "--signals", "joined[4]", "--format", "json")

    def test_sequential_hierarchy(self):
        libs = [self.write("pipeline.ew", PIPE), self.write("one bit.ew", STAGE)]
        top = self.write("sequential top.ew", CLOCKED)
        inline = self.write("complete.ew", STAGE + PIPE + CLOCKED)
        vec = self.write("serial sequence.csv", "time_ns,a,out\n3,1,0\n9,0,1\n15,1,0\n21,,1\n")
        self.compare("run", top, inline, libs, "--vectors", vec)
        self.compare("capture", top, inline, libs, "--register", "out", "--vectors", vec,
                     "--signals", "a,shift__hidden,out")
        self.compare("margins", top, inline, libs, "--signals", "shift__hidden,out", "--vectors", vec)
        witness = self.compare("reach", top, inline, libs, "--target", "out=1")
        self.assertEqual(witness.splitlines()[-1], "9,0,1")
        other = "clock slow 5\ndff watch out slow init 0\n"
        top = self.write("dual clock.ew", CLOCKED + other)
        inline = self.write("dual clock inline.ew", PIPE + STAGE + CLOCKED + other)
        crossing = self.compare("crossings", top, inline, libs, "--signals", "watch")
        self.assertIn("out -> watch.D", crossing)

    def test_equivalence_side_specific_namespaces(self):
        shared = self.write("common cells.ew", COMMON)
        left = self.write("left side/operation.ew", LEFT)
        for clocked, fault in itertools.product((False, True), repeat=2):
            with self.subTest(clocked=clocked, fault=fault):
                right_source = FAULT if fault else RIGHT
                right = self.write("right side/operation.ew", right_source)
                body = "input a 0\ninput b 0\nuse core operation a b -> raw\n"
                body += ("clock tick 3\ndff result raw tick init 0\n" if clocked
                         else "gate result BUF raw\n")
                body += "probe result\n"
                a = self.write("left side/design.ew", body)
                b = self.write("right side/design.ew", body)
                ref_a = self.write("inline left.ew", COMMON + LEFT + body)
                ref_b = self.write("inline right.ew", COMMON + right_source + body)
                opts = ["--signals", "result", "--ternary"]
                if clocked:
                    opts += ["--clocked"]
                if fault:
                    opts += ["--replay"]
                expected = self.invoke("equiv", ref_a, ref_b, *opts, code=int(fault))
                actual = self.invoke("equiv", a, b, "--right-library", right, "--library", shared,
                                     "--left-library", left, *opts, code=int(fault))
                self.assertEqual(actual, expected)
                # A library scoped to one side must leave a self-contained peer untouched.
                one_side = self.invoke("equiv", a, ref_b, "--left-library", left,
                                       "--left-library", shared, *opts, code=int(fault))
                self.assertEqual(one_side, expected)
                other_side = self.invoke("equiv", ref_a, b, "--right-library", shared,
                                         "--right-library", right, *opts, code=int(fault))
                self.assertEqual(other_side, expected)
                if fault:
                    replay = self.write("counter example.csv", actual)
                    self.invoke("run", a, "--library", shared, "--library", left, "--vectors", replay)
                    self.invoke("run", b, "--library", right, "--library", shared,
                                "--vectors", replay, code=1)



if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/library.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
