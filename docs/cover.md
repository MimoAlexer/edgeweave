# One passing stream for every rule

A [three-sample majority filter](../examples/serial_majority.ew)
reads one input bit per clock. Its output is high when at least two
of the last three bits were high. To test it, send **0001011100**.
These ten samples contain all eight possible three-bit windows.

![All eight three-bit majority decisions in one ten-bit stream](stream-study.svg)

## Generate and replay the stream

~~~sh
./edgeweave verify examples/serial_majority.ew --cover --stats > stream.csv
./edgeweave run examples/serial_majority.ew --vectors stream.csv --until 95 --stats --vcd stream.vcd
./edgeweave capture examples/serial_majority.ew --register filtered --phase sample --signals serial,window,majority,primed --vectors stream.csv
~~~

The first command generates the shortest passing regression. The
second tests it on the event simulator. The third prints the inputs
that were present when the filter sampled.

~~~csv
time_ns,serial,window[2:0],majority,primed
5,0,000,0,0
15,0,000,0,0
25,0,000,0,1
35,1,001,0,1
45,0,010,0,1
55,1,101,1,1
65,1,011,1,1
75,1,111,1,1
85,0,110,1,1
95,0,100,0,1
~~~

The first two clock edges fill the history. The **primed** guard
excludes these edges, so the initial zeros cannot count as samples.
Each later edge enables one of eight rules based on the current
three-bit window. The input 101 at 55 ns, for example, must give
a majority of 1. The eight rules and eleven settled CSV expectations
make 19 passing checks, counting the time-zero row.

## Why ten is the shortest

Every length-L binary string has at most L − 2 complete three-bit
windows. Seeing eight different windows requires at least ten bits.
The generated stream meets the bound. It is a linear representation
of a binary de Bruijn sequence. Only 16 of the 1,024 possible
ten-bit strings work.

~~~sh
./edgeweave verify examples/serial_majority.ew --cover --depth 9 --stats
python3 tools/stream_study.py ./edgeweave
python3 tools/stream_study.py --emit 4 | ./edgeweave verify - --cover --stats
~~~

The first command exits 1 and reports seven as the best number of
rules covered by a passing path through nine samples. The
[study](../tools/stream_study.py) varies the window width, checks
the lower bound, replays the result and independently enumerates
every binary stream of the shortest length. Each case uses strict
majority, so an even split yields zero.

| Window size | Patterns | Samples | Working streams | All streams | First in binary order |
| --- | --- | --- | --- | --- | --- |
| 2 | 4 | 5 | 4 | 32 | 00110 |
| 3 | 8 | 10 | 16 | 1,024 | 0001011100 |
| 4 | 16 | 19 | 256 | 524,288 | 0000100110101111000 |

The [CSV](stream-study.csv) records the order of the windows,
their observed majority values and the search work for each width.
These counts concern finite linear strings. Rotating a string or
changing its starting position can yield a different test.

For longer streams, [count passing histories](histories.md) with
`./edgeweave histories examples/serial_majority.ew --depth 12`.
At length 12 there are 298 passing streams out of 4,096.

## Graph coverage and path coverage

~~~sh
./edgeweave verify examples/one_shot.ew --stats
./edgeweave verify examples/one_shot.ew --cover --stats
~~~

The [one-shot example](../examples/one_shot.ew) enables one of two
checks on its first edge. The first command verifies both choices
and reports both rules covered somewhere. The second returns status
1 and reports **impossible**. After the first edge, neither guard can
ever be true again. A single run can cover only one rule.

The two modes answer different questions. Ordinary [verification](verify.md)
searches for a violation on any reachable edge. In cover mode, a
passing sequence can exist even if some other sequence fails. Use
both modes when you need a safety check and a regression test.

## Reference

~~~text
edgeweave verify FILE --cover [--inputs a,b | --fixed] [--ternary] [--depth N]
                  [--max-cases N] [--max-states N] [--max-transitions N]
                  [--quiet] [--stats]
~~~

The [single-clock restrictions](verify.md#verify-your-own-design)
and [resource limits](reach.md#outcomes-and-limits) apply.

- Explore paths in order of length. Every input choice is inspected
  at the active clock edge. A failed [sampled check](sampled.md) or an
  unknown guard discards that choice. Already covered rules must keep
  passing whenever they apply.
- The first path to qualify every rule wins. Ties use input order,
  with the final variable bit changing fastest. The CSV has one
  drive column per variable input and one settled expectation per
  distinct register word named by the rules, in first-rule order.
  This includes the whole register even when a rule uses one lane.
- A remembered state includes the storage bits, any required clock
  phase and the set of rules exercised along this path. Identical
  register values can need different continuations. For R rules up
  to 2 raised to R subsets may occur per circuit state. Choose small
  designs first and set explicit limits for larger searches.
- No CSV is printed on a miss or with --quiet. The best_covered
  statistic counts distinct rules on the best passing prefix seen.
  A replay should end at the last row, particularly if the design
  declares a later horizon.

| Status | Result | Meaning |
| --- | --- | --- |
| 0 | covered | A shortest passing sequence qualified every rule. |
| 1 | bounded | No passing sequence covered every rule within the bound. |
| 1 | impossible | The graph of passing paths was exhausted without full coverage. |
| 2 | error | Invalid input or a resource limit interrupted the search. |
