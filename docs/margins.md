# Measure setup and hold gaps

A flip-flop samples its input before the simulator commits any new
zero-delay register outputs. A waveform shows the state after those
outputs settle. A signal can change twice at the same timestamp.
The margins command observes both phases and checks each data or
control pin against timing thresholds you choose.

## Why the flag captures a 1

~~~sh
./edgeweave run examples/margins.ew --signals tick,d,launch,skew,flag | ./edgeweave wave - --from 0 --until 14 --width 15
~~~

~~~console
0..14 ns    1 ns per column
         0         10
         |....:....|....
tick    |______------___|
d       |______---------|
launch  |______---------|
skew    |_______________|
flag    |______---------|
_ low   - high   x unknown   * mixed
~~~

In the [circuit](../examples/margins.ew), skew is the XOR of d and
launch. The waveform shows skew low throughout this window. At 6 ns,
flag nevertheless captures a 1.

| Phase at 6 ns | d | launch | skew | flag |
| --- | ---: | ---: | ---: | ---: |
| Before the input drive | 0 | 0 | 0 | 0 |
| After the drive, at sampling | 1 | 0 | 1 | 0 |
| After register updates | 1 | 1 | 0 | 1 |

The first change to skew gives a setup gap of zero. The second gives
a hold gap of zero. Both occur at 6 ns in this discrete digital model.
There is no analog pulse width implied by the order of these phases.

Run the [capture command](capture.md) to inspect these phases directly.

~~~sh
./edgeweave capture examples/margins.ew --register flag --signals d,launch,skew,flag --only-hidden
~~~

## Compare paths

~~~sh
./edgeweave margins examples/margins.ew --signals direct,guarded,early --setup 3 --hold 4 --until 58 --stats
~~~

This command intentionally returns 1. The direct and early paths fail
different checks. The guarded path passes.

~~~csv
register,clock,edge,pin,signal,samples,unknown_samples,setup_min_ns,setup_edge_ns,setup_change_ns,setup_violations,setup_incomplete,hold_min_ns,hold_edge_ns,hold_change_ns,hold_violations,hold_incomplete,status
direct,tick,rising,D,launch,5,0,12,18,6,0,0,0,6,6,4,0,fail
guarded,tick,rising,D,queued,5,0,8,18,10,0,0,4,6,10,0,0,pass
early,tick,falling,D,queued,4,0,2,12,10,4,0,10,12,22,0,0,fail
~~~

- Direct samples the output of a zero-delay register on the same
  rising edge. That output changes immediately after four captures.
- Guarded samples a register whose output changes 4 ns after launch.
  That gives exactly the requested 4 ns hold and 8 ns before the
  next rising edge.
- Early samples that same register on the falling edge, only 2 ns
  after the delayed output arrives. Each of its four setup checks fails.

To run only the successful case, select guarded. To see incomplete
checks, omit --until 58. The design ends at 56 ns, only 2 ns after
the final rising edge. The checker keeps that uncertainty separate
from any observed violations.

## Rules and options

~~~text
edgeweave margins FILE [--signals q1,q2] [--setup NS] [--hold NS]
                  [--reject-x] [--allow-incomplete] [--only-failures]
                  [--vectors CSV] [--until NS] [--delay ...] [--case INDEX]
                  [--max-slots N] [--quiet] [--stats]
~~~

Select DFF outputs by name or slice. The default covers all named DFFs,
including those inside modules. RAM cells are excluded. Rows follow
selection order, most significant bit first, then D, EN and RESET when
present. Every connected pin is checked on every active edge, even if
the register is disabled or reset. A pin with no captures fails.

- Setup is the time from the last observed pin change to sampling.
  Drives and scheduled arrivals on the edge itself give zero setup.
- Hold is the time from sampling to the next observed pin change.
  A zero-delay register commit on the edge itself gives zero hold.
- The two thresholds default to zero. Gaps strictly smaller than the
  requested value fail. A change exactly at the threshold passes.
  Overlapping windows count each capture once per check.
- Level changes involving x count as transitions. The unknown_samples
  column counts x at sampling. Use --reject-x to fail such a pin.
- Initial values at time zero establish a baseline. A gap with no
  observed change on that side does not supply a measured minimum.
  If the time available before or after the edge is shorter than the
  threshold, the check is incomplete. Such checks fail by default.
  Use --allow-incomplete to count them without failing. A measured
  violation takes precedence over a truncated window.
- Each minimum includes the clock time and pin-change time responsible.
  Equal minima keep the earliest edge. Empty minimum fields mean no
  bounding transition was observed. The report still counts captures.
- Use --only-failures to filter pin rows, --quiet to skip the CSV and
  --stats to see aggregate counts. Ordinary netlist and vector assertions
  run independently and can fail the command even if every pin passes.
- The command accepts the same vectors, memory images, end time, slot
  limit and [delay overrides](sweep.md#replay-a-case) as run.

A clean result describes this stimulus, these thresholds and the modeled
delays. It does not establish timing closure, predict metastability or
change what the digital flip-flop captures.
