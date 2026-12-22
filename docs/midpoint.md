# Two ways to miss a signed average

The midpoint of 127 and 127 is 127. An eight-bit adder produces −2
before the shift, giving −1. Halving each operand first gives 63 + 63,
or 126. Both shortcuts fail on that pair. Across all 65,536 ordered
pairs each fails exactly one time in four, but their mean absolute
errors differ by a factor of 128.

![Every signed byte pair, with the overflow triangles on the left and odd pairs on the right](midpoint-study.svg)

The target is the floor of the mathematical sum divided by two. A
negative half rounds down. For instance, −3 divided by 2 becomes −2.
The [circuit](../examples/midpoint.ew) uses two's-complement inputs and
[ASR](words.md#signed-comparisons-and-shifts) to apply that convention.

## Try four pairs

~~~sh
./edgeweave run examples/midpoint.ew --vectors examples/midpoint.csv --vcd midpoint.vcd
~~~

~~~csv
time_ns,left[7:0],right[7:0],wrapped[7:0],split[7:0],corrected[7:0],reference[7:0],biased[7:0],outside
0,01111111,01111111,11111111,01111110,01111111,01111111,01111111,1
1,10000000,10000000,00000000,10000000,10000000,10000000,10000000,1
2,11111111,00000001,00000000,11111111,00000000,00000000,00000000,0
3,x0000000,10000000,xx000000,xx000000,xx000000,xx000000,1x000000,x
~~~

At 1 ns both inputs are −128. The narrow sum wraps to zero. At 2 ns
the sum of −1 and 1 fits, but rounding the two halves separately loses
one. The outside flag checks the wrapped result against both ends of
the input interval with SLT and SLE. For known inputs, every wrapped
error falls outside the interval.

## Where the errors come from

- **Add, then halve** wraps the sum by 256 when it exceeds the signed
  range. After halving, the result is 128 too high on 8,256 pairs
  and 128 too low on 8,128. Mean absolute error is 32.
- **Halve, then add** discards a half for each odd input. Two discarded
  halves make one lost unit. There are 128 odd values on each axis,
  so 128 × 128 pairs miss by one. Mean absolute error is 0.25.

The [joint counts](midpoint-errors.csv) show 4,096 pairs on which both
miss. Another 12,288 pairs fail only the first test and 12,288 fail only
the second. Both pass on the remaining 36,864. The [summary](midpoint-study.csv)
also records signed error, where the opposite overflow regions nearly cancel.

## Keep the right answer with unknown inputs

Three circuits give the exact answer on every binary pair.

| Circuit | Construction | Known bits lost to x |
| --- | --- | ---: |
| corrected | Add the shared bits (AND) to the arithmetic half of the differing bits (XOR). | 19,970,784 |
| reference | Sign-extend to nine bits, add, then discard bit 0. | 3,846,036 |
| biased | Flip both sign bits, zero-extend to nine bits, add, discard bit 0, then flip the result's sign bit. | 0 |

The shared bits contribute twice to the sum. That explains why a copy of
their AND survives division by two. The biased version translates both
signed values up by 128 before averaging, then translates the result back.
The nine-bit unsigned sum can represent the full range from 0 to 510.

The [per-bit report](midpoint-xprop.csv) covers all 43,046,721 pairs made
from 0, 1 and x, including the binary subset. For each circuit 79,979,106
output bit positions have a definite answer across all completions of
the inputs. A loss is an x where that answer exists.

In the final row of the trace, the left operand is either −128 or 0.
The right operand is −128. The only midpoint values are −128 and −64.
Both are negative. Sign extension repeats the same unknown bit on two
pins. The local gates can no longer tell that those pins must agree.
All losses in that circuit occur at bit 7. The biased circuit never
duplicates the sign bit, so its result retains the known leading 1.

## Reproduce and audit

~~~sh
python3 tools/midpoint_study.py ./edgeweave
./edgeweave truth examples/midpoint.ew --stats > midpoint-binary.csv
./edgeweave xprop examples/midpoint.ew --signals corrected,reference,biased --max-cases 43046721 --stats
~~~

The [study script](../tools/midpoint_study.py) compares every binary
result with integer floor division and checks the two error regions.
An [independent counting program](../tools/midpoint_oracle.py) propagates
sets of possible carries and counts prefixes with the same state.
It keeps each sign bit correlated with its copy when computing the exact
answer. The study checks those counts against explicit completions at
widths 1 through 4 and compares all 144 numeric fields at width 8 with
the native xprop report. Use --write on the study script to refresh
the three CSV files and the figure.
