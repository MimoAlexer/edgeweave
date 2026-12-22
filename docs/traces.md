# Comparing sampled traces

~~~sh
./edgeweave run examples/hazard.ew > observed.csv
./edgeweave compare examples/hazard_ideal.csv observed.csv --until 20 --stats
~~~

The example returns status 1 with one difference on y. The simulator samples
the final settled value at each integer nanosecond. Bounds in the report
are inclusive, so the interval 5 through 7 contains three sample times.
At time 8 the values agree again.

~~~csv
signal,start_ns,end_ns,expected,actual
y,5,7,1,0
~~~

## Selecting signals and time

~~~text
edgeweave compare EXPECTED ACTUAL [--signals a,b] [--from NS] [--until NS]
                  [--quiet] [--stats]
~~~

- The default compares every signal by name. The two files must have the
  same set of signals. Column order may differ.
- Use --signals to choose a comma-separated list present in both files. In
  this mode other columns may differ between files.
- The window begins at 0 by default and ends at the later of the two final
  timestamps. A shorter trace holds its last level. The --until option can
  extend both traces. An empty window is an error.
- An x matches only x. A change in either member of an unequal pair opens
  a new interval. Extra samples with unchanged values do not split an interval.
- Output streams as intervals close. Ties follow the selected signal order,
  which defaults to the expected file's header. With --quiet the exit status
  still reports a mismatch. The --stats flag writes a summary to stderr.

For example, to require only the filtered output to match from 4 ns onward,
use the following command.

~~~sh
./edgeweave compare examples/hazard_ideal.csv observed.csv --signals stable --from 4 --quiet
~~~

## Terminal waveforms

Inspect a CSV trace or VCD file without installing a viewer.

~~~sh
./edgeweave run examples/pulse.ew --vcd pulse.vcd --quiet
./edgeweave wave pulse.vcd --width 10 --stats
./edgeweave wave pulse.vcd --signals request,filtered --from 4 --until 16
~~~

The first display covers 35 integer samples in nine columns. It marks
each four-nanosecond interval that saw more than one value with *.
A pulse can be shorter than a column and still leave a mark.

~~~console
0..34 ns    4 ns per column
           0
           |....:...
request   |_***_-*__|
filtered  |*__*_*-__|
sampled   |___--__-_|
_ low   - high   x unknown   * mixed
~~~

~~~text
edgeweave wave TRACE [--signals a,b] [--from NS] [--until NS]
               [--width N] [--quiet] [--stats]
~~~

- Each row represents one bit. The signal selection and inclusive bounds
  follow the comparison rules above. A dash reads a trace from stdin.
- Width is the maximum number of data columns, excluding row names. It
  defaults to 80 and must be from 2 through 512. Each column represents
  the smallest power of two nanoseconds that fits the window. The final
  column can be shorter. The first one begins at --from.
- The time ruler labels absolute nanoseconds. Each mixed cell means that
  at least two distinct settled levels occurred within that column. Zoom
  in with --from and --until to locate individual transitions.
- The display accepts up to 4,194,304 cells at the requested width.
  Select fewer lanes for very large buses. --stats counts the displayed
  columns and mixed cells. --quiet suppresses the diagram.

## VCD input

The [sampling](sampling.md), wave, comparison and activity commands read both CSV and Value Change Dump
traces. The first non-whitespace character determines the format. A dollar
sign starts a VCD header. File extensions have no effect. One input can be
a dash for standard input.

~~~sh
./edgeweave run examples/sum_cpu.ew --vcd cpu.vcd > cpu.csv
./edgeweave compare cpu.csv cpu.vcd --stats
./edgeweave activity cpu.vcd --signals halted --from 2 --reject-x
~~~

The two representations match on all 29 probed bits. After startup the
halted signal stays low for 195 samples and high for 19 samples. The VCD
writer preserves the exact horizon with a final timestamp, even when no
signal changes there. When a CSV trace ends earlier, supply --until for
the same activity measurement.

### Accepted VCD subset

- A timescale is required. Values 1, 10 and 100 are accepted with
  s, ms, us, ns, ps and fs. Each timestamp must convert exactly to a
  nonnegative integer nanosecond within the unsigned 64-bit range.
