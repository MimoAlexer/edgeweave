# From detecting a fault to identifying it

Suppose a six-bit register has a single flipped bit. The fault can
arrive at 0, 4, 8, 12, 16 or 20 ns. We have three probes and 40 ns.
Can we identify which bit flipped and when?

The [register](../examples/serial6.ew) gives 36 possible faults and a
clean run. Read `serial`, `q[3]` and `q[2]` together. At 40 ns, the
clean reading is 100. All 36 faults change it. But nine faults give
the same reading of 101.

![What the 40 ns reading can and cannot reveal](diagnosis-study.svg)

## Compare two plans

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:20:4 --until 40 --signals 'serial,q[3:2]' --minimum-samples --stats
./edgeweave campaign examples/serial6.ew --times 0:20:4 --until 40 --signals 'serial,q[3:2]' --distinguish --require-unique --stats
~~~

The [detection plan](../examples/diagnosis_detect.csv) reads only at
40 ns. The [diagnostic plan](../examples/diagnosis_all.csv) uses seven
readings to preserve all 666 pairwise distinctions.

~~~csv
time_ns,expect.serial,expect.q[3:2]
3,1,00
7,0,00
11,0,00
15,0,10
19,0,11
35,0,11
39,1,01
~~~

Each row holds the clean value. The [case table](diagnosis-codes.csv)
gives the actual three-bit reading at each of these times for all 37
cases. It also includes the 40 ns reading for comparison.

## Two histories that merge

~~~sh
./edgeweave run examples/serial6.ew --flip '0:q[0]' --until 40 --signals 'serial,q[3:2]' --vcd early.vcd
./edgeweave run examples/serial6.ew --flip '4:q[5]' --until 40 --signals 'serial,q[3:2]' --vcd late.vcd
./edgeweave compare early.vcd late.vcd --from 4 --stats
~~~

The first flip changes 000001 to 000000, a state that shifts into
itself. The clean register would shift to 100000 at 4 ns. The second
flip changes that result to 000000. From then on, even observing the
entire register cannot distinguish the two histories. The sample at
3 ns tells them apart.

## Why seven is the minimum

1. A flip of bit 0 before the next edge and a flip of bit 5 just
   after that edge yield the same state from that edge onward. This
   also happens for the transfers 2 to 1 and 3 to 2. The trajectories
   differ only on the earlier bit for the intervening 4 ns block.
   This forces a reading in each of the five blocks before 20 ns,
   and forces taps 0, 2 and 3 for full diagnosis with direct taps.
2. Through 19 ns, eleven histories have the same readings on these
   taps. They are the clean run, the six flips at 20 ns, flips of bits
   1, 4 and 5 at 16 ns and a flip of bit 5 at 12 ns. A single extra
   three-bit reading can yield only eight possible values. At least
   two further readings are necessary, even with more time.
3. The seven-row schedule gives a unique sequence for every case.
   It reaches the lower bound. Other optimal schedules exist.

## Specify the question

`--distinguish` builds the smallest schedule that retains all possible
known-opposite distinctions among the requested pairs. A 0 and a 1 at
any selected bit at any settled integer time constitute a distinction,
including times before the later fault. The default compares the clean
reference with every trial, then every unordered pair of trials.

`--pair-scope` can narrow the comparison. All scopes retain every
clean-versus-trial pair. A single fixed schedule serves the whole grid.
If a time or bit is known, supply that information when interpreting
the readings.

| Scope | Additional trial pairs to compare | Pairs here, including clean | Minimum readings |
| --- | --- | ---: | ---: |
| `all` | Every pair | 666 | 7 |
| `bit` | Different flipped bits, irrespective of time | 576 | 7 |
| `time` | Different injection times, irrespective of bit | 576 | 6 |
| `known-bit` | Same bit, different times | 126 | 2 |
| `known-time` | Same time, different bits | 126 | 2 |

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:20:4 --until 40 --signals 'serial,q[3:2]' --distinguish --pair-scope known-time --require-unique --stats
~~~

An unknown value cannot establish a definite distinction. For example,
a clean x and two trials yielding 0 and 1 leave two unresolved pairs.
The two faulty runs are distinguishable from one another. The solver
therefore checks pairs directly, including when the clean probe is x.

## Find the missing tap

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:20:4 --until 40 --signals 'serial,q[3]' --distinguish --require-unique --stats
~~~

The command emits a schedule that retains 661 of 666 distinctions
and exits 1. The first unresolved pair is a flip of bit 2 at time 0
and of bit 1 at 4 ns. Bit 2 is invisible until the next edge, when
both runs enter the same state. Reading bit 2 as well resolves all
five such pairs. The [study data](diagnosis-study.csv) covers every
nonempty subset of the six direct taps. No two taps can separate
more than 661 pairs for this grid.

## Status and limits

- `--require-unique` returns status 1 after writing the best attainable
  schedule if any requested pair is unresolved. It also reports the
  first example. Otherwise an incomplete set of distinctions is a valid
  analysis result. Read `pairs`, `separable_pairs`, `unresolved_pairs`
  and `ignored_pairs` with `--stats`.
- `--minimum-samples` targets detection only. It cannot be combined
  with `--distinguish`. `--detect-within` applies only to comparisons
  against the reference and is unavailable for pairwise planning.
- `--max-pairs` defaults to 250,000 with a ceiling of one million.
  It bounds the full set before filtering by scope, including all
  clean comparisons. For n injections this is n(n+1)/2.
- For `--distinguish`, `--max-changes` counts reference and trial
  bit changes together, including trial deviations at time zero.
  Its default and ceiling are one million. Pair scans, setting up
  snapshots and recording changes consume the shared work limit.
  The other [sample planning limits](serial.md#selection-rules) apply.
- The schedule separates the modeled cases at the selected probes.
  A different stimulus, an error outside the grid or multiple
  simultaneous faults can yield other readings.

## Reproduce the result

~~~sh
python3 tools/diagnosis_study.py ./edgeweave
~~~

The scalar model checks all 37 event traces and exhausts all subsets
of up to eleven distinct time blocks. It verifies 408 native results
across six objectives, every direct tap selection at 40 ns and five
earlier horizons on taps 0, 2 and 3. Independent [tests with x values
and delayed signals](../tests/distinguish_oracle.py) enumerate every
integer sample subset on smaller circuits.
