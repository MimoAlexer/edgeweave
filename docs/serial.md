# How few observations catch every visible error?

A [six-stage shift register](../examples/serial6.ew) has one serial
output. It shifts right every 4 ns. Four XOR taps feed the next bit
back into the left end. Starting at 000001, the register visits all
63 nonzero words before repeating.

Flip any one of the six bits at 0, 1, 2 or 3 ns. Watching the serial
output through 35 ns reveals each of these 24 trials. Can a tester
catch all of them with just two readings?

![A greedy choice takes three samples. Two suffice.](serial-study.svg)

## Generate and replay the schedule

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:3 --minimum-samples --stats > plan.csv
./edgeweave run examples/serial6.ew --observe plan.csv --vcd good.vcd --stats
./edgeweave run examples/serial6.ew --observe plan.csv --flip '1:q[2]' --vcd upset.vcd --stats
~~~

The [generated schedule](../examples/serial6_plan.csv) contains the
expected levels of the undisturbed circuit.

~~~csv
time_ns,expect.serial
31,1
35,0
~~~

The second run exits 1. It sees 0 at 31 ns where the clean run saw 1.
The VCD is still available. Change the flip to `1:q[3]` and the
mismatch moves to 35 ns. Both runs check a single physical output.

## Why two suffice

Each dot in the [matrix](serial-grid.csv) represents all four injection
times for one flipped bit. The chart uses the last nanosecond of each
4 ns block. Sampling at 27 ns catches 16 trials at once. That leaves
errors in bits 2 and 3. Neither appears at the same time as the other
during this run, so two more observations are needed.

The 31 ns column catches all three even-indexed bits. The 35 ns column
catches all three odd-indexed bits. No single column can cover both
bit 2 and bit 3. Hence two is optimal. The two readings distinguish
even and odd positions but do not identify the exact faulty bit.

To locate the fault, [compare pairs of cases](diagnosis.md) with
`--distinguish`. It also retains readings that tell two faulty cases
apart, even when both are already detected.

## Trade time for fewer samples

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:3 --until 24 --minimum-samples --stats
./edgeweave campaign examples/serial6.ew --times 0:3 --until 184 --minimum-samples --stats
~~~

All 24 trials are visible by 20 ns. Letting the register shift longer
makes it possible to group their detections into fewer observations.

| Horizon in ns | Minimum samples | One schedule at the shortest horizon |
| --- | ---: | --- |
| 20–23 | 6 | 3, 7, 11, 15, 19, 20 |
| 24–31 | 3 | 11, 15, 24 |
| 32–183 | 2 | 31, 32 |
| 184 | 1 | 184 |

## Observe more bits at once

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:248:4 --until 271 --signals 'q[1:0]' --minimum-samples --stats
./edgeweave run examples/serial6.ew --observe examples/serial6_pair.csv --until 271 --quiet --stats
~~~

Inject once at each of the 63 phases and at each bit, giving 378
trials. The first group starts at time zero. The remaining groups
start just after a rising edge. The final six errors have only six
4 ns blocks to reach the output.

| Signals read at each instant | Minimum | Schedule in ns |
| --- | ---: | --- |
| `serial` | 6 | 251, 255, 259, 263, 267, 271 |
| `q[1:0]` | 3 | 255, 263, 271 |
| `q[2:0]` | 2 | 259, 271 |
| `q` | 1 | 271 |

The final six errors reach the serial output in six disjoint windows.
For the wider selections the [study](../tools/serial_study.py) checks
every smaller combination of distinct detection sets. Feedback can
carry a copy of an error back to a second tap, so the serial proof
does not automatically extend to multiple probes.

## Selection rules

- Add `--minimum-samples` to a [timed campaign](campaign.md). The
  injection grid specifies possible disturbances. The optimizer can
  sample at **any integer time** through the horizon, including times
  without a scheduled event. All selected probes are read together.
- A trial is detectable if some selected bit has a known 0 opposite
  a known 1 at least once. An x on either side cannot establish this.
  A trial can have multiple disjoint detection intervals.
- `--detect-within N` limits each trial's candidate times to its
  injection through N ns later, inclusive. The schedule still covers
  all eligible trials. Missing the deadline in any trial returns 1.
  Without a deadline, trials with no definite detection are omitted
  from the objective. Compare `scheduled_trials` to `trials` in
  `--stats` to see the difference.
- The output minimizes the **number** of readings. Other optima can
  have different timestamps. To see the full per-trial report, run
  the same command without `--minimum-samples`.
- `--stats` reports the number of eligible intervals and distinct
  closing times, the solver used, an initial lower bound, branch count
  and the final sample count. A successful solve proves the minimum
  even when the initial bound was lower. Zero eligible trials give
  the header alone.
- `--max-intervals` may lower the one-million-window cap. The exact
  solver limits its coverage matrix to 64 MiB. Sorting, matrix setup,
  search and result construction share the campaign work limit. A
  limit error stops the command with status 2 before CSV output.
  No incomplete search is reported as optimal.

## Replaying independent checks

`run --observe PATH` reads `time_ns` and one or more disjoint
`expect.NAME` columns. Every row must have strictly increasing integer
time and one complete value per column. A header without data rows is
valid. Both the generated schedule and the reader support up to
1,000,000 rows and 16,777,216 expected bits in total.

Pass the same netlist, vector drives, delays, initial conditions and
horizon used to generate the schedule. The file does not extend the
run. Use `-` to read a schedule from stdin if the netlist and vectors
are files. Observations can overlap inline expectations or checks in
`--vectors`. They are checked independently. The schedule adds no
simulator events and does not alter the waveform.

Every unequal bit, including a difference involving x, fails a literal
replay check. Under `--stats`, `opposites` counts only definite 0/1
differences. `first_opposite_ns` is absent when there were none. Ordinary
netlist and vector checks remain active and contribute to total failures.

## Reproduce the measurements

~~~sh
python3 tools/serial_study.py ./edgeweave
~~~

The [data](serial-study.csv) includes 165 horizon choices, a staggered
36-trial campaign and four all-phase probe sets. The scalar reference
checks 438 disturbed traces against the native simulator. The independent
[small-circuit tests](../tests/min_samples_oracle.py) enumerate integer
time subsets, including unknown levels, delayed transport, sliced probes
and deadline clipping.
