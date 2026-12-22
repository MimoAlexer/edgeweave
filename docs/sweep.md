# Sweep timing parameters

Use sweep to vary specific delays without editing a netlist. For every
combination it runs the full event simulation, evaluates the checks and
reports each selected bit's activity. A [worked experiment](hazard-study.md)
uses this to find the timing combinations that make a flip-flop store a
short pulse.

~~~sh
./edgeweave sweep examples/mux_hazard.ew --delay mux=6:8 --signals mux,sampled --from 30 --min-pulse 8 --only-failures --stats
~~~

This command deliberately exits with status 1. The 6 ns and 7 ns delays
both pass a 7 ns pulse. The 8 ns delay filters it. The CSV omits the
successful case.

~~~csv
case,delay.mux,status,checks,failures,signal,first,last,changes,rises,falls,unknown_changes,low_samples,high_samples,x_samples,shortest_low_ns,shortest_high_ns,short_pulses
0,6,fail,2,0,mux,1,1,2,1,1,0,7,34,0,7,,1
0,6,fail,2,0,sampled,1,0,1,0,1,0,21,20,0,,,0
1,7,fail,2,0,mux,1,1,2,1,1,0,7,34,0,7,,1
1,7,fail,2,0,sampled,1,0,1,0,1,0,21,20,0,,,0
~~~

The **status** belongs to the whole case. Here, both assertions pass.
The mux violates the pulse limit, so both rows are marked fail.
The sampled register falls once and remains low. Its final low interval
has no closing edge and therefore no measurable pulse width.

## Choose what varies

- Supply at least one --delay NAME=START:STOP[:STEP] or --delay NAME=N.
  Values use integer nanoseconds. Both ends are eligible. A positive
  stride starts at START and stops before it would exceed STOP.
  For example, 1:6:2 produces 1, 3 and 5. The default stride is 1.
- Set a gate's propagation delay, a register's clock-to-Q delay, a ROM
  or RAM read delay, or change a periodic clock's waveform. Inputs
  and constants have no delay.
- A clock override such as `--delay tick=5` sets both low and high
  durations to 5 ns. Vary them separately with `tick.low` and
  `tick.high`. A whole-clock override overlaps either of these.
  `tick.first` sets the time of the first rise independently. Without
  that override, an explicit first rise stays fixed, and an implicit one
  follows the low duration. All three values must be positive.
  See [a sweep of sampling offsets](clocks.md#replay-a-missed-pulse).
- Select whole words or slices, including flattened internal names.
  Quote selectors containing brackets in a shell. Every bit of a
  selected slice gets the same delay. Disjoint slices may vary separately.
  Overlapping selections are an error.
- Repeating --delay generates the Cartesian product, with the rightmost
  range changing fastest. Case numbers start at zero. The default
  --max-cases is 65,536. The simulator checks the product before running.

~~~sh
./edgeweave sweep examples/mux_hazard.ew --delay old_path=0:12 --delay new_path=0:12 --delay mux=0:12 --delay tick=40:64 --signals mux,sampled,safe,guarded --from 30 --reject-x --stats > grid.csv
~~~

## Vary rising and falling delays independently

A plain --delay y=N sets both delays to N. Use y.rise or y.fall to
vary just one direction on a gate or memory read. Append the suffix
after a slice, for example 'result[3:2].fall=2:5'. Per-direction
overrides must be positive. On a zero-delay gate, supply both directions.
An axis for both directions overlaps any separate axis on the same bit.

~~~sh
./edgeweave sweep examples/buffer_order.ew --vectors examples/pulse_train.csv --delay second.rise=1:5 --delay second.fall=1:5 --signals ordered --from 20
~~~

The clock and DFF delays each have a single value. The delay mode of
a gate comes from its declaration and stays fixed throughout the sweep.

## Replay a case

For the preceding four ranges, case 11560 sets the falling path to
2 ns, the rising path to 9 ns, the output delay to 7 ns and the first
clock edge to 50 ns. Inspect this one combination directly.

~~~sh
./edgeweave run examples/mux_hazard.ew --delay old_path=0:12 --delay new_path=0:12 --delay mux=0:12 --delay tick=40:64 --case 11560 --signals tick,select,old_path,new_path,consensus,mux,safe,sampled,guarded --quiet --stats --vcd handoff.vcd
./edgeweave wave handoff.vcd --from 40 --until 61 --width 22
~~~

~~~console
40..61 ns    1 ns per column
            40        50        60
            |....:....|....:....|.
tick       |__________------------|
select     |----------------------|
old_path   |--____________________|
new_path   |_________-------------|
consensus  |----------------------|
mux        |---------_______------|
safe       |----------------------|
sampled    |----------____________|
guarded    |----------------------|
_ low   - high   x unknown   * mixed
~~~

The rising edge at 50 ns captures the dip that starts at 49 ns. The
consensus wire, normally hidden, is high throughout the window.
The original netlist has the same delays except for mux. Set just that
value to reproduce this case and compute its longest structural path.

~~~sh
./edgeweave run examples/mux_hazard.ew --delay mux=7 --signals mux,sampled,guarded
./edgeweave timing examples/mux_hazard.ew --delay mux=7 --signals mux --budget 16
~~~

Run, check, timing, margins, capture, switching and suite accept repeated --delay options. Specify
--case INDEX if the ranges describe multiple combinations. The index
is zero-based and depends on range order. Replay visits only that
case, so its only grid size limit is a 64-bit unsigned count. An
out-of-range index fails before any VCD is opened. Run with --stats
prints the selected index and resolved delays to standard error.

Keep the same --vectors, --image and --until when reproducing a run.
Reuse any initial input or state overrides and [flip schedule](spacing.md).
A suite applies the chosen configuration to all scenarios. On run
and check, --signals replaces the default probes in the listed order.
Unlike sweep, run keeps words packed in its CSV and VCD. To repeat
activity thresholds on a replay, pass the VCD to activity with the
same --from, --reject-x and --min-pulse options as the original sweep.
Run itself reports the individual assertion failures.

## Choose what to measure

The default selection is the probe list. Use --signals a,b to name
other signals, including unprobed internal wires. Words expand from
most to least significant bit. Each selected bit may appear only once.

- The window runs from --from (default zero) through the simulation end,
  inclusive. --until overrides the end as in run. Every case begins at
  time zero. Assertions still cover their original times, including
  those before --from.
- Use --vectors CSV or --image NAME=PATH as in run. Each case gets the
  same inputs and fresh memory contents. One input may use stdin.
- --reject-x fails a case if any selected bit is unknown in the window.
  --min-pulse NS fails a case for a complete, known pulse strictly
  shorter than the positive threshold. See [activity](traces.md) for
  the edge rules and sample counts.
- The CSV gives the case index, one column per delay, case status,
  assertion check and failure counts, then the activity fields.
  Counts for unknowns and short pulses are per bit. They do not
  increment the assertion failure count.
- --only-failures preserves the indices and all lanes of failed cases.
  --quiet suppresses the CSV. --stats writes aggregate counts to stderr.
  A quiet run reports zero emitted cases.
- --max-slots N limits distinct timestamps per case. On a simulation
  error, stderr identifies the case. Earlier rows can already have
  reached stdout. Discard incomplete output when the exit code is 2.

Exit code 0 means every case passed. Code 1 means at least one failed
an assertion or activity threshold. Code 2 signals a malformed command,
invalid circuit, I/O error or aborted simulation.
