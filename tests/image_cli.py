"""Memory images across CLI commands, instance names and error paths."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ROM = "input addr 00\nrom data addr fill 4 00000000\nprobe addr data\n"


class MemoryFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="edgeweave boot ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.image = self.root / "file = memory.hex"
        self.image.write_text("a5\n@3 ff\n")
        self.opt = ("--image", "data="+str(self.image))

    def call(self, *args, net=ROM, code=0):
        result = subprocess.run([EXE, *args], cwd=self.root, input=net,
                                capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, code, (args, result.stdout, result.stderr))
        if code == 2:
            self.assertTrue(result.stderr.strip())
        return result

    def test_defaults_and_flat_names(self):
        net = """module block a -> out
rom cell a fill 4 00000000
gate out BUF cell
end
module direct a -> r
rom r a fill 4 11111111
end
input addr 00
use one block addr -> l
use two block addr -> r
use three direct addr -> external
probe l r external
at 1 addr 10
"""
        report = self.call("run", "-", "--image", "one__cell="+str(self.image),
                           "--image", "external="+str(self.image), net=net)
        self.assertEqual(report.stdout.splitlines()[1:], ["0,10100101,00000000,10100101",
                                                          "1,00000000,00000000,11111111"])
        self.call("run", "-", "--image", "l="+str(self.image), net=net, code=2)
        self.assertIn("0,00,00000000", self.call("run", "-").stdout)

    def test_comparison_and_analysis_options(self):
        (self.root / "device.ew").write_text(ROM)
        flag = self.opt[1]
        args = ("equiv", "-", "device.ew", "--left-image", flag, "--ternary")
        self.call(*args, code=1)
        self.call(*args, "--right-image", flag)
        self.call(*args, *self.opt, code=2)
        for cmd in ("timing", "crossings"):
            self.call(cmd, "-", "--quiet", *self.opt)
            self.call(cmd, "-", "--quiet", "--image", "unknown="+str(self.image), code=2)

    def test_parallel_and_positional_suite(self):
        vectors = "time_ns,addr,data\n0,00,10100101\n3,11,11111111\n"
        (self.root / "first.csv").write_text(vectors)
        (self.root / "--image").write_text(vectors)
        result = self.call("suite", "-", "first.csv", *self.opt, "--jobs", "2", "--", "--image")
        self.assertEqual(result.stdout.count(",pass,"), 2)

    def test_separated_option_values_cannot_rebind_paths(self):
        victim = self.root / "untouched.csv"
        victim.write_text("previous report\n")
        for flag, other in (("--vcd", victim), ("--until", "57"), ("--max-slots", "10")):
            self.call("run", "-", flag, *self.opt, other, code=2)
        self.assertEqual(victim.read_text(), "previous report\n")
        self.call("truth", "-", "--inputs", *self.opt, "addr", code=2)
        self.call("timing", "-", "--budget", *self.opt, "2", code=2)
        self.call("run", "-", "--quiet", *self.opt, "--stats")

    def test_prevent_image_overwrite_and_partial_output(self):
        old = self.image.read_bytes()
        alias = self.root / "hardlink"
        os.link(self.image, alias)
        for target in (self.image, alias):
            report = self.call("run", "-", *self.opt, "--vcd", target, code=2)
            self.assertIn("aliases", report.stderr)
            self.assertEqual(report.stdout, "")
            self.assertEqual(target.read_bytes(), old)
        self.assertEqual(list(self.root.glob(".edgeweave-*")), [])

    def test_invalid_declarations_and_oversized_fill(self):
        for end in ("fill", "fill 2", "fill 4 11 00", "fill 0 1", "fill 3 1", "fill 4 0z",
                    "fill 65537 0", "fill 18446744073709551615 1", "fill 4 01 after"):
            self.call("check", "-", net="input a 00\nrom data a "+end+"\n", code=2)
        large = "input a " + "0"*16 + "\nrom y a fill 65536 " + "0"*4000 + "\n"
        self.assertIn("64 MiB", self.call("check", "-", net=large, code=2).stderr)

    def test_diagnostics_and_missing_images(self):
        for args in (("--image",), ("--image", "data="), ("--image", "data=-"), self.opt*2,
                     ("--image", "data=missing"), ("--image", "data=."),
                     ("--image", "addr="+str(self.image)), ("--image", "data[1]="+str(self.image))):
            self.call("check", "-", *args, code=2)
        for body in ("@", "@-1", "@1", "@2 @3 00", "@0x3 00", "a5 @0 88", "g0", "b:0000000X"):
            self.image.write_text("# bad\n"+body+"\n")
            report = self.call("check", "-", *self.opt, code=2)
            self.assertIn(str(self.image)+":2", report.stderr)
        self.image.write_text("# only\n")
        self.assertIn("empty", self.call("check", "-", *self.opt, code=2).stderr)

    def test_programmed_processor(self):
        cpu = ROOT / "examples/cpu.ew"
        inp = ROOT / "examples/skip.hex"
        vectors = ROOT / "examples/skip.csv"
        result = self.call("run", cpu, "--image", f"instruction={inp}", "--vectors", vectors)
        self.assertIn("57,1,111,11100000,00000101,11111111,1\n", result.stdout)
        self.assertIn("2,0,000,11100000,00000000,00000000,1\n",
                      self.call("run", cpu, "--until", "3").stdout)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
