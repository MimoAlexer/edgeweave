# Check a word at the transfer edge

The [transaction example](../examples/transaction.ew) sends one
two-bit word. The request toggles at 3 ns and reaches arrived after
2 ns. At 5 ns the data becomes valid just as the clock rises. The
receiver compares arrived with its previous value and enables the
word register when they differ.

~~~sh
./edgeweave run examples/transaction.ew --stats
./edgeweave capture examples/transaction.ew --register word --only-hidden
~~~

~~~csv
time_ns,@phase,arrived,prev,take,payload[1:0],word[1:0]
5,prior,0,0,0,xx,00
5,sample,1,0,1,10,00
5,settled,1,1,0,10,10
~~~

Only the middle row shows take high. At that instant, payload is 10
and the previous word is 00. Then prev updates, take drops, and word
becomes 10. A check on the final value of take alone would miss this
transaction. The [capture command](capture.md) shows the three rows.
The following rules test the middle row directly.

~~~ew
sample_known word payload when take
sampled word[1] word 00 when take
sampled word payload 1? when take
sampled word payload xx when prev
~~~

The first three rules each run once at 5 ns. The last runs twice,
at 15 and 25 ns, while the word register is disabled. The settled
window and the point check in the design bring the total to seven.

## Try two faults

Change `at 5 payload 10` to `at 5 payload 1x` in a copy of the design.
The pattern 1? still matches but the known check reports a failure at
5 ns. One of seven checks fails.

To move the request without editing the design, increase its buffer
delay from 2 to 3 ns.

~~~sh
./edgeweave run examples/transaction.ew --delay arrived=3 --quiet --stats
~~~

Expect exit 1 with four failures out of six checks. At 5 ns the word
is still 00. At 6 ns the request reaches the register after the data
has expired, and take remains high until the following edge. At 15 ns
the enabled register sees xx, which fails both the known check and
the required high bit. Only the final edge now sees prev high.

This example uses the simulator's ordering of events at a timestamp.
Timing requirements on a physical receiver are separate. Use
[margins](margins.md) to inspect observed setup and hold gaps.

## The same settled trace can hide different transfers

~~~sh
./edgeweave sweep examples/transaction.ew --delay tick.first=4:6 --delay arrived=1:3 --signals take --from 3
~~~

Expect eight failing cases out of nine. Three cases have take low at
every settled instant from 3 through 25 ns, with zero changes. Only
one of the three passes.

| Case | Register edge | Buffer delay | Payload at transfer | Result |
| --- | --- | --- | --- | --- |
| 0 | 4 ns | 1 ns | xx | fail |
| 4 | 5 ns | 2 ns | 10 | pass |
| 8 | 6 ns | 3 ns | xx | fail |

In all three, the request arrives exactly on the register edge.
Inspect the late transfer with the command below. It exits with 1,
and prints the snapshots before, at and after that edge.

~~~sh
./edgeweave capture examples/transaction.ew --register word --only-hidden --delay tick.first=4:6 --delay arrived=1:3 --case 8
~~~

## Rule syntax

~~~text
sampled REGISTER TARGET PATTERN [when GUARD]
sample_known REGISTER TARGET [when GUARD]
~~~

- REGISTER selects a DFF output, word, slice or bit. One rule examines
  a whole word once per active edge, regardless of its width. Its
  register supplies the clock and polarity. A RAM read port cannot
  serve as the register. To check RAM data select a register that
  captures the data and use the port as TARGET.
- TARGET may be any signal or slice. The pattern uses one digit per
  bit, most significant first. A question mark accepts any value,
  including x. An x requires x. The known form requires all bits to
  be 0 or 1.
- The rule sees the newly driven inputs, arriving timed events and
  settled zero-delay paths, before any register commits that edge's
  sample. The initial state and transitions through x never count as
  clock edges. Reset and enable do not mask a rule automatically.
- The optional one-bit guard reads the same snapshot. A 0 skips
  the check. A 1 evaluates the target. An x is one failure even if
  the target matches. If a rule produces no checks by the inclusive
  horizon, it reports one failure. An unknown guard already counted
  as a check so it does not produce a second failure.
- Put rules at the top level. Internal module signals can be addressed
  by their expanded names. Rules neither set the horizon nor add slots.
  Use `until`, a finite window or a vector file with periodic clocks.
- `check` validates rule syntax and signal bindings. The simulation
  commands `run`, `capture`, `margins`, `suite` and `sweep` all
  evaluate the rules. Each scenario starts with independent counters.
  Filtering a report never changes what the rules inspect.
- For a zero-delay design with one periodic clock and no other
  stimulus, [verify](verify.md) searches all reachable transitions
  for a failing sample. It measures rule coverage across the explored
  graph. An ordinary simulation requires coverage in that one run.
  [Generate a single passing run](cover.md) with verify --cover.
