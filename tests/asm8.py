"""Exhaustive byte round trips and independent CPU execution checks."""

import csv
import io
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest


def cpu_path(executable):
    # The source test lives in tests/ after installation. The binary may be
    # at the project root or under a separate build/sanitized/ directory.
    roots = [Path(__file__).resolve().parents[1], *executable.parents[:3]]
    for root in roots:
        path = root / "examples" / "cpu.ew"
        if path.is_file():
            return path
    raise FileNotFoundError("examples/cpu.ew not found near test or executable")


def unused_set(byte):
    opcode = byte >> 5
    mask = {2: 31, 3: 31, 4: 24, 7: 31}.get(opcode, 0)
    return bool(byte & mask)


def source(program):
    """Encode operands and symbolic targets without using the disassembler."""
    lines = ["# Generated instruction stream", ""]
    for pc, byte in enumerate(program):
        op, immediate = divmod(byte, 32)
        n = str(immediate) if pc % 2 == 0 else f"0x{immediate:02X}"
        mnemonic = [f"LOAD A, {n}", f"LOAD B, {n}", "ADD A, B", "DEC B",
                    f"JNZ B, pos_{byte & 7}", f"ADD A, {n}", f"XOR A, {n}", "HALT"][op]
        if unused_set(byte):
            mnemonic = f".byte {byte}" if pc % 2 else f".byte 0x{byte:02X}"
        lines.append(f"pos_{pc}:  {mnemonic}    # address {pc}")
    return "\n".join(lines) + "\n"


def programs():
    # Underflow followed by addition, a counted loop, sequential wrap at 7,
    # and a zero branch followed by a taken forward branch.
    yield [0x07, 0x20, 0x60, 0x40, 0x86, 0x1F, 0xC3, 0xE0]
    yield [0x00, 0x26, 0x40, 0x60, 0x82, 0xE0]
    yield [0x1F, 0xA1, 0xDF, 0x3E, 0x40, 0xBF, 0x40, 0x60]
    yield [0x20, 0x85, 0x21, 0x85, 0x1F, 0xAD]
    rng = random.Random(8129)
    for _ in range(24):
        size = rng.randint(3, 8)
        words = [rng.randrange(32), 32 + rng.randrange(6)]
        for _ in range(2, size):
            op = rng.choice([0, 1, 2, 2, 3, 3, 4, 4, 5, 6, 7])
            operand = 0
            if op in (0, 1, 5, 6):
                operand = rng.randrange(32)
            elif op == 4:
                operand = rng.randrange(size)
            words.append(32 * op + operand)
        yield words


def reference(program):
    """Execute one instruction per tick, recording the post-edge registers."""
    memory = program + [0xE0] * (8 - len(program))
    pc = a = b = 0
    rows = [["time_ns", "pc[2:0]", "a[7:0]", "b[7:0]"]]
    for t in range(5, 196, 10):
        op, immediate = divmod(memory[pc], 32)
        following = (pc + 1) % 8
        if op == 0:
            a = immediate
        elif op == 1:
            b = immediate
        elif op == 2:
            a = (a + b) % 256
        elif op == 3:
            b = (b - 1) % 256
        elif op == 4:
            if b:
                following = immediate % 8
        elif op == 5:
            a = (a + immediate) % 256
        elif op == 6:
            a ^= immediate
        else:
            following = pc
        pc = following
        rows.append([str(t), f"{pc:03b}", f"{a:08b}", f"{b:08b}"])
    return rows


class Assembly(unittest.TestCase):
    def cli(self, *args, text=""):
        result = subprocess.run([EXE, *args], input=text, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, f"{args!r}\n{result.stderr}\n{text[:400]}")
        return result.stdout

    def assemble(self, text, expected):
        image = self.cli("asm8", "-", text=text)
        self.assertEqual(image.splitlines(), [f"{b:02X}" for b in expected] + ["E0"] * (8 - len(expected)))
        return image

    def test_every_byte_round_trips(self):
        for start in range(0, 256, 8):
            with self.subTest(first=start):
                words = list(range(start, start + 8))
                image = "".join(f"{w:02X}\n" for w in words)
                decoded = self.cli("disasm8", "-", text=image)
                instructions = []
                for line in decoded.splitlines():
                    statement = line.partition("#")[0].strip()
                    statement = re.sub(r"^[A-Za-z_]\w*:\s*", "", statement)
                    if statement:
                        instructions.append(statement)
                self.assertEqual(len(instructions), 8, decoded)
                for word, text in zip(words, instructions):
                    if unused_set(word):
                        self.assertRegex(text, rf"^\.byte\s+0x{word:02X}$")
                    else:
                        self.assertFalse(text.lower().startswith(".byte"), text)
                self.assemble(decoded, words)
                self.assemble(source(words), words)

    def test_assembled_image_on_processor(self):
        cpu = cpu_path(EXE)
        with tempfile.TemporaryDirectory(prefix="edgeweave asm8 ") as temp:
            path = Path(temp) / "program image.hex"
            for i, words in enumerate(programs()):
                with self.subTest(program=i, words=words):
                    image = self.assemble(source(words), words)
                    path.write_text(image, encoding="ascii")
                    trace = self.cli("run", cpu, "--image", f"instruction={path}", "--until", "195")
                    samples = self.cli("sample", "-", "--clock", "tick", "--signals", "pc,a,b", text=trace)
                    actual = list(csv.reader(io.StringIO(samples), strict=True))
                    self.assertEqual(actual, reference(words))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/asm8.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
