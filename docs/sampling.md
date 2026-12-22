# Extract CSV samples

Use sample with a [VCD or CSV trace](traces.md#vcd-input) to inspect
a smaller time interval, select columns, measure regular samples or
follow a clocked bus. The command reads one trace at a time. A dash
selects standard input.

If you need the state after simultaneous input drives but before
register commits, use [capture](capture.md) on the original netlist.
A settled CSV or VCD cannot recover that intermediate state.

~~~text
edgeweave sample TRACE [--signals a,b] [--from NS] [--until NS] [--relative]
                 [--every NS | --clock NAME [--edge rising|falling|change] [--before]]
                 [--when NAME] [--max-rows N] [--quiet] [--stats]
~~~

## Follow a processor

~~~sh
./edgeweave run examples/sum_cpu.ew --quiet --vcd cpu.vcd
./edgeweave sample cpu.vcd --from 175 --until 195 --clock tick --signals pc,a,b --before
~~~

~~~csv
time_ns,pc[2:0],a[7:0],b[7:0]
175,010,00010100,00000001
185,011,00010101,00000001
195,100,00010101,00000000
~~~

The first sample is just before the last addition. Omit --before to see
the state after the edge at the same timestamp.

~~~csv
time_ns,pc[2:0],a[7:0],b[7:0]
175,011,00010101,00000001
185,100,00010101,00000000
195,101,00010101,00000000
~~~

The default clock edge is rising. Rising and falling require direct
changes between known opposite levels. Use --edge change for any
transition, including x. Initialization is never an edge. An edge at
the first requested timestamp is included.

With --before, the sample is the settled trace level at the preceding
nanosecond. The row still carries the edge time. A trace cannot recover
internal settling phases at the same timestamp. A primary input driven
at the clock edge can be captured by a register even though the --before
row still shows its previous value.

## Select events

~~~sh
./edgeweave sample cpu.vcd --signals pc,a --from 175 --until 195 --relative
./edgeweave sample cpu.vcd --signals a --from 15 --until 175 --every 10
./edgeweave sample cpu.vcd --clock tick --signals pc,a --when halted
~~~

- With no clock or interval, output the initial selected values and
  subsequent changes. A selected time range starts with the values held
  at --from. A timestamp carrying only unselected changes is omitted.
- With --every, emit a row at --from and every positive interval thereafter,
  even when the selected levels are unchanged. The default start is 0.
- With --when, a sample is kept only when the named bit is 1. This uses
  the previous level for --before. In change mode the first enabled
  sample after a gap is included even when the values repeat.
- Both bounds are inclusive. A final level holds through an explicit
  --until. The default end is the last timestamp. Use --relative to
  subtract --from from each output timestamp.
- Default columns preserve the input order and packed bus grouping.
  An explicit --signals list sets the order and can select slices. A bare
  bus name combines adjacent bits into descending ranges. Gaps split
  the output into separate columns. A signal bit can only appear once.
- A sample result may have no rows, or its first row may occur after 0.
  For [trace comparison](traces.md), start with an unfiltered change
  sample and use --relative to create a trace beginning at zero.
- The default row limit is 1,000,000. Set --max-rows to a positive
  number to override it. Exceeding the limit returns 2. Discard partial
  output on any error. --stats reports the time window, selected fields,
  bit count and rows. --quiet suppresses CSV and retains the limits.
