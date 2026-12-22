# Bits, buses and arithmetic

An input or register gets its width from the initial value. Keep leading
zeros. An explicit declaration such as q[3:0] also checks the intended width.
Gate outputs infer their width from operands unless an explicit range is
supplied. A bare name refers to the entire signal. CAT can infer the output
width from both inputs or a missing input width from the other input and
the output. Give an explicit range to a feedback signal if the widths
are otherwise ambiguous. Unconstrained equal-width groups default to one bit.

~~~text
clock tick 5
input step[3:0] 0011
dff q[3:0] next tick init 0000
gate next ADD q step
gate swapped CAT q[1:0] q[3:2]
at 15 step[1:0] 01
probe tick step q swapped
expect 5 q 0011
expect 15 q 0100
expect 15 swapped 0001
until 20
~~~

At 5 ns, q becomes 3. The partial drive at 15 ns sets step to 1 before
the edge is sampled, so q becomes 4. Swapping its two-bit halves gives 1.

## Naming and widths

- Bit zero is the rightmost bit. q[3:1] takes bits 3, 2 and 1 in that order.
  Selectors must be within the declared width and descend from high to low.
  Use q[0] for a single bit. Scalar names need no suffix.
- Declare a bus with [N:0] for N at least one, or omit the range and supply
  the complete initial value. Signal names are unique across widths.
- at and expect accept whole words or selections. Each value must have the
  correct number of digits. There is no implicit extension or truncation.
  Use 00x1 to put an unknown on bit 1 alone.
- A drive, expectation or probe may cover a given bit once per time or probe
  set. Disjoint selections can share a timestamp. An input may be driven
  and checked at the same time.
- A DFF's data and initial value have equal width. Its clock is a single
  input bit or periodic clock. Every lane samples on that edge. All bits
  share the register's clock-to-Q delay.
- Scalar BUF, NOT, AND, OR, NAND, NOR, XOR and XNOR apply independently to
  equally wide operands. MUX has a scalar selector and equally wide data
  arms. An unknown selector preserves each bit on which the arms agree.

## Word operations

| Gate | Meaning |
| --- | --- |
| ADD a b | Add equal-width words modulo 2 to the power of their width |
| SUB a b | Subtract b from a with the same wraparound rule |
| MUL a b | Low half of a product, identical for signed and unsigned inputs |
| MULH a b | High half of an unsigned product |
| SMULH a b | High half of a signed product |
| UMUL a b | Full unsigned product at twice the input width |
| SMUL a b | Full two's-complement product at twice the input width |
| EQ a b | Return a single 0 on any known mismatch, 1 on complete known equality, otherwise x |
| LT a b, LE a b | Unsigned less than, less than or equal |
| SLT a b, SLE a b | Signed less than, less than or equal |
| CAT high low | Concatenate the two words, with high on the left |
| SHL a N | Shift a left by a constant unsigned count, filling with zeros |
| SHR a N | Shift a right by a constant unsigned count, filling with zeros |
| ASR a N | Shift right by a constant unsigned count, copying the most significant bit |

Shifts preserve the input width. For counts at least as large as the
width, SHL and SHR return zero. ASR fills the whole result with the sign bit. To retain an extra carry, prepend a zero to both operands
with CAT before adding.

Unknown arithmetic uses per-bit carry or borrow propagation. For example,
three-bit 0x1 plus 011 gives 1x0. Both possible sums have bit 2 set.
An unknown appearing on two operand pins is treated independently.

## Products

The two inputs must be equally wide. With four-bit operands 1101 and
0101, UMUL returns 01000001 (13 × 5 = 65) and SMUL returns 11110001
(−3 × 5 = −15). MUL returns 0001 for either interpretation. MULH gives
0100 and SMULH gives 1111. If both halves are needed, use one full
product and slice it. The full operator shares carry logic between
the halves. Its output width is the sum of the two input widths.

A one-bit signed product has possible results 00 and 01. The high bit is
always zero. In any width, multiplication by zero yields all known zeros
even when the other operand is all x. For other inputs the multiplier
can lose information where a single unknown reaches more than one
partial product. Swapping operands preserves each ternary result.

Multiplication expands into a quadratic number of gates. The elaborator
checks the graph limit before building the partial products. Each visible
bit carries the specified delay. The [fixed-point experiment](qproduct.md)
shows how to rescale a full product and the [clocked example](qproduct.md#a-clocked-multiplier)
builds the same unsigned product over four work cycles.

## Signed comparisons and shifts

Comparison operands have the same width. The result is one bit. Reverse
the operands for greater than or greater than or equal. Signed operators
use two's complement. For instance, 1100 is 12 unsigned and −4 signed.
Even one-bit signed words follow this rule, so 1 represents −1. ASR
rounds down when shifting a signed word. A count of one changes 1101
(−3) to 1110 (−2). An unknown sign supplies x on every vacated lane.

LT, LE, SLT and SLE return a definite bit when every independent choice
of the unknown operand bits agrees. For example, SLT 1xxx 0000 is true
and LT 1xxx 0000 is false. Repeated pins are independent, so comparing
an unknown signal with itself can still give x.

The [thermostat](../examples/thermostat.ew) starts heating below −3,
stops at +3 or above and holds its previous setting in between.
The two sampled rules check the next state at those thresholds.

~~~sh
./edgeweave run examples/thermostat.ew --vectors examples/thermostat.csv
./edgeweave verify examples/thermostat.ew --cover
./edgeweave histories examples/thermostat.ew --depth 2
~~~

The shortest joint test presents +3 then −8. Of the 256 two-sample
inputs, 50 exercise both rules. There are five cold choices, five warm
choices and two orders. See the [signed midpoint experiment](midpoint.md)
for a larger test of ASR, SLT and SLE.

## Feedback and delays

Arithmetic expands into primitive gates. The optional after delay belongs to
each visible output bit. An ADD with after 3 therefore delays each changed
bit by 3 ns regardless of the carry chain length. Each delayed lane has its
own inertial timer by default. A change on bit 0 need not postpone bit 1.
[Transport mode](language.md#propagation-delays) tracks transitions
independently for each lane.

Cycle validation runs on the expanded bit graph. The circuit below is legal.
The grounded high bit feeds the next bit and so on. No bit depends on itself.

~~~text
gate q[3:0] SHR q 1 after 1
probe q
until 4
~~~

~~~csv
time_ns,q[3:0]
0,xxxx
1,0xxx
2,00xx
3,000x
4,0000
~~~

A true cycle, even one through a carry helper or a delayed bit, is rejected.
A diagnostic may include an internal helper name such as sum$7. Helpers
are never probed automatically. The limit is 65,536 bits per word and
2,000,000 total primitive nodes including helpers.

## Examples

- [Enabled four-bit counter](../examples/counter_word.ew) and the equivalent
  [individual-gate version](../examples/counter.ew)
- [Eight-bit ALU](../examples/alu.ew) and its [input and check vectors](../examples/alu.csv)
