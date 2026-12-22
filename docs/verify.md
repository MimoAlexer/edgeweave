# Find a failing button sequence in 64 transitions

A [five-bit counter](../examples/debounce.ew) waits for 31 high samples
before it raises ready. It should keep ready high until the button is
released. A [one-bit change](../examples/wrap.hex) in its control
memory lets the counter wrap.

Starting from reset, **exactly one of the 4,294,967,296 possible
32-sample binary histories fails**. Hold the button high for all
32 samples and it fails every time. The count describes input strings
of a fixed length. It says nothing about the likelihood of a person
holding down a button.

![The five faulty count bits and both ready outputs for a held button](button-study.svg)

## Reproduce the failure

~~~sh
./edgeweave verify examples/debounce.ew --stats
./edgeweave verify examples/debounce.ew --image freeze=examples/wrap.hex --depth 31 --stats
./edgeweave verify examples/debounce.ew --image freeze=examples/wrap.hex --stats > button.csv
~~~

The first command exhausts the healthy circuit's state graph. The
second checks only through sample 31 and reports a bounded result.
The third finds a violation at 315 ns and exits with status 1. Its
CSV contains the initial levels and all 32 input choices. Replay
the failure in the ordinary event simulator.

~~~sh
./edgeweave run examples/debounce.ew --image freeze=examples/wrap.hex --vectors button.csv --until 315 --vcd button.vcd --stats
./edgeweave capture examples/debounce.ew --image freeze=examples/wrap.hex --vectors button.csv --until 315 --register count --from 295 --signals button,count,ready,drop --phase sample
~~~

Both commands exit with status 1. The second prints the last three
register samples.

~~~csv
time_ns,button,count[4:0],ready,drop
295,1,11101,0,0
305,1,11110,0,0
315,1,11111,1,1
~~~

At 305 ns the count changes from 30 to 31. In the faulty circuit
the combinational drop signal now goes high, predicting a wrap if the
button stays high. At 315 ns the rule `sampled count drop 0` checks
that prediction at the register edge. After the update the count is
zero and ready falls. The replay checks 165 settled count bits from
the CSV and 32 sampled assertions. Only the last assertion fails.

[Count failing histories](histories.md) directly with the histories
command. Its button example varies input persistence while holding
the probability of a high sample at 50%.

## Count histories and transitions separately

After any low, the count is zero. Until the first wrap, the current
count is the length of the final run of highs. At depth 32 a single
low leaves at most 31 consecutive highs anywhere in the history.
Only the all-high input can wrap. At depth 33 three histories have
already encountered a wrap. Always state the depth with this result.

To search, keep one representative path to each reachable count.
Earlier inputs cannot affect the future once the count is fixed.
For each of 32 counts, try both possible button levels. The last
transition is the failing one. The search used 64 transitions.

| Counter bits | First bad sample | Possible histories at that depth | Transitions checked |
| --- | --- | --- | --- |
| 1 | 2 | 4 | 4 |
| 2 | 4 | 16 | 8 |
| 3 | 8 | 256 | 16 |
| 4 | 16 | 65,536 | 32 |
| 5 | 32 | 4,294,967,296 | 64 |
| 6 | 64 | 2 raised to 64 | 128 |
| 7 | 128 | 2 raised to 128 | 256 |
| 8 | 256 | 2 raised to 256 | 512 |

~~~sh
python3 tools/button_study.py ./edgeweave
python3 tools/button_study.py --emit 6 | ./edgeweave verify - --image freeze=examples/wrap.hex --stats --quiet
python3 tools/button_study.py --unroll 4 | ./edgeweave truth - --stats > histories.csv
~~~

The second command deliberately exercises the fault. The
[study](../tools/button_study.py) verifies eight widths, replays the
held button and checks the [measured rows](button-study.csv) and
figure. It makes three independent checks.

1. Collect both input transitions from every count by driving the
   event simulator. Count histories on pairs of measured states,
   adding multiplicities when paths converge and tracking the first
   difference on ready. All eight widths give one failing history at
   the indicated depth.
2. Carry the previous edge's obligation in an extra DFF and check
   ready directly. This catches the committed error on the following
   edge, at 325 ns for the five-bit counter.
3. For one through four bits, expand the two circuits into combinational
   stages and evaluate all 65,812 histories combined. Compare every
   result with the suffix length. Larger widths use the measured
   transition count method above. Zero in enumerated_histories means
   that the full truth table was skipped.

## Verify your own design

~~~text
edgeweave verify FILE [--cover] [--inputs a,b | --fixed] [--ternary] [--depth N]
                 [--max-cases N] [--max-states N] [--max-transitions N]
                 [--quiet] [--stats]
~~~

This page describes the default violation search. For --cover, see
[generating one passing sequence](cover.md).

Use the [state search model](reach.md#clock-semantics) with one
periodic clock, zero delays and one or more [sampled rules](sampled.md).
Remove drives, point expectations, time windows and response rules.
Modules, memory images, synchronous controls and mixed edge polarities
are supported. A declared until or an explicit depth can bound the search.

- At each active edge, choose every assignment of the selected primary
  inputs. Other inputs retain their declared values. With --fixed, all
  inputs stay at their initial values. By default all inputs vary and
  the choices are binary. The initial state never triggers an assertion.
- Inspect the rule's target and guard after fresh drives settle and
  before registers commit. Only rules for the active polarity apply.
  An unknown guard fails. An unknown target must match the chosen
  pattern or known check.
- Check every transition including returns to an old state. A shortest
  failing path wins. Equal lengths use breadth-first discovery order,
  then input order and finally the earliest rule in source order.
- Output a violation witness on stdout unless --quiet is set. Its
  expectation column records the **settled** value of the failing
  register. The sampled rule in the design checks the **pre-update**
  snapshot during replay. Pass --until with the last witness time if
  the file has a later end. Diagnostics and --stats go to stderr.
- The [search limits](reach.md#outcomes-and-limits) match reach.
  Exhaustion concerns the stated digital model and input choices.
  With --ternary the search also tries x. For example the healthy
  button filter then admits an uncertain drop after six samples.
  The local gate model can lose correlations between unknown values.

| Status | Result | Meaning |
| --- | --- | --- |
| 0 | verified | State space exhausted, all sampled checks passed and every rule was enabled somewhere. |
| 0 | bounded | All sampled checks passed and each rule was enabled within the explored bound. |
| 1 | violation | A shortest failing transition was found. |
| 1 | uncovered | No failure found, but one or more rules never qualified in the explored graph. |
| 2 | error | Invalid design, options or exhausted resource limit. No witness is emitted. |

## Graph coverage and a single run

~~~sh
./edgeweave verify examples/one_shot.ew --stats
./edgeweave run examples/one_shot.ew --until 15 --stats
~~~

The [one-shot circuit](../examples/one_shot.ew) inspects a choice on
its first edge. Choosing 0 enables one rule. Choosing 1 enables another.
Neither can fire again. Both choices pass their respective checks.
The graph search reports two covered rules across two different paths.

The second command follows just one path. Its other rule has no sample,
so the run exits with 1. A replay of a violation may likewise report
unexercised rules in addition to the first failing sample.
[Use --cover](cover.md) to search for a passing sequence that exercises
every rule on the same path.
