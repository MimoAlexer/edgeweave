# Same output, wrong address

A memory scanner visits four addresses in order. It should read 0, 1,
0, 1. Flipping its upper address bit moves it halfway around the cycle
and leaves the observed output unchanged forever.

![Two controlled changes in a four-cell scanner](scan-study.svg)

The [scanner](../examples/scan4.ew) refreshes cell 0 to zero on every
rising edge. At that same edge the slot counter advances. On the next
falling edge, two nanoseconds later, a register called `echo` samples
the new slot's contents. The first rise is at 5 ns, the first fall at
7 ns and subsequent cycles take 5 ns.

## Find an error and replay it

~~~sh
./edgeweave check examples/scan4.ew --storage
./edgeweave basins examples/scan4.ew --upsets initial --details
./edgeweave basins examples/scan4.ew --replay-upset 0001010:1001010 --stats
~~~

The storage map is the key to the other reports. Offsets count from the
left of the packed word starting at zero.

~~~csv
offset,bit,initial
0,slot[1],0
1,slot[0],0
2,bank@0,0
3,bank@1,1
4,bank@2,0
5,bank@3,1
6,echo,0
~~~

Choose a `source` and `flipped` pair directly from the [trial table](upsets.md).
The example flips the most significant address bit at phase zero.
The ordinary event engine runs twice. Each row includes **all** RAM
cells, the address and the sampled register. The last column counts
the bits that differ at this step.

~~~csv
step,time_ns,clean,disturbed,differing_bits
0,0,0001010,1001010,1
1,7,0101011,1101011,1
2,12,1001010,0001010,1
3,17,1101011,0101011,1
4,22,0001010,1001010,1
~~~

Each address differs by two modulo four. The last digit of both words
is always the same. Both machines return to their starting words at
22 ns, so repeating the same clock pattern cannot reveal the difference
at this output. Confirm that with a clocked comparison.

~~~sh
./edgeweave equiv examples/scan4.ew examples/scan4.ew --clocked --right-state 1001010 --signals echo --stats
~~~

The comparison exhausts the paired state space after eight active edges.
Select `--signals slot,echo` to see the difference immediately. Compare
a flip at `bank@2` instead to reveal a difference at `echo` after four
active edges. The first command below returns 1 and writes the clean
side's expected values. Replaying the other side returns 1 at the first
wrong sample, 12 ns.

~~~sh
./edgeweave equiv examples/scan4.ew examples/scan4.ew --clocked --right-state 0001110 --signals echo --replay > first.csv
./edgeweave run examples/scan4.ew --state 0001110 --vectors first.csv --until 12 --vcd first.vcd
~~~

To inspect the entire timing diagram, write separate waveform files.

~~~sh
./edgeweave run examples/scan4.ew --until 27 --vcd clean.vcd
./edgeweave run examples/scan4.ew --state 1001010 --until 27 --vcd shifted.vcd
./edgeweave run examples/scan4.ew --state 0001110 --until 27 --vcd changed.vcd
./edgeweave compare clean.vcd shifted.vcd --signals echo
./edgeweave compare clean.vcd changed.vcd --signals bank,echo
~~~

The last comparison returns 1. The asynchronous read differs from 10
through just before 15 ns. The register differs from 12 through just
before 17 ns. These visible intervals differ from the underlying cell
error, which never clears.

## All 508 possible disturbances

Each of the four nominal phases has 127 other seven-bit words. These
include multiple simultaneous flips. The table gives the first time
the output differs when the two machines start at time zero.

| First discrepancy at echo | Exact recovery | Phase shift | Different cycle | Total |
| --- | ---: | ---: | ---: | ---: |
| 0 ns | 8 | 24 | 224 | 256 |
| 7 ns | 0 | 16 | 112 | 128 |
| 12 ns | 0 | 0 | 64 | 64 |
| 17 ns | 0 | 0 | 32 | 32 |
| 22 ns | 0 | 0 | 16 | 16 |
| Never | 4 | 8 | 0 | 12 |

For an invisible error the initial output has to agree. When the
damaged pointer reaches address zero the refresh forces a zero. Thus
the damaged pointer must have the same parity as the clean one. The
other three memory cells must also follow the alternating pattern.
This leaves two choices of pointer and two initial values for cell
zero. Removing the original word leaves **three invisible changes per
phase**. One repairs on the next rise. The two with a shifted pointer
leave a permanent phase difference.

The [independent scanner model](../tools/scan_study.py) computes each
rise and fall directly, checks the [508 outcomes](scan-study.csv)
against native event replays, then checks the first visible discrepancy
or unbounded equivalence for each pair. It also compares three complete
event traces, a reusable expectation file and the drawing above.

~~~sh
python3 tools/scan_study.py ./edgeweave
~~~

## Using starting words with other circuits

- `check FILE --storage` emits a CSV in the same declaration order as
  [basins](basins.md#command-reference). Each register is MSB first.
  Each RAM occupies the position of its read port with ascending
  addresses. The map includes internal cells even when they are hidden
  from normal waveform probes.
- `--state BITS` replaces the full initial storage word after loading any
  memory images. Use one digit per physical bit from `0`, `1` and `x`.
  This also initializes the saved samples of delayed registers. No clock
  edge or scheduled transition is generated by the override. Event runs
  do not have the 22-bit limit of exhaustive graph analysis.
- Repeat `--set NAME=BITS` to replace primary input initial values.
  Disjoint slices are allowed. Timed drives still apply, including
  a drive at zero. For searches the initial values are held only on
  inputs excluded from enumeration, for example with `--fixed`.
- Both options work on `check`, `run`, `capture`, `switching`, `margins`,
  `suite`, `sweep`, `reach`, `histories` and `verify`. Use
  `--left-state BITS` or `--right-state BITS` for clocked equivalence.
  Each design has its own layout. Reuse the matching state and input
  flags when replaying witness vectors.

~~~sh
./edgeweave reach examples/bcd.ew --state 0111 --set step=1 --fixed --target digit=1001 > nine.csv
./edgeweave run examples/bcd.ew --state 0111 --set step=1 --vectors nine.csv --until 6
~~~

## Paired replay limits

`basins FILE --replay-upset SOURCE:FLIPPED` takes two distinct binary
words of the exact storage width. The first must already be on a cycle.
Use the same `--set` and `--image` choices as in the original report.
A pair is a separate output mode. It cannot be combined with the other
basin tables or trial enumeration flags. `--recover-within N` tests just
the chosen pair. `--quiet` still runs and checks both simulations.

The trace reaches the damaged cycle after d steps and continues for
the larger of the two cycle periods. Each replay starts at time zero
with a fresh clock. Mixed-edge circuits sample storage after the fall,
while ordinary VCD files show both edges. The graph and the event engine
must agree at every reported step. Timestamp overflow and excessive
work are rejected before writing CSV.

For S steps, G expanded combinational gates and W storage bits, the
replay adds 2 × (1 + 2S) × (2G + W + 1) to the graph work estimate.
The bound counts both copies and allows for both clock polarities,
even when only one edge captures data. The `--max-work` option applies
to the combined estimate.
