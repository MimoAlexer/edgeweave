"""Run the shipped CPU and alternate ROMs against a bytecode interpreter."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


CPU = Path(__file__).resolve().parents[1] / "examples" / "sum_cpu.ew"
LDA, LDB, ADD, DEC, JNZ, ADDI, XORI, HALT = range(8)
HEADER = ["time_ns", "tick", "pc[2:0]", "instruction[7:0]", "a[7:0]", "b[7:0]", "halted"]


def op(code, operand=0):
    return (code << 5) | operand


def retire(word, pc, a, b):
    """Execute one instruction using integers, ignoring the gate implementation."""
    opcode, imm = divmod(word, 32)
    if opcode == HALT:
        return pc, a, b
    if opcode == JNZ and b:
        return imm % 8, a, b
    if opcode == LDA:
        a = imm
    elif opcode == LDB:
        b = imm
    elif opcode == ADD:
        a += b
    elif opcode == DEC:
        b -= 1
    elif opcode == ADDI:
        a += imm
    elif opcode == XORI:
        a ^= imm
    return (pc + 1) % 8, a % 256, b % 256


def control_bits(opcode):
    # Decode the ISA's operating mode and write enables independently of the ROM.
    mode = {ADD: 1, ADDI: 2, XORI: 3}.get(opcode, 0)
    flags = (opcode in (LDA, ADD, ADDI, XORI), opcode in (LDB, DEC),
             opcode == DEC, opcode == JNZ, opcode == HALT)
    return f"{mode:02b}" + "".join(str(int(flag)) for flag in flags)


def timeline(program, end, show_control):
    yield HEADER + (["control[6:0]"] if show_control else [])
    pc = a = b = 0
    history = []
    previous = None
    for t in range(end + 1):
        if t % 10 == 5:
            pc, a, b = retire(program[pc], pc, a, b)
        # Each ROM costs one ns. Address changes are at least 10 ns apart.
        history.append(program[pc])
        fetched = f"{history[t - 1]:08b}" if t >= 1 else "xxxxxxxx"
        decoded = control_bits(history[t - 2] >> 5) if t >= 2 else "xxxxxxx"
        state = [str((t // 5) % 2), f"{pc:03b}", fetched, f"{a:08b}", f"{b:08b}", decoded[-1]]
        if show_control:
            state.append(decoded)
        if state != previous:
            yield [str(t), *state]
            previous = state


def reprogram(program, end):
    """Swap only the instruction bytes in memory. Preserve the decoder and datapath."""
    lines = []
    for line in CPU.read_text(encoding="utf-8").splitlines():
        fields = line.partition("#")[0].split()
        if fields and fields[0] in {"expect", "always", "known", "respond", "until"}:
            continue  # These assertions and the stop time belong to the original program.
        if fields[:3] == ["rom", "instruction", "pc"]:
            fields[3:11] = [f"{word:08b}" for word in program]
            line = " ".join(fields)
        lines.append(line)
    return "\n".join([*lines, "probe control", f"until {end}", ""])


class SumCPU(unittest.TestCase):
    def verify(self, program, end, *, original=False):
        self.assertEqual(len(program), 8)
        net = None if original else reprogram(program, end)
        result = subprocess.run([EXE, "run", CPU if original else "-"], input=net, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
        expected = timeline(program, end, not original)
        for i, (got, want) in enumerate(itertools.zip_longest(rows, expected)):
            self.assertEqual(got, want, f"CSV row {i}, program {bytes(program).hex()}")
        return rows[1:]

    def test_shipped_program(self):
        program = [op(LDA), op(LDB, 6), op(ADD), op(DEC), op(JNZ, 2)] + [op(HALT)] * 3
        trace = self.verify(program, 215, original=True)
        additions = [(int(t), int(a, 2)) for t, _, _, instruction, a, _, _ in trace
                     if int(t) % 10 == 5 and int(instruction, 2) >> 5 == ADD]
        self.assertEqual(additions, [(25, 6), (55, 11), (85, 15), (115, 18), (145, 20), (175, 21)])
        self.assertEqual(next(row[0] for row in trace if row[6] == "1"), "197")

    def test_forward_branch_and_byte_wrap(self):
        # DEC on zero produces 255. Adding this to 30 wraps to 29. The
        # nonzero branch uses only the low three bits of 31 and skips LDA.
        program = [op(LDA, 30), op(DEC, 7), op(ADD, 31), op(ADDI, 31),
                   op(XORI, 21), op(JNZ, 31), op(LDA), op(HALT, 20)]
        trace = self.verify(program, 85)
        self.assertEqual(trace[-1][4:7], ["00101001", "11111111", "1"])

    def test_backward_loop_and_fallthrough(self):
        # Nine passes produce (31 + 9*31) mod 256, then XOR the low five bits.
        program = [op(LDA, 31), op(LDB, 9), op(ADDI, 31), op(DEC),
                   op(JNZ, 26), op(XORI, 31), op(ADD), op(HALT)]
        trace = self.verify(program, 335)
        self.assertEqual(trace[-1][4:7], ["00101001", "00000000", "1"])

    def test_repeated_words_self_jump_and_immediate_halt(self):
        # Repeated words change the PC without a spurious instruction event.
        self.verify([op(ADDI, 31)] * 8, 185)
        self.verify([op(LDB, 16), op(JNZ, 1)] + [op(HALT)] * 6, 95)
        self.verify([op(HALT)] + [op(ADDI, 1)] * 7, 35)

    def test_seeded_programs(self):
        rng = random.Random(4627)
        for _ in range(12):
            program = [rng.randrange(op(HALT)) for _ in range(8)]
            with self.subTest(rom=bytes(program).hex()):
                self.verify(program, 317)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/sum_cpu.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
