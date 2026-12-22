# Find inputs that expose a stuck wire

A stuck-at fault forces one wire to 0 or 1 at every point that reads it.
Edgeweave tests one fault at a time. A vector detects the fault if at least
one observed output bit changes from 0 to 1 or from 1 to 0. A change to or
from x alone is inconclusive.

## Test a three-way vote

[The voter](../examples/majority.ew) computes (a AND b) OR (a AND c) OR
(b AND c). Inspect the first AND gate and the final output.

~~~sh
./edgeweave faults examples/majority.ew --sites ab,vote --stats
~~~

~~~csv
site,stuck_at,detecting_cases,first_case
ab,0,1,6
ab,1,4,0
vote,0,4,3
vote,1,4,0
~~~

Case 6 means a=1, b=1, c=0. The vote should be 1. If ab is stuck at
0, neither remaining AND gate can vote for 1. This is the one input
triple that exposes the fault. With c=1 and the same a and b, the
other two terms hide the error.

The next command tests the two fault polarities of every named wire
in this circuit. It writes ordinary vectors with expected values from
the working circuit. A second invocation replays them on the event engine.

~~~sh
./edgeweave faults examples/majority.ew --compact --stats > vote-tests.csv
./edgeweave run examples/majority.ew --vectors vote-tests.csv --quiet --stats
~~~

~~~csv
time_ns,drive.a,drive.b,drive.c,expect.vote
1,0,0,1,0
2,0,1,0,0
3,0,1,1,1
5,1,0,1,1
6,1,1,0,1
~~~

All 16 faults detectable across eight assignments remain detectable with
these five tests. The times preserve original assignment numbers, so the
gaps are intentional. They have no timing significance in a zero-delay design.

## Grade an existing vector file

The same four additions behave differently depending on which bits a
test actually checks. In [ripple_sparse.csv](../examples/ripple_sparse.csv),
the first two rows check just the final carry. The last two check just the
low eight bits. The blank cells are intentional.

~~~csv
time_ns,left,right,result[8],result[7:0]
0,00000000,00000000,0,
767,00000010,11111111,1,
21845,01010101,01010101,,10101010
43435,10101001,10101011,,01010100
~~~

~~~sh
./edgeweave faults examples/ripple8.ew --vectors examples/ripple_sparse.csv --stats --quiet
./edgeweave faults examples/ripple8.ew --vectors examples/ripple_sparse.csv --signals result --stats --quiet
./edgeweave faults examples/ripple8.ew --vectors examples/ripple_sparse.csv --signals 'result[8]' --stats --quiet
~~~

| What the four additions check | Faults detected out of 188 |
| --- | ---: |
| Only the nonblank expectations | 167 |
| Every result bit every time | 185 |
| Only the final carry every time | 40 |

A four-test set designed around the full result cannot expose all 97
faults detectable with the carry alone. The [minimum for that narrower
observation](fault-study.md) is 17 specially chosen additions.

To inspect individual wires, use the same syntax as the exhaustive report.

~~~sh
./edgeweave faults examples/ripple8.ew --vectors examples/ripple_sparse.csv --sites 'result[8],result[0]'
~~~

~~~csv
site,stuck_at,detecting_times,first_time_ns
result[8],0,1,767
result[8],1,1,0
result[0],0,0,
result[0],1,2,21845
~~~

The report counts distinct timestamps and preserves the first detecting
time in nanoseconds. This is useful even when a circuit has too many
inputs for a complete truth table.

### Rules for vector coverage

- Use the same [CSV grammar](vectors.md) as run. One file may be standard
  input. Use a zero-delay combinational design without embedded drives
  or checks. All vector times must fit a declared until.
- Drives take effect before expectations. Rows are sorted and disjoint
  actions at the same time merge into one case. Blanks on inputs retain
  the last value, initially the value in the netlist.
- With any nonblank expectation in the file, only bits explicitly checked
  at each time are observed. A drive-only time then counts as a case but
  exposes no faults. If the entire file contains only drives, the default
  non-input probes are observed at every timestamp.
- An explicit --signals overrides both observation defaults. All supplied
  expectations are still checked against the fault-free circuit, including
  unselected wires. The first mismatch returns 1 with its file line, time
  and bit. No coverage report is emitted for inconsistent test data.
- Use --vectors separately from --inputs and --ternary. Vector values
  can include x. The limit --max-cases now applies to distinct timestamps.
- With --compact or --minimum the retained rows keep their original times. Every primary
  input is written in full, so deleting a previous drive cannot change a
  later test. Sparse expectation columns retain their order and blanks.
  A column left blank throughout adds no gates to the evaluated circuit.
  When --signals defines the observations, each retained row checks all
  selected outputs.

