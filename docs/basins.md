# Does every starting state converge?

A feedback circuit can look healthy from reset and run forever from
another state. The `basins` command builds a map from **every binary
storage word** to its next word with the primary inputs held fixed. It
finds every repeating cycle, including fixed points. The basin of a cycle
contains the starts that eventually reach it, including the cycle itself.

~~~sh
./edgeweave basins examples/spiral.ew --converge 0000000000000000
./edgeweave basins examples/spiral.ew --set gain=01000001 --stats
~~~

The first command proves that all 65,536 pairs settle at zero in at most
eight steps. Increasing the gain by a single code gives the next report.

~~~csv
cycle,period,basin,max_distance,total_distance,initial_distance
0000000000000000,1,1,0,0,
0000000000000001,4,510,8,3064,
0000000100000001,4,65025,8,433840,8
~~~

Now there are two four-step cycles as well as the origin. The declared
start reaches the last cycle in eight steps. Try adding
`--converge 0000000000000000` to the second command. It exits with
status 1 and reports the first failing word in unsigned order.

## How a single gain step changes the result

![Two clocked paths from the same start](spiral-study.svg)

[The circuit](../examples/spiral.ew) stores two signed bytes. On each
rising edge it replaces the pair (x, y) with (−g y / 128, g x / 128),
rounding each component to the nearest integer with ties to even. Both
products use the **old** pair. The horizontal multiplier negates the
gain so that the code −128 never needs to be negated in a byte.

In exact arithmetic every gain here is less than one after scaling.
A magnitude of 1 multiplied by 64/128 lands halfway between 0 and 1,
so the circuit rounds it to 0. At 65/128 it rounds back to 1. The
quarter turn now keeps every nonzero component moving.

| Gain code | Starts ending at zero | Starts on a path to an axis loop | Starts on a path to an off-axis loop | Four-step loops |
| ---: | ---: | ---: | ---: | ---: |
| 64 | 65,536 | 0 | 0 | 0 |
| 65 | 1 | 510 | 65,025 | 2 |
| 127 | 1 | 510 | 65,025 | 4,160 |

At 65, the 510 axis starts have one nonzero coordinate, with 255
choices of value and two choices of axis. All 255² other nonzero pairs
reach the square with corners (±1, ±1). Each side is two integer steps.
For the plotted start (−128, 64), tick 8 lands at (−1, 1) at 15 ns.
Follow one full turn in the CSV or inspect a clocked VCD.

~~~sh
./edgeweave basins examples/spiral.ew --set gain=01000001 --cycles
./edgeweave basins examples/spiral.ew --set gain=01000001 --orbit initial
./edgeweave run examples/spiral.ew --vectors examples/spiral65.csv --until 23 --vcd spiral.vcd --stats
~~~

### Deriving the number of cycles

For g in 0 through 127, a positive integer magnitude m survives one
step when m(128 − g) < 64, or at equality when m is even. The largest
survivor K is 0 through gain 64. Above 64 it is the integer part of
64 / (128 − g). An exact quotient in that range is a power of two
of at least 2, so the tie preserves it.

The magnitude map is monotone. Every integer above K decreases by at
least one per step without falling below K. Inside the square from
−K to K the circuit simply rotates. The center is fixed. The remaining
(2K + 1)² − 1 points form K(K + 1) disjoint four-step loops. This gives
an independent prediction for [all 128 gains](spiral-study.csv).

## Rounding a scalar feedback loop

[Fade](../examples/fade.ew) uses one signed register with q′ = q g / 128
and selects the rounding policy with a two-bit mode. The default gain
is −64. At −65 the 255 nonzero starts alternate between −1 and 1 after
at most eight steps. For gain −127, rounding toward zero takes up to
128 steps to settle, while rounding down can take 255.

~~~sh
./edgeweave basins examples/fade.ew --orbit initial
./edgeweave basins examples/fade.ew --set gain=10111111 --cycles
./edgeweave basins examples/fade.ew --set gain=10000001 --set mode=10 --orbit initial
~~~

