# Two correct adders, one missing carry

Both eight-bit adders return the right sum on **all 65,536 binary input
pairs**. Allow one more input value, x for unknown, and a difference
appears. The adder that reuses its XOR for carry propagation reports an
unnecessary x on at least one output bit for **5,699,750 of 43,046,721
pairs (13.24%)**. The OR version loses no known output bits in this test.

![Percentage of ternary pairs with at least one lost bit, growing from zero at one bit to 13.24% at eight bits with XOR carry. OR stays at zero.](carry-study.svg)

## See it in two bits

Consider x1 plus 11. The two possible sums are 01 + 11 = 100 and
11 + 11 = 110. The top bit is always 1. The low column sends a carry
of 1 into the next column, whose two operand bits are x and 1.

Both full adders use the following equations.

~~~text
sum       = a XOR b XOR carry_in
generated = a AND b
carry_out = generated OR (propagate AND carry_in)
~~~

The [first circuit](../examples/ripple_xor.ew) reuses a XOR b for
propagate. The [second](../examples/ripple8.ew) computes a OR b.
For known inputs the two propagate terms differ only when a and b
are both 1. Then generated is 1, so either formula gives a carry.

With a = x, b = 1 and carry_in = 1, the distinction becomes visible.

| Signal | XOR propagation | OR propagation |
| --- | --- | --- |
| generated | x | x |
| propagate | x | 1 |
| propagate AND carry_in | x | 1 |
| carry_out | x | 1 |

In the XOR circuit one of the two paths into the final OR must be 1.
The local gates lose that relationship when they evaluate each x
separately. The OR version can determine the carry directly.

## What was counted

Each of the sixteen input positions independently takes 0, 1 or x.
For each pair of eight-bit operands, compare all nine output bits,
including carry, against every compatible binary addition. Count a bit
as lost only if every completion agrees and the gate simulation returns x.

| Eight-bit observations | Count |
| --- | ---: |
| All output bits over all pairs | 387,420,489 |
| Genuinely ambiguous bits | 288,309,507 |
| Definite bits from completion consensus | 99,110,982 |
| Definite bits preserved by OR propagation | 99,110,982 |
| Definite bits preserved by XOR propagation | 91,281,232 |
| Known zeros lost by XOR propagation | 2,691,504 |
| Known ones lost by XOR propagation | 5,138,246 |

The XOR circuit loses 7,829,750 bits in total, about 7.90% of definite
bits. Several losses can occur in one pair. The chart counts each
affected pair once. Every ternary pattern receives equal weight. These
percentages describe the simulation model. They do not estimate a
physical failure rate or the frequency of x in a real workload.

## Reproduce the experiment

~~~sh
make -j2
make study
~~~

The [study runner](../tools/carry_study.py) checks binary equivalence
between the adders and compares every binary sum with integer addition.
It runs [xprop](xprop.md) on both designs at widths 1 through 8. For
smaller widths it fixes higher operand bits at zero and observes the
low sum bits plus the carry. The native implementation folds the binary
truth table into ternary completion sets and compares the result against
ordinary gate evaluation.

A separate [carry-set model](../tools/carry_oracle.py) counts all pairs
by retaining the possible incoming binary carries, the simulated carry
and whether any lower output has already lost a bit. Each new column
extends each state with nine possible pairs of input digits. At widths
1 through 4 the script also checks every binary completion directly.
The runner verifies all 104 aggregate and per-bit rows in the
[raw counts](carry-study.csv) and reconstructs the chart byte for byte.

For the individual eight-bit reports, run the following commands.

~~~sh
./edgeweave xprop examples/ripple8.ew --max-cases 43046721 --stats
./edgeweave xprop examples/ripple_xor.ew --max-cases 43046721 --stats
~~~

The two eight-bit CLI calls took 2.34 and 1.80 seconds respectively
in one run on a shared Linux x86-64 machine with GCC 14.2 and -O2.
Host load changes these times. Each used 1,179,639 bytes for its
binary table and merge workspace. Timing and memory totals for other
parts of the process are outside that table-size metric.