~~~sh
./edgeweave faults examples/ripple8.ew --vectors examples/ripple_sparse.csv --compact > kept.csv
./edgeweave run examples/ripple8.ew --vectors kept.csv --quiet --stats
./edgeweave faults examples/ripple8.ew --vectors kept.csv --quiet --stats
~~~

## Select the experiment

| Option | Effect |
| --- | --- |
| --vectors CSV | Grade a supplied file. Supersedes exhaustive assignment generation. |
| --inputs a,b | Vary just these input columns in order. Other primary input bits retain their initial values. All primary inputs vary by default. |
| --signals y,z | Observe only these columns. The default uses probes other than primary inputs. Explicit observations can include inputs. |
| --sites a,z | Inject one fault at a time on these bits. The default includes all named input and gate lanes, including module internals and disconnected wires. Constants require explicit selection. Internal arithmetic helpers have no public names. |
| --ternary | Include x in the assignments. The usual binary mode still respects x in a fixed input or constant. |
| --only-undetected | List just the sites and polarities with no detecting assignment in this run. |
| --fail-on-undetected | Return status 1 if any requested fault has no witness. Otherwise an undetected fault is an ordinary result. |
| --minimum | Prove a smallest covering vector set. Choose one of --minimum, --compact and --only-undetected. |
| --compact | Emit a covering vector set in place of the per-fault report. Incompatible with --only-undetected. |
| --max-cases N | Bound input assignments. Defaults to 65,536. |
| --max-work N | Bound deterministic analysis work. Defaults to 200,000,000 units. |
| --quiet, --stats | Suppress CSV or report totals on standard error. |

Use a zero-delay combinational design. [Module files](modules.md#separate-module-files)
and [memory images](memory.md#load-a-memory-image) are supported. An exhaustive report
ignores timed stimuli. To generate a replay suite, use a design without
timed drives or checks. An explicit until must cover the last selected case.
If nothing is detectable, either selection mode emits only the header and a diagnostic.
There are then no vectors to replay.

Bus names and slices work on all three selection lists. Each list must
be free of overlapping bits. The site order follows the selected columns
or declaration order, with each bus expanded most significant bit first.
The fault report prints stuck-at-0 before stuck-at-1. A missing first case
is an empty field. The [truth table](truth.md) numbers assignments starting
at zero with the rightmost variable bit changing fastest.

A named connection has one fault site per bit. Tied pins receive the same
forced value. Explicit copies such as BUF and CAT outputs are separate sites.
The model covers permanent single faults on named digital signals. It omits
individual fanout branches, transient errors, timing failures and simultaneous
faults. Reaching full coverage here is specific to that model and observation set.

## Prove a minimum

Use --minimum when every retained test has a cost. The result covers
all detectable faults with the fewest rows in the selected assignment
space or supplied CSV file. There may be several equally small covers.
Edgeweave makes the same choice on repeated runs.

~~~sh
./edgeweave faults examples/ripple8.ew --signals 'result[8:1]' --compact --stats > quick.csv
./edgeweave faults examples/ripple8.ew --signals 'result[8:1]' --minimum --stats > smallest.csv
./edgeweave run examples/ripple8.ew --vectors smallest.csv --quiet --stats
./edgeweave faults examples/ripple8.ew --vectors smallest.csv --quiet --stats
~~~

Both suites expose 175 faults. The quick selection takes five additions.
The exact selection takes four. To minimize an existing suite, pass its
path with --vectors. That restricts the candidate rows to those already
present, so it may give a different minimum from a full search.

In addition to the ordinary counters, --stats reports how many necessary
coverage constraints remain after removing duplicates and supersets,
the initial lower bound, the number of search branches, and minimum_tests.
If the first lower bound matches a working suite, no branching is needed.
The [probe experiment](probe-study.md) compares the minima of all 511
nonempty output selections of the same adder.

The search can grow exponentially. On --max-work exhaustion it exits 2
without a partial answer. Narrow the sites, observations or candidate
rows, raise the explicit budget, or use --compact for a quick covering
set. Both selection modes share the same matrix limit and recheck values
on the working circuit. A minimum still covers only faults observable
under the chosen conditions. Use --fail-on-undetected to flag the rest.

## How compaction works

The algorithm repeatedly takes the assignment that exposes the most
remaining faults, breaking ties by lowest case number. A reverse pass
removes any redundant rows. The result covers every detectable fault
and each retained row is necessary in that set. Another set can be smaller.
The [adder experiment](fault-study.md) includes a five-row example with a
four-row alternative.

The main report processes 64 input assignments at a time. Only suite selection
allocates a detection matrix. Its matrix and scores are capped together at
128 MiB. A work budget counts baseline evaluations, site visits, fanout
edges, compaction scans and vector reconstruction. The [implementation
notes](engineering.md#stuck-at-coverage) explain the accounting. On a
limit error, the command exits with status 2 before writing any CSV.
