# One input pair caused 75.9% of the squared error

Represent each signed byte as a code divided by 128. The smallest value
is −1 and the largest is 127/128. Multiply −1 by −1 and the exact answer
is +1, one step beyond that range.

A circuit that drops excess bits stores −1. Its error is −256 output
steps. Squaring that error gives 65,536. All **65,535 other input pairs
together** contribute only 20,821 to the same sum.

![Squared error for every signed eight-bit fixed-point product under three rounding policies](qproduct-study.svg)

These counts weight all ordered pairs equally. The large contribution
depends on the chosen metric. For absolute error the same pair contributes
256 of 31,872 steps, about 0.80%.

## Multiply and rescale

The [example](../examples/qproduct.ew) uses Q1.7, with one sign bit and
seven fractional bits. For integer codes a and b, the real product is
(a × b) / 16,384. To compare it with an output code, use (a × b) / 128.

~~~sh
./edgeweave run examples/qproduct.ew --vectors examples/qproduct.csv --vcd qproduct.vcd
~~~

The [eleven input pairs](../examples/qproduct.csv) include extremes and
ties in both directions. The first two input columns store left and right.
The 16-bit SMUL result retains the full signed product. The remaining
columns use four ways to convert it back to eight bits.

| Output | Rule | Sum of squared errors | Mean absolute error | Mean signed error |
| --- | --- | ---: | ---: | ---: |
| wrapped | Floor, keep low byte | 86,357 | 0.486328 | −0.486328 |
| clipped | Floor, clip to maximum | 20,822 | 0.482437 | −0.482437 |
| half_up | Nearest, ties toward +∞, clip | 5,462 | 0.248062 | +0.013657 |
| even | Nearest, ties to even, clip | 5,462 | 0.248062 | −0.000015 |

All errors are in steps of 1/128. A squared error uses the square of that
step. Every policy returns the exact product on 2,303 pairs. The remaining
pairs show why the size and sign of a miss also matter.

The floor is product[15:7]. Dropping its top bit gives the wrapped byte.
The only out-of-range floor is +128. It has different top two bits, so
the clipping module detects that mismatch and substitutes 01111111. This
particular positive-only clip relies on the product's lower bound of −127.

## Why the two nearest rules differ

Product bit 6 marks a remainder of at least half a step. If any lower
bit is 1 as well, round up. For an exact tie, use the low bit of the
floor to decide which adjacent code is even. In a product with codes
1 and 64 the exact output code is 0.5. The half-up result is 1 and the
even result is 0. For codes −3 and 64 the exact value is −1.5. Those
rules give −1 and −2, respectively.

There are 1,792 ties. Half have an odd floor. The two rules have identical
magnitudes of error, but ties to even cancel the aggregate rounding bias.
The one clipped product leaves a total signed error of −1 across all pairs.

## Audit the counts

~~~sh
python3 tools/qproduct_study.py ./edgeweave
python3 tools/qproduct_oracle.py > modular-errors.csv
./edgeweave truth examples/qproduct.ew --stats > products.csv
~~~

The [study](../tools/qproduct_study.py) checks every emitted row against
integer arithmetic and compares all four error distributions with a
[separate count](../tools/qproduct_oracle.py) that uses only 256 residues.

Each signed byte occurs once modulo 256. When an operand has exactly
k trailing zero bits, multiplying by it can produce only multiples of
2 to the power k. Each such residue has 2 to the power k possible partners.
There are 128 divided by 2 to the power k such nonzero operands. They
contribute 128 pairs to each eligible residue. Zero adds another 256 pairs
to residue zero. The low seven bits give the remainder and bit 7 gives
the parity of the floor. Account separately for the single overflow.

Inspect the [integer totals](qproduct-study.csv) and [signed histogram](qproduct-errors.csv).
Its error_128 column is 128 times the error in output steps so fractional
errors remain exact. The oracle's CSV should match that histogram. Pass
--write to the study script to regenerate both files and the figure.

## A clocked multiplier

The [shift-and-add design](../examples/serial_mul.ew) accepts two
unsigned four-bit operands when start and ready are high at a rising edge.
It uses a single eight-bit accumulator. Each of the next four rising edges
adds the current multiplicand if the multiplier's low bit is set, then
shifts the operands in opposite directions. Its separate UMUL reference
feeds only the checks.

~~~sh
./edgeweave run examples/serial_mul.ew --vectors examples/serial_mul.csv --vcd serial_mul.vcd
./edgeweave verify examples/serial_mul.ew --stats
./edgeweave verify examples/serial_mul.ew --cover --stats
~~~

In the [trace](../examples/serial_mul.csv), 13 × 11 starts at 5 ns.
An attempted 15 × 15 request at 15 ns arrives while busy and has no effect.
The accumulator goes through 13, 39, 39 and 143. Done rises at 45 ns.
The next request at 55 ns succeeds and produces 225 at 95 ns.

Three pre-commit rules check the exact four-edge latency using an
independent delay line, the product against the saved UMUL answer, and
readiness when done. The formal search exhausts 1,472 states and 753,664
transitions for all **binary** inputs. Done appears just after the fourth
work edge. The sampled checks observe it at the next edge, so the shortest
test that exercises every rule has six edges including the load.

The [regression](../tests/product.py) changes the addend select from
multiplier bit 0 to bit 1 in a temporary copy. The search finds the shortest
failure on 1 × 1. Its drive sequence fails the modified design at 55 ns
and passes on the original. This also checks the formal witness against
the event-driven simulator.