| Mode | Policy at −127/128 | Zero basin | Two-step cycles | Longest approach |
| --- | --- | ---: | ---: | ---: |
| 00 | Nearest, ties to even | 1 | 64 | 64 |
| 01 | Toward zero | 256 | 0 | 128 |
| 10 | Floor | 256 | 0 | 255 |

The floor trajectory from −128 visits every byte before settling.
For q < 0 assign rank −2q − 1, and for q ≥ 0 assign rank 2q. Each
step from a nonzero code decreases its rank by one, from 255 to 0.
See the [full scalar sweep](feedback-scalar.csv).

## Command reference

~~~sh
./edgeweave basins examples/bcd.ew --set step=1 --states --stats
~~~

Use a zero-delay circuit with one periodic clock and at least one
register or RAM cell. All storage must use this clock. Omit timed drives
and checks, including sampled assertions. An `until` horizon applies
to an event replay. This command always follows cycles to completion.

- Inputs hold their declared values. Repeat `--set NAME=BITS` for
  distinct inputs or disjoint slices. Unknown inputs are accepted only
  if every binary word has a fully binary successor. An unknown successor
  is an error, with the starting word and offending bit in the diagnostic.
- State words follow declaration order, most significant bit first per
  register. RAM occupies the position of its read port with locations
  ordered from address zero upward. Use `--stats` to see the expanded
  order and initial word. Standard `--library` and `--image` options work.
- Each step processes every active edge once. A rising-only circuit
  advances to the next rise. A falling-only circuit advances to the next
  fall. A mixed circuit processes a rise then a fall. All registers
  capturing on the same edge read the same settled snapshot. The map
  observes a mixed circuit after the fall and can miss intermediate states.
- The default report lists one row per cycle ordered by its smallest
  binary word. Distance counts steps to first entry, with distance zero
  on the cycle. `total_distance` sums all distances in the basin.
  `initial_distance` is filled only in the declared start's basin. With
  unknown initialization the field stays blank in every row.

Choose at most one detailed report. The [storage upset mode](upsets.md)
uses the same graph to check whether a damaged counter returns to the
right phase.

| Option | Result |
| --- | --- |
| `--replay-upset SOURCE:FLIPPED` | [Paired event simulations](scan.md#paired-replay-limits) from a cycle state and its disturbed word. |
| `--upsets initial` or `--upsets BITS` | Simultaneous bit flips at every phase of the selected cycle. |
| `--states` | Each start in unsigned order with successor, cycle identifier, distance and first entry. |
| `--cycles` | Every cycle in transition order, starting at its smallest word with offset zero. |
| `--orbit initial` or `--orbit BITS` | The step number, sample time, word, remaining distance and entry from the chosen start through the first repeated word, inclusive. An unknown initial state needs an explicit binary start. |

`--converge BITS` checks **every** binary start, even alongside a single
orbit. A different fixed point or any longer cycle fails the check.
`--quiet` suppresses CSV. `--stats` prints graph size and work on stderr.
A failed convergence check returns 1. Bad input, over-budget work or
a timestamp outside the unsigned 64-bit range returns 2.

The default `--max-states` is 65,536. The hard cap is 22 storage bits
(4,194,304 states). The default `--max-work` is 100,000,000. One batch
of up to 64 states costs (2 × expanded gates + storage bits) per active
edge. Both limits are checked before building the graph. Large detailed
reports can occupy much more space than the in-memory graph.

For time-varying inputs from a specific reset, use [reach](reach.md)
or [verify](verify.md). For delayed feedback or more than one clock,
use [event simulation](language.md).

## Reproduce the experiment

~~~sh
python3 tools/feedback_study.py ./edgeweave
~~~

The independent Python model walks all 195,840 scalar cases directly.
For the 8,388,608 planar cases it groups each axis by final magnitude,
sign and arrival time, then predicts basin sizes, times and periods.
It also checks all 65,536 state records individually at gains 64, 65
and 127. Finally it checks the native orbit reports and runs the two
vector files through the event engine. Add `--write` to regenerate
the two CSV tables, vector files and SVG figure.
