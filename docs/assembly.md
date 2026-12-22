# Program the example CPU

The [two-register CPU](processor.md) is an eight-address example built
from gates, two ROMs and three registers. The native asm8 command turns
assembly into an [image](memory.md#load-a-memory-image) for the instruction
ROM. The simulator executes the netlist. You can edit the gates or the
decoder to explore a different processor.

## Assemble a loop

~~~sh
./edgeweave asm8 examples/triangle.asm > triangle.hex
./edgeweave disasm8 triangle.hex
./edgeweave run examples/cpu.ew --image instruction=triangle.hex --until 745 --vectors examples/triangle.csv --vcd triangle.vcd --quiet --stats
./edgeweave sample triangle.vcd --clock tick --signals pc,a,b,halted --from 685
~~~

[triangle.asm](../examples/triangle.asm) fits in exactly eight bytes.

~~~asm
      LOAD A, 0
      LOAD B, 23
loop: ADD A, B
      DEC B
      JNZ B, loop
      ADD A, 7
      XOR A, 31
      HALT
~~~

The loop adds 23 through 1. The sum of 276 wraps to 20 in the eight-bit
accumulator. Adding 7 gives 27, then XOR with 31 leaves 4. Fetch and
decode take 2 ns, so the halt appears at 727 ns, after the last XOR at
725 ns. These are the final samples at rising edges.

~~~csv
time_ns,pc[2:0],a[7:0],b[7:0],halted
685,011,00010100,00000001,0
695,100,00010100,00000000,0
705,101,00010100,00000000,0
715,110,00011011,00000000,0
725,111,00000100,00000000,0
735,111,00000100,00000000,1
745,111,00000100,00000000,1
~~~

Use [sum.asm](../examples/sum.asm) to reproduce the original sum of 21
and [skip.asm](../examples/skip.asm) for a forward branch and underflow.

## Source language

Write one instruction per line with an optional label. A hash starts a
comment. Mnemonics and registers are case-insensitive. Labels are
case-sensitive, begin with a letter or underscore, and contain ASCII
letters, digits and underscores. A label followed by a colon binds the
next instruction, on the same line or below. Branches can refer to
earlier or later labels. Separate two operands with a comma.

| Instruction | Meaning | Byte in hex |
| --- | --- | --- |
| LOAD A, n | A gets n | 00 through 1F |
| LOAD B, n | B gets n | 20 through 3F |
| ADD A, B | Add B into A | 40 |
| DEC B | Decrement B | 60 |
| JNZ B, target | Jump to target when B is nonzero | 80 through 87 |
| ADD A, n | Add n into A | A0 through BF |
| XOR A, n | XOR n into A | C0 through DF |
| HALT | Hold A, B and PC | E0 |
| .byte n | Insert one raw byte | 00 through FF |

Integers are unsigned decimal or hexadecimal with a 0x prefix. Immediate
operands are 0 through 31. A branch takes an absolute address 0 through 7
or a label. A raw byte is 0 through 255. Overflow is an error. Programs
require 1 through 8 instructions. The assembler fills unused slots with
HALT and writes eight lines of uppercase hex. It permits programs that
wrap the counter from address 7 to 0. Set --until for the desired run time.

## Preserve every byte

~~~sh
./edgeweave disasm8 examples/skip.hex | ./edgeweave asm8 -
~~~

Both commands accept a file path or a dash for standard input and write
to standard output. Invalid input returns 2 before producing output.
Disassembly requires all eight bytes, each fully known. Sparse seeks are
allowed if every address is populated. Canonical branches receive labels.
The decoder ignores certain operand bits. When those bits are nonzero,
disassembly emits .byte with the decoded instruction in a comment. For
example, 9A behaves like a jump to 2 but reassembles to 9A. All 256
possible byte values survive a round trip.
