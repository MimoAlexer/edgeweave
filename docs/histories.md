# Count passing, incomplete and failing histories

At each sampling edge, what fraction of all possible input sequences
has violated a rule? How many have exercised the entire test plan?
The histories command answers both questions with exact integer
counts. For a shortest example of a failure or a passing test,
use [verify](verify.md) or [verify --cover](cover.md).

## Each sample is equally likely to be high

The [button filter](verify.md) has a deliberately faulty control
memory. Its output drops after 32 consecutive high samples. A
sequence of independent fair bits gives one failing history in
4,294,967,296 at depth 32. What changes if the button tends to
stay at its previous level?

![Exact failure probabilities with varying chances of repeating the preceding input](persistence-study.svg)

The [input generator](../examples/button_memory.ew) takes one
four-bit symbol per edge. For this experiment the 16 symbols are
equally likely and independent across edges. The first button value
is the low bit of the first symbol. Later values either repeat or
invert the previous button level, as selected by a small ROM.

~~~sh
./edgeweave histories examples/button_memory.ew --image freeze=examples/wrap.hex --image flip=examples/fair.hex --depth 32 --quiet --stats
./edgeweave histories examples/button_memory.ew --image freeze=examples/wrap.hex --depth 32 --quiet --stats
~~~

The first command flips on eight symbols and repeats on eight. The
second flips on one and repeats on 15. For either source, if half
the previous values were high, half the next values will be high.
The probability of a high at any one edge is always 50%.

The probability of a high on **all 32 edges** is one half times
the repeat probability raised to the 31st power. The table shows
the fraction of histories with a failure at or before each depth.

| Chance of repeating | By sample 32 | By sample 64 |
| --- | --- | --- |
| 8 of 16 | 0.000000023283% | 0.000000395812% |
| 15 of 16 | 6.762068606773% | 20.286205820320% |

At 32 samples the faulty filter fails on 8 × 8³¹ and 8 × 15³¹
symbol sequences respectively, out of 16³². The ratio is about
290,428,635. Both experiments start from reset. These are probabilities
under two specified input models. A real button need not follow either.

Replay one failing symbol sequence. This command deliberately returns 1.

~~~sh
./edgeweave capture examples/button_memory.ew --image freeze=examples/wrap.hex --vectors examples/hold_button.csv --phase sample --from 305 --signals symbol,button,count,ready,drop --register count
~~~

~~~csv
time_ns,symbol[3:0],button,count[4:0],ready,drop
305,1111,1,11110,0,0
315,1111,1,11111,1,1
~~~

The input generator feeds back the previous sampled button. Inspect
the sample phase to see what the counter used before feedback settled.

### Independent checks

~~~sh
python3 tools/persistence_study.py ./edgeweave
python3 tools/persistence_study.py --level 32 | ./edgeweave histories - --depth 32 --quiet --stats
~~~

The [study](../tools/persistence_study.py) checks all 17 choices of
how many symbols repeat the previous level. It runs both healthy and
faulty counters through 64 samples. An independent recurrence groups
nonfailing histories by the length of their final run of highs, from
0 through 31. A further high in group 31 is a first failure. All
low samples return to group 0. The two featured sources also have
their level distributions measured separately at each depth. The
second command isolates sample 32. Exactly half the histories have
a high at that edge, so the probe that asks for 0 fails half the time.
See the [exact counts](persistence-study.csv) for all 17 sources.

## Read the CSV

~~~sh
./edgeweave histories examples/one_shot.ew --depth 2
~~~

~~~csv
depth,time_ns,total,passing,uncovered,failed,new_failures
0,0,1,0,1,0,0
1,5,2,0,2,0,0
2,15,4,0,4,0,0
~~~

The [one-shot design](cover.md#graph-coverage-and-path-coverage)
has two mutually exclusive checks. No sequence can exercise both.

- **total** counts all input histories at this depth. At time zero
  there is one empty history. Each active edge extends every history
  by all possible assignments of the selected inputs.
- **passing** means every rule has qualified at least once on this
  history, and every check has passed so far. Later edges can still
  fail a rule.
- **uncovered** means no violation has occurred, but at least one
  rule has yet to qualify. Ending the run here would trigger a
  missing-sample diagnostic on the event engine.
- **failed** means at least one rule failed on some edge. An unknown
  guard counts as a failure. A history that fails multiple rules is
  counted once. Every extension of a failed history is also failed.
- **new_failures** is the subset of failed histories whose first
  violation occurred on this edge. If there are A input choices,
  failed at depth d equals A times failed at depth d − 1, plus
  new_failures at depth d.

At every depth, total equals passing plus uncovered plus failed.
A history is a sequence of assignments at active edges. Two distinct
input sequences may cause identical register or output values.

~~~sh
./edgeweave histories examples/serial_majority.ew --depth 12
./edgeweave histories examples/debounce.ew --image freeze=examples/wrap.hex --depth 64 --quiet --stats
~~~

The majority filter has 16 passing sequences at depth 10 and 298 at
depth 12. The second command reports 18,446,744,073,709,551,616 binary
histories at depth 64. Of those, 73,014,444,032 have failed and
2,147,483,648 fail for the first time at the last sample.

## Options and limits

~~~text
edgeweave histories FILE --depth N [--inputs a,b | --fixed] [--ternary]
                     [--max-cases N] [--max-states N] [--max-transitions N]
                     [--quiet] [--stats]
~~~

Use the same [single-clock model and sampled rules](verify.md#verify-your-own-design)
as verify. Depth counts active edges, including both polarities if
both are used. The required depth is 0 to 65,536 inclusive. It must fit
the design horizon and unsigned time domain. --fixed gives one input
choice per edge. --ternary includes x as an additional choice per bit.

The search groups nonfailing histories with the same register state,
clock phase and set of exercised rules. It keeps the exact number of
histories in each group. State and transition limits apply to these
groups, so the number of histories can be much larger.

| Limit | Default | Scope |
| --- | --- | --- |
| --max-cases | 65,536 | Input choices per group |
| --max-states | 65,536 | Distinct nonfailing groups at one depth |
| --max-transitions | 1,000,000 | Group and input pairs summed across depths |

Each layer permits 64 MiB of keys and count digits. The product of
depth and the bits required to index an input choice cannot exceed
262,144. The command buffers the CSV up to 64 MiB so a resource
failure leaves no partial table. Use --quiet --stats for just the
final counts, peak number of groups and transitions.

A complete count exits 0 even if it includes failing histories.
An invalid request or exceeded limit exits 2. Use verify to return
status 1 when a rule fails.
