# Reusable test vectors

Keep a design in one file and reuse it across many experiments. A vector file
adds drives and expected values to a run. It never declares new signals.

~~~sh
./edgeweave check examples/shift.ew --vectors examples/hold.csv
./edgeweave run examples/shift.ew --vectors examples/hold.csv --stats
./edgeweave run examples/shift.ew --vectors examples/unknown.csv --vcd unknown.vcd
~~~

The first command validates the design and the vector file without simulating.
The second checks the hold input on a positive clock edge. The third shifts an
unknown bit into the register and follows it to the most significant position.

For a zero-delay combinational design, [generate a complete table](truth.md)
with the truth command. Its CSV is a vector file, including the time_ns
column and explicit drive and expectation prefixes.

## Format

~~~csv
time_ns,serial,hold,q3,q2,q1,q0
0,0,0,0,0,0,0
2,1,,0,0,0,1
6,0,,0,0,1,0
10,1,,0,1,0,1
14,1,,1,0,1,1
18,0,1,1,0,1,1
22,,0,0,1,1,0
~~~

The first column is always time_ns. Follow it with at least one action column.

| Header | Meaning |
| --- | --- |
| serial | Drive a primary input named serial |
| q0 | Check a gate, register or periodic clock named q0 |
| drive.serial | Explicitly drive serial, which must be a primary input |
| expect.serial | Check serial after the time slot settles, even though it is an input |

Each data row has exactly as many fields as the header. Use 0, 1 or x for
scalar values. A word needs the exact number of bits, including leading
zeros. Use a bare bus name for all lanes or select a range such as q[3:1].
Fields for the same role must not overlap. The [ALU vectors](../examples/alu.csv)
include several word examples. An
empty field skips that drive or check. It leaves an input at its previous
level. An x check requires an actual unknown. Every data row needs at least
one action. At least one data row is required.

Fields can be quoted as a whole, with no embedded quotes, commas or newlines.
Surrounding horizontal whitespace, blank lines, lines starting with #, an
initial UTF-8 byte order mark, and CRLF line endings are accepted. Time fields
use the same integer format as the netlist. A single dash can replace either
input path to read that stream from stdin.

Rows may be out of time order. At one timestamp, disjoint actions may occupy
different rows. A signal can be driven and checked at the same time. Repeating
a drive or a check at that time is an error, including conflicts with inline
at or expect lines. A header cannot repeat a signal in the same role.

## Horizons and failures

An explicit --until takes precedence over the netlist's until. With vectors
and neither end set, Edgeweave runs through the latest drive or expectation
in either file, even if the circuit contains periodic clocks. Specify a later
end to observe trailing delays. Expectations beyond the chosen end are an
error. Failed checks report the original file and physical line, even when
rows are out of order. A failed check returns status 1 and leaves a complete
VCD for debugging.

## Replaying a trace

~~~sh
./edgeweave run examples/shift.ew --vectors examples/hold.csv > saved.csv
./edgeweave run examples/shift.ew --vectors saved.csv --quiet --stats
~~~

Use a design without competing inline actions. Probe every input that varies
and every output you want checked. Otherwise a needed input transition might
be missing. A replay checks the recorded timestamps only. It cannot detect
an extra transition between rows. For exact regression testing, compare the
whole replayed CSV against the original with [compare](traces.md). A quiet tail after the last change
has no CSV row, so preserve the horizon separately when it matters.

## Check an independent schedule

~~~sh
./edgeweave run examples/serial6.ew --observe examples/serial6_plan.csv --stats
~~~

A [passive schedule](serial.md#replaying-independent-checks) contains
strictly increasing times and complete `expect.NAME` columns. It can
accompany `--vectors` and inline checks, even on the same bits and times.
It neither drives inputs nor extends the run. A header by itself represents
an empty schedule. A regular vector file still needs a data row.

## Run a suite

Use a single design with several vector files and get a CSV summary.
This command compiles the shift register once, then checks both scenarios
with independent simulation state.

~~~sh
./edgeweave suite examples/shift.ew examples/hold.csv examples/unknown.csv --jobs 2 --stats
~~~

~~~csv
index,scenario,status,until_ns,slots,gate_evals,captures,ram_samples,triggers,checks,failures
1,examples/hold.csv,pass,30,16,41,32,0,0,36,0
2,examples/unknown.csv,pass,18,10,26,20,0,0,20,0
~~~

The first scenario checks nine four-bit samples. The next checks five.
Their different input schedules produce separate horizons. The second
scenario starts with the register's declared state even if it runs after
the first one on the same worker.

~~~text
edgeweave suite FILE VECTORS.csv [MORE.csv ...]
                [--jobs N] [--until NS] [--max-slots N] [--quiet] [--stats]
~~~

- Results and error messages appear in argument order, starting at index 1.
  The same path may appear more than once. One input can be a dash for
  standard input. Put -- before any vector paths beginning with a dash.
- The default is one worker. Set --jobs from 1 to 32 to process independent
  scenarios concurrently. Each active scenario needs its own event queues,
  register values and vector data. Large circuits may benefit from fewer workers.
- Each scenario uses normal run semantics with the original netlist's
  drives and checks. The --until and --max-slots limits apply separately
  to each scenario. A malformed vector file or runtime error leaves later
  scenarios unaffected.
- A pass meets all expectations. A fail means at least one expectation was
  missed. An error means the scenario could not complete. Its eight
  numeric result fields are empty. A malformed common design stops the
  entire suite before any scenarios are run.
- With --quiet the summary CSV is suppressed. With --stats, stderr reports
  scenario counts and total checks and failures from completed runs.
  Exit status is 2 for any error, 1 for any failed check without errors,
  and 0 when all scenarios pass.
- For a waveform, rerun the relevant file with run, --vectors and --vcd.
  Include any horizon or slot limit used in the suite.
