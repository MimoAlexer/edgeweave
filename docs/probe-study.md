# Where should the second probe go?

Keep one probe on the final carry of [this eight-bit adder](../examples/ripple8.ew).
Move a second probe from bit 7 to bit 4. The smallest test suite shrinks
from 15 additions to 9, a **40% reduction**. Both arrangements can detect
109 of the same 188 candidate single stuck-at faults.

![Minimum number of additions versus the second probe position, with 97 shared faults and 12 unique to each of the bit 4 and bit 7 positions](probe-study.svg)

[All 511 output selections](probe-study.csv) · [Nine replay vectors](../examples/nine.csv) · [Fault definitions](faults.md)

## Repeat the comparison

~~~sh
./edgeweave faults examples/ripple8.ew --signals 'result[8],result[7]' --minimum --stats > fifteen.csv
./edgeweave faults examples/ripple8.ew --signals 'result[8],result[4]' --minimum --stats > nine.csv
./edgeweave run examples/ripple8.ew --vectors nine.csv --quiet --stats
./edgeweave faults examples/ripple8.ew --vectors nine.csv --quiet --stats
~~~

The replay has nine additions and 18 bit checks. The coverage report
finds 109 detectable faults using just those checks. A separate full sweep
uses 65,536 binary input pairs to establish which faults are observable
for each choice of probes.

| Additional sum bit | Detectable faults | Minimum tests |
| ---: | ---: | ---: |
| 7 | 109 | 15 |
| 6 | 109 | 13 |
| 5 | 109 | 11 |
| 4 | 109 | 9 |
| 3 | 107 | 11 |
| 2 | 107 | 13 |
| 1 | 107 | 15 |
| 0 | 107 | 16 |

## Why the middle helps

A carry error in a low bit reaches a distant output only if intervening
bits pass that error along. Each intervening pair must contain a 0 and
a 1. Two zeroes suppress the carry. Two ones force it high.

Bit 7 leaves seven low positions whose carry errors need to reach that
probe. Bit 4 exposes the carry into the upper half through the XOR
that computes sum bit 4. This shortens the required chain of propagating
positions. One input pair can then reveal a lower-half error at bit 4
and, in a separate single-fault run, an upper-half error at the carry.
The [carry-only derivation](fault-study.md#why-fewer-observations-need-more-tests)
explains how disjoint detecting sets bound the necessary test count.

The two configurations share 97 detectable faults. Each adds 12 unique
ones, from the sum path and named copies of its chosen bit. A design that
must expose bit 7 errors still needs that observation. Equal totals alone
do not establish equivalent coverage.

## All output subsets

The result has nine bits, so there are 511 nonempty observation sets.
The table maximizes the number of detectable faults for each probe count.
When several sets tie, it chooses the fewest tests and then the numerically
smallest observation mask. Bit 8 is the final carry.

| Probes | Observed positions | Detectable faults | Minimum tests for that choice |
| ---: | --- | ---: | ---: |
| 1 | 7 | 97 | 15 |
| 2 | 7, 4 | 109 | 9 |
| 3 | 7, 5, 4 | 121 | 9 |
| 4 | 7, 6, 5, 4 | 133 | 9 |
| 5 | 8, 7, 6, 5, 4 | 145 | 9 |
| 6 | 8, 7, 6, 5, 4, 2 | 155 | 5 |
| 7 | 8, 7, 6, 5, 4, 2, 0 | 165 | 5 |
| 8 | 8, 7, 6, 5, 4, 3, 2, 0 | 175 | 4 |
| 9 | 8 through 0 | 185 | 4 |

Each row of [the dataset](probe-study.csv) lists a nine-bit selection
mask ordered from bit 8 down to 0, a probe count, a fault count, a
proven minimum and the corresponding input-pair numbers. A 1 in the mask
means the bit is observed. Divide an input-pair number by 256. The
quotient is the left operand, the remainder is the right operand.

## Verification

~~~sh
python3 tools/probe_study.py ./edgeweave
python3 tools/probe_study.py ./edgeweave --all
~~~

The first command checks every stored solution using an independent
[Boolean model](../tools/ripple_fault_oracle.py) of each named adder wire.
It also reruns seven native searches. Add --all to regenerate all 511
solutions in memory and compare their exact CSV bytes. Use --write to
refresh the data and figure after intentional design changes.

For every observation mask, [the checker](../tools/probe_study.py)
unions the individual output detection sets, verifies that the witness
rows cover all observable faults, then establishes a lower bound. It
finds disjoint sets of inputs required by different faults. To match
a bound of k, a solution needs one input from each of the k sets.
A remaining fault that intersects only one such set restricts the
choice within it. If those restrictions are incompatible, at least one
more test is necessary. For the low XOR bit alone, enumeration over
four distinct detection patterns rules out two tests. Every upper and
lower bound matches.

The conclusions apply to the stated adder topology, binary stimulus,
named-wire fault list and observation points. Rewiring stages or
selecting different fault sites can change the answer.
