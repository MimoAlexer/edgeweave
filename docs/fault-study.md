# How much of the sum can you see?

To test an eight-bit adder, start by watching just the final carry bit.
That exposes 97 faults. **At least 17 additions** are necessary to see all
97. Now watch the whole nine-bit result. That exposes 185 faults, and
**four additions** suffice. The adder, fault sites and input space stay
the same throughout.

![Nine choices of observed bits, their detectable faults and the minimum number of input pairs](fault-study.svg)

For noncontiguous choices of output bits, see [all 511 observation sets](probe-study.md).

[Measured counts and minimum sets](fault-study.csv) · [Four replay vectors](../examples/ripple_tests.csv) · [Adder source](../examples/ripple8.ew)

## Run the experiment

~~~sh
./edgeweave faults examples/ripple8.ew --signals 'result[8]' --compact --stats
./edgeweave faults examples/ripple8.ew --compact --stats > four.csv
./edgeweave run examples/ripple8.ew --vectors four.csv --quiet --stats
./edgeweave faults examples/ripple8.ew --vectors four.csv --quiet --stats
./edgeweave faults examples/ripple8.ew --only-undetected
python3 tools/fault_study.py ./edgeweave
python3 tools/fault_count.py
~~~

The [fault model](faults.md) fixes one of 94 named signal bits at either
0 or 1, for 188 faults. It includes inputs, cell internals, intermediate
bus copies and output bits. All 65,536 binary input pairs are allowed.
The two operands have separate wires, so swapping operands can change
the faults a pair detects.

With the complete sum visible, these four additions expose all 185
detectable faults. The replay checks their 36 output bits on the ordinary
event engine. The independent reference checks the same inputs under
every fault. The [CSV grader](faults.md#grade-an-existing-vector-file)
also re-evaluates these vectors and reports 185 detections.

~~~csv
time_ns,drive.left[7:0],drive.right[7:0],expect.result[8:0]
0,00000000,00000000,000000000
767,00000010,11111111,100000001
21845,01010101,01010101,010101010
43435,10101001,10101011,101010100
~~~

Three faults remain unobservable. The incoming carry at bit 0 is tied low.
That forces the AND gate named passed to zero regardless of its either
input. Both stuck levels on either are invisible. Holding passed at its
usual zero also leaves the result unchanged.

## Why fewer observations need more tests

At each bit, write G for input pair 11, K for 00, and P for 01 or 10.
G generates a carry, K clears it, and P passes the incoming carry. The
cell computes the outgoing carry as generated OR (either AND carry-in).
Here generated is the AND of the operand bits and either is their OR.

Suppose the lowest k sum bits are hidden. The observed range is
result[8:k]. To see a carry error from a hidden position j, all positions
from j+1 through k−1 must be P. Otherwise a later G or K overwrites it.
For k less than 8 the next sum bit reveals the difference. At k=8 only
the final carry does.

For k from 2 through 8, the following faults require distinct assignments.

- Each of the k hidden generated gates stuck at 0 requires G with carry-in
  0. It must be the highest non-P position among the hidden bits.
- Each of the k−1 hidden either gates above position 0 stuck at 1 requires
  K with carry-in 1. It too must be the highest non-P position.
- The low left and right inputs stuck at 1 require all k hidden pairs
  to be P, with opposite choices of 01 and 10 at position 0.

These mutually exclusive requirements give a lower bound of 2k+1 tests.
For each range the saved vectors attain the bound.

For k=0 or k=1, the two faults on either at bit 1 already need two
different rows, both with a carry from bit 0. They require K and P at
bit 1 respectively. Both rows have G at bit 0. With bit 0 hidden, the
two low input stuck-at-1 faults still require both 01 and 10 there.
With bit 0 visible, one extra row cannot both toggle the two low inputs
down and make their XOR high. Either way, at least four tests are necessary.

## A small counterexample to greedy selection

When observing result[8:1], the default --compact algorithm selects
five tests. Every one is necessary within that particular set. Replace
the whole set with cases 256, 767, 21845 and 43435 and four suffice.
The study checks both covers. The native [--minimum search](faults.md#prove-a-minimum)
also finds a four-addition solution for this case. A row's number is 256 × left + right.

| Observed bits | Detectable faults | Greedy suite | Proven minimum |
| --- | ---: | ---: | ---: |
| 8 | 97 | 17 | 17 |
| 8 to 7 | 109 | 15 | 15 |
| 8 to 6 | 121 | 13 | 13 |
| 8 to 5 | 133 | 11 | 11 |
| 8 to 4 | 145 | 9 | 9 |
| 8 to 3 | 155 | 7 | 7 |
| 8 to 2 | 165 | 5 | 5 |
| 8 to 1 | 175 | 5 | 4 |
| 8 to 0 | 185 | 4 | 4 |

## What if you choose four additions at random?

For the whole sum, 23,061,335,040 sets of four distinct input pairs
cover all 185 detectable faults. There are 768,543,969,628,897,280
possible sets. A uniformly random set succeeds about **once in 33.3
million**. This probability applies to this exact implementation and
fault list.

[The counting program](../tools/fault_count.py) works from the low bit up
with four labeled rows. At bit 0, exactly two rows must generate a carry.
The other two must include a P and together place a 0 on each low input
at least once. There are 36 possible first columns. At each
higher position, three local patterns are necessary.

1. G with carry-in 0 detects generated stuck at 0.
2. K with carry-in 1 detects either stuck at 1.
3. P with carry-in 1 detects either stuck at 0.

Together they exercise both levels of each local input, sum, carry,
partial XOR and propagated carry. With the full sum observable, any
change in outgoing carry appears at the next sum bit or final carry.
Thus these conditions also suffice.

Enumerating the 256 possible four-row columns gives the transition
counts below. Symmetry makes only the number of incoming carries matter.

| Incoming high carries | Two outgoing | Three outgoing |
| --- | ---: | ---: |
| Two | 24 | 4 |
| Three | 6 | 24 |

Start with (36, 0), apply the table seven times, add the totals and
divide by 24 to forget row order. Every minimum set uses distinct rows.
As an independent check, direct enumeration of all four-test sets for
two and three bits gives 42 and 1,188 successful sets respectively.

## Verification

[The independent reference](../tools/ripple_fault_oracle.py) expresses
the named stages as Boolean equations on integers with 65,536 bits.
Each bit represents one addition. The reference forces a chosen wire
to its stuck value and recomputes the entire circuit. [The study](../tools/fault_study.py)
matches 1,692 detection counts and first witnesses to the CLI. It also
checks the disjoint lower-bound groups, every selected row, every minimum
and the checked-in chart. Run with --write to regenerate the CSV and SVG.

These numbers measure what a test can observe in a particular single-fault
model. A different implementation, observation list or fault universe can
change both the coverage and the required number of tests.
