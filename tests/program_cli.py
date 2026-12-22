"""Assembler and byte-image diagnostics plus the programs in the guide."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class ProgramCLI(unittest.TestCase):
    def call(self, *args, data="", code=0):
        result = subprocess.run([EXE, *args], input=data, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, (args, data, result.stderr))
        if code == 2:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.strip())
            return result.stderr
        return result.stdout

    def test_labels_padding_and_number_bases(self):
        out = self.call("asm8", "-", data="""# first label
start:
   lOaD b,0X1F
   JNZ b, Next
   jnz b, start
Next:ADD a,B # inline label
.byte 09
""")
        self.assertEqual(out, "3F\n83\n80\n40\n09\nE0\nE0\nE0\n")
        self.assertIn("L0: LOAD B, 31", self.call("disasm8", "-", data=out))

    def test_exact_image_and_ignored_bits(self):
        data = "@4 9A FF 61 41 # noncanonical\n@0 00 21 b:01000000 87\n"
        out = self.call("disasm8", "-", data=data)
        self.assertIn("JNZ B, L7", out)
        self.assertIn(".byte 0x9A  # JNZ B, 2", out)
        self.assertEqual(self.call("asm8", "-", data=out), "00\n21\n40\n87\n9A\nFF\n61\n41\n")

    def test_program_errors(self):
        for text in ("", "# empty", "A:", "a: HALT\na: HALT", "123: HALT", "JNZ B, missing",
                     "Here: JNZ B, here", "LOAD A 1", "LOAD C, 1", "ADD B, 1", "XOR A, B",
                     "LOAD A, -1", "DEC A", "JNZ A, 3", "JNZ B, 8", "JNZ B, 0x",
                     "LOAD A, 32", "ADD A, 0xFFFFFFFFF", "XOR A, 1 2", ".byte 256",
                     ".byte -3", "HALT x", "JMP 2", "HALT\n"*9, "HALT\n"*8 + "too_late:"):
            with self.subTest(text=text):
                self.call("asm8", "-", data=text, code=2)
        message = self.call("asm8", "-", data="# lead\nLOAD A, 10\nJNZ B, bad", code=2)
        self.assertIn("line 3", message)
        self.assertIn("bad", message)

    def test_image_errors(self):
        for data in ("", "00 "*7, "00 "*9, "00 "*7+"0x", "00 "*7+"b:000000x0",
                     "00 @0 02", "@8 ff", "0x02 "*8, "03 04 @7 00"):
            with self.subTest(data=data):
                self.call("disasm8", "-", data=data, code=2)
        for command in ("asm8", "disasm8"):
            self.call(command, code=2)
            self.call(command, "-", "extra", code=2)
            self.call(command, EXAMPLES/"missing-program", code=2)

    def test_examples_and_gate_level_equivalence(self):
        with tempfile.TemporaryDirectory(prefix="edgeweave program ") as folder:
            path = Path(folder) / "program.hex"
            path.write_text(self.call("asm8", EXAMPLES/"sum.asm"))
            args = ("run", EXAMPLES/"cpu.ew", "--image", f"instruction={path}")
            self.assertEqual(self.call(*args), self.call("run", EXAMPLES/"sum_cpu.ew"))
            path.write_text(self.call("asm8", EXAMPLES/"skip.asm"))
            self.assertEqual(self.call("disasm8", path), self.call("disasm8", EXAMPLES/"skip.hex"))
            path.write_text(self.call("asm8", EXAMPLES/"triangle.asm"))
            out = self.call(*args, "--vectors", EXAMPLES/"triangle.csv", "--until", "745")
            self.assertIn("727,1,111,11100000,00000100,00000000,1\n", out)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