- The reader recognizes wire, reg, logic, integer and bit declarations,
  with widths of 1 through 65,536. An explicit descending range must
  agree with the width. A vector with no range starts at bit zero.
  Multiple names may share one identifier code when their widths agree.
- A single outer scope is optional and omitted from signal names.
  Nested scopes use double underscores, so top, unit and flag become
  unit__flag. Names follow the [netlist identifier rules](language.md).
  Duplicate lanes and multiple outer scopes are rejected.
- Supported changes are scalar 0, 1, x or X and binary vectors with
  a b or B prefix. A shortened vector is extended on the left with x
  for an unknown leading digit and 0 otherwise. High impedance, real
  values and escaped references are outside this format.
- Undriven initial bits are x. The input must contain at least one
  value change. Timestamps may repeat. The final change to each bit at
  a given time wins. Timestamps without changes preserve the duration.
- Date, version and comment blocks are skipped. A dumpvars block is
  optional at time zero. Dumpall blocks are accepted. Dump on/off
  directives are unsupported. Traces are limited to 2,000,000 lanes.

## CSV input

A CSV trace has the time_ns header and one or more distinct signal names, a
complete initial row at time 0 and strictly increasing integer timestamps.
Every remaining cell must contain one digit per bit (0, 1 or x). A packed
word uses a header such as q[7:0] and exactly eight digits per cell. A
selected lane uses a header such as q[3]. Trace tools expand words into
named bits before comparison. A packed column and separate columns for
each of its bits can compare equal. Use --signals q for all available
lanes from high to low or --signals 'q[3:1]' to select a range. Quote
brackets to avoid shell filename expansion. The CSV syntax accepts full-field
quotes, surrounding horizontal whitespace, blank and comment lines, CRLF
and a leading UTF-8 byte order mark. Either path may be a dash for stdin.
A [vector file](vectors.md) may skip actions, while a trace has full rows.

The comparator stores the current state and one lookahead row per input. It
visits the union of the two event schedules and skips gaps without iterating
over time. All input rows are validated, even beyond a clipped end. A late
input or output error returns status 2. Discard any partially streamed output
on this status. A valid comparison returns status 0 for equality and 1 for
at least one differing interval.

## Activity and pulse-width checks

~~~sh
./edgeweave run examples/hazard.ew > observed.csv
./edgeweave activity observed.csv --signals y,stable --until 20
./edgeweave activity observed.csv --from 4 --until 20 --reject-x --min-pulse 3
~~~

The first report contains these data rows.

~~~csv
signal,first,last,changes,rises,falls,unknown_changes,low_samples,high_samples,x_samples,shortest_low_ns,shortest_high_ns,short_pulses
y,1,1,2,1,1,0,3,18,0,3,,0
stable,x,1,1,0,0,1,0,17,4,,,0
~~~

The second command that analyzes the trace starts after the buffer's initial
settling time. It passes because the shortest measured pulse is exactly 3 ns.
Raise the minimum to 4 to get status 1 with a diagnostic at 5 ns.

~~~text
edgeweave activity TRACE [--signals a,b] [--from NS] [--until NS]
                   [--reject-x] [--min-pulse NS] [--quiet] [--stats]
~~~

The signal list and time window follow the comparison rules above. The
default end is the last recorded row. If the original run ended later, pass
--until to include the quiet tail.

- Each integer nanosecond counts once, including both ends. A window from
  0 through 20 therefore contains 21 samples. Level counts sum to the window
  size even for the full 64-bit range.
- Changes are transitions between adjacent samples in the selected window.
  Rises count 0 to 1, falls count 1 to 0 and unknown_changes covers any
  change involving x.
- A complete pulse is a constant known level with a known opposite level
  immediately before and after it inside the window. A pulse bounded by x
  or clipped by a window edge has no proven width. An empty shortest-width
  field means there were no complete pulses for that level.
- A positive --min-pulse threshold flags every complete pulse strictly below
  it. Without a threshold short_pulses is zero. Use --reject-x to fail on
  any selected unknown. A failed check returns 1 and prints up to 20
  diagnostics. Use --quiet to suppress the CSV and --stats for summary counts.
