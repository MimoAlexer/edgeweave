# When a one-nanosecond shift saves a count

A [seven-bit counter](../examples/phase7.ew) normally repairs any
single storage error on the next rise. What if two bits flip at
different times? Keep the gap at 2 ns and move both errors by 1 ns.

~~~sh
./edgeweave run examples/phase7.ew --flip '12:q[4]' --flip '14:q[5]' --vectors examples/spacing12.csv --until 27 --vcd early.vcd
./edgeweave run examples/phase7.ew --flip '13:q[4]' --flip '15:q[5]' --vectors examples/spacing13.csv --until 27 --vcd late.vcd
~~~

At 25 ns the error indicator, called the syndrome, is zero in both
runs. The early pair leaves the count at 2, one behind the correct 3.
That difference persists through wraparound.

![Error timing and successful corrections](spacing-study.svg)

## Inspect the 15 ns edge

The low four bits of `q` hold the count and the next three are check
bits. The decoder interprets each nonzero syndrome as the position
of a single error. The two flipped bits in this experiment are both
check bits. The data bits never receive a direct injection.

| Flips | What happens at 15 ns | Result at 25 ns |
| --- | --- | --- |
| 12 and 14 ns | The two errors look like one error in data bit 0. The decoder reads 0 instead of 1, then increments to 1. | Count 2, syndrome 000 |
| 13 and 15 ns | The decoder sees one flipped check bit and retains count 1. It increments to 2, then the new error flips a check bit in that word. | Count 3, syndrome 000 |

~~~sh
./edgeweave capture examples/phase7.ew --register q --signals q,phase,syndrome,next --flip '13:q[4]' --flip '15:q[5]' --from 15 --until 15
~~~

~~~csv
time_ns,@phase,q[6:0],phase[3:0],syndrome[2:0],next[6:0]
15,prior,0100001,0001,001,1010010
15,sample,0100001,0001,001,1010010
15,settled,1110010,0010,010,1100011
~~~

At this edge the clean next word `1010010` becomes `1110010` after
the new flip of bit 5. The decoder still reads 2.

## Try a timed flip

`--flip NS:MASK` selects every 1 in a nonempty binary mask that spans
the full packed storage word. `--flip NS:BIT[+BIT...]` names individual
physical bits. Get those labels with `check FILE --storage`. Quote
bracketed names in shells. The following commands are equivalent.

~~~sh
./edgeweave run examples/phase7.ew --flip '12:q[4]+q[5]' --until 25
./edgeweave run examples/phase7.ew --flip 12:0110000 --until 25
~~~

- Repeat the option to schedule more errors. Unsorted times and
  disjoint masks at the same time are allowed. Selecting a bit twice
  at one time, giving a zero mask, or naming a signal other than a
  storage bit returns status 2. A RAM label identifies a cell, for
  example `--flip 8:bank@2` on [scan4](../examples/scan4.ew).
- The simulator processes existing arrivals and input drives first.
  All capturing registers sample together. Flips invert the **new
  internal sample** before the resulting Q update. An enabled write,
  hold or synchronous reset therefore happens before the flip.
  A bit that did not capture inverts its previous sample. At time zero
  there is no capture. A flip of x leaves x.
- An event at 15 ns can be either a new injection or a previously
  scheduled arrival. An arrival is visible during sampling. A new
  injection happens after sampling. The [capture report](capture.md)
  can distinguish these phases. Sampled rules see the precommit values.
  Point and window checks see the settled values.
- An internal change on a register with latency L becomes visible
  L nanoseconds later. Only the final sample from a timestamp schedules
  an update. Already scheduled transport writes keep their order.
  `--state` sets the initial sample and visible value before time
  starts, so a time-zero flip and a changed initial state can produce
  different traces with delayed registers.
- Use the option with `run`, `check`, `capture`, `switching`, `margins`,
  `suite` or `sweep`. A suite or delay sweep applies the schedule to
  every case. Each flip creates an event slot, including between clock
  edges. An explicit end time earlier than the last flip is an error.
  When the end time can be inferred it includes the last flip. Allow
  enough extra time to observe delayed outputs.
- `run --stats` includes the number of targeted bits as `flips` and
  the subset whose new samples were unknown as `unknown_flips`. A
  valid schedule does not itself fail an expectation. Use a vector file
  or a check in the design to specify what must hold after the error.

For comparison, [basin analysis](upsets.md) starts on a recurrent
cycle, tests all phases and follows a single simultaneous disturbance
to its eventual outcome.

## All pairs and all offsets

The clock period is 10 ns. Write r for the time of the first flip
relative to the last rising edge (0 to 9 ns), and d for the gap
(0 to 10 ns). Count a flip exactly on an edge as occurring after
capture. With zero delay a correction happens between the two flips
exactly when **r + d ≥ 10**. At a fixed d this holds for d of the
ten offsets.

The study covers all 21 unordered pairs of distinct bits with the
lower index first, all 16 starting counts, ten offsets and eleven
gaps. Every cell in the [table](spacing-study.csv) contains 336 trials
which agree. There are 336d recoveries per 3,360 schedules at gap d.
These are counts over a uniform integer grid. They do not estimate
physical failure rates or metastability.

## Add output latency

~~~sh
./edgeweave run examples/phase7.ew --flip '12:q[4]' --flip '14:q[5]' --delay q=1 --until 27
./edgeweave run examples/phase7.ew --flip '12:q[4]' --flip '14:q[5]' --delay q=2 --until 27
~~~

With 1 ns latency, the second inversion arrives at 15 ns in time to
affect capture. With 2 ns latency that arrival moves to 16 ns. The
old update still makes the decoded count temporarily read 0, then
the correct count of 2 arrives at 17 ns. The [delay table](spacing-delay.csv)
checks both parity flips at a 2 ns gap across all ten offsets and
latencies from 0 through 10 ns. These are digital transport-model
results. They make no assumption about analog setup or hold behavior.

For a sweep with one new error per run, [compare an alarm against
the decoded count](campaign.md) with the native `campaign` command.

## Reproduction

~~~sh
python3 tools/spacing_study.py ./edgeweave
~~~

The driver uses 21 uninterrupted event simulations, one per bit pair.
It waits for each requested starting count between trials and checks
that the count was reached. An independent Python model decodes by
nearest codeword and maintains a separate delayed output queue. It
compares every emitted word and verifies each final state. A further
110 short runs check the delay boundaries. Add `--write` to regenerate
the two tables, diagram and vector files.
