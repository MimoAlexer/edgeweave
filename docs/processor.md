# A two-register processor

[sum_cpu.ew](../examples/sum_cpu.ew) is an ordinary netlist. The program
counter, instruction fetch, decoder, branch decision and register writes
are all built from clocked storage and gates. The simulator has no built-in
instruction interpreter.

~~~sh
./edgeweave check examples/sum_cpu.ew
./edgeweave run examples/sum_cpu.ew --vcd sum_cpu.vcd --stats
./edgeweave timing examples/sum_cpu.ew --captures --budget 2 --top 3
~~~

## Instruction format

The three-bit program counter selects one of eight bytes. Bits 7 through
5 select an operation. Bits 4 through 0 hold a zero-extended immediate.
A and B are eight-bit unsigned registers. Arithmetic wraps modulo 256.

| Opcode | Operation | Effect on a rising clock edge |
| --- | --- | --- |
| 000 | LOAD A | Replace A with the immediate |
| 001 | LOAD B | Replace B with the immediate |
| 010 | ADD B | Add B to A |
| 011 | DEC B | Subtract one from B |
| 100 | JNZ | If B is nonzero, jump to the address in bits 2 through 0 |
| 101 | ADD immediate | Add the immediate to A |
| 110 | XOR immediate | XOR the immediate into A |
| 111 | HALT | Hold the program counter and both registers |

Except for a taken branch or HALT, the program counter advances by one,
wrapping from 7 to 0. A HALT instruction leaves the clock running so later
samples can check that the machine remains stopped.

## The summation loop

The program loads A with zero and B with six. Instruction 2 adds B to A,
instruction 3 decrements B and instruction 4 jumps back to 2 while B is
nonzero. The last branch falls through to HALT at address 5.

| Time in ns | A after ADD | B at ADD |
| ---: | ---: | ---: |
| 25 | 6 | 6 |
| 55 | 11 | 5 |
| 85 | 15 | 4 |
| 115 | 18 | 3 |
| 145 | 20 | 2 |
| 175 | 21 | 1 |

The program counter reaches 5 at 195 ns. Fetch takes 1 ns, then decoding
takes another 1 ns. The halted probe rises at 197 ns. A is 00010101
and B is zero. The example checks that the machine holds these results
after more clock edges. The structural timing report shows the same
2 ns path through both ROMs.

## Inspect the final loop

After generating sum_cpu.vcd above, [sample the trace](sampling.md)
around each rising edge.

~~~sh
./edgeweave sample sum_cpu.vcd --clock tick --signals pc,instruction,a,b --from 175 --before
./edgeweave sample sum_cpu.vcd --clock tick --signals pc,instruction,a,b --from 175
~~~

At 175 ns the pre-edge sample shows PC 2, A 20 and B 1. The settled
sample shows PC 3, A 21 and B 1. The old ADD instruction is still on
the bus because instruction fetch has a 1 ns delay.

## Write assembly

[sum.asm](../examples/sum.asm) expresses this loop with instruction names
and a backward branch label. The [assembly guide](assembly.md) shows how
to translate it and run it on the same datapath.

## Reprogram without editing the circuit

The [programmable CPU](../examples/cpu.ew) uses the same datapath and
decoder. Its instruction memory initially contains eight HALTs. Supply
a [memory image](memory.md#load-a-memory-image) and put program-specific
checks in a separate [vector file](../examples/skip.csv).

~~~sh
./edgeweave run examples/cpu.ew --image instruction=examples/skip.hex --vectors examples/skip.csv --vcd skip.vcd --quiet --stats
./edgeweave sample skip.vcd --clock tick --signals pc,a,b,halted --until 65
~~~

[skip.hex](../examples/skip.hex) loads A with 7 and B with 0. At 25 ns,
decrementing B wraps to 255. At 35 ns, adding 255 to A wraps to 6.
The branch at 45 ns jumps to address 6, skipping a load of 31. The XOR
at 55 ns leaves 5 in A. At 57 ns the decoder asserts halted at address 7.
The final check confirms the same register values at 215 ns.

## Change the inline program

In a copy of the example, replace the instruction ROM with this line.

~~~text
rom instruction pc 00000011 10100100 11000010 11100000 11100000 11100000 11100000 11100000 after 1
~~~

Keep the declarations through the probe statement. Replace the checks
and end time below it with the following.

~~~text
expect 5 a 00000011
expect 15 a 00000111
expect 25 a 00000101
always 27 45 halted 1
always 27 45 a 00000101
until 45
~~~

This program loads 3, adds 4 and XORs the result with 2. It stops at
address 3 with 5 in A. For a longer experiment, change the first two
instructions of the summation program and adjust its checks and horizon.
