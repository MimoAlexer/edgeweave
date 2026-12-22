# Which errors reach the outputs?

The [guarded counter](../examples/guard8.ew) stores a four-bit count,
three check bits and one overall parity bit. A separate register remembers
an alarm. Each rising edge corrects one corrupted bit and increments the
count. A second error before that edge can make the decoder pick a
different count.

![Two errors before the next correction](guard-study.svg)

## Start with one bad bit

The eight protected bits are `q[6:0]` and `ext`. A ninth bit holds the
alarm. The state below sets only `q[4]`, a check bit. The reference
therefore starts with a correct count of zero and a detectable single
error. A campaign flips one more bit in each trial.

~~~sh
./edgeweave check examples/guard8.ew --storage
./edgeweave campaign examples/guard8.ew --state 001000000 --times 0:4 --bits 'ext,q[5]' --signals alarm --until 25 --detect-within 5 --stats
~~~

The first and last of ten rows are shown here.

~~~csv
injection_ns,bit,first_diff_ns,latency_ns,first_known_ns,intervals,diff_samples,last_diff_ns,different_at_end,unknown_flip,late,failures
0,q[5],5,5,5,1,21,25,1,0,0,0
4,ext,5,1,5,1,21,25,1,0,0,0
~~~

The alarm rises at 5 ns and stays up through 25 ns, a total of 21
integer samples. All ten trials meet the 5 ns deadline. Change the
deadline to 4 ns and the two injections at time zero miss it. Change
the probe to `phase` and only the five injections into `q[5]` change
the decoded count.

## Replay the difference

~~~sh
./edgeweave run examples/guard8.ew --state 001000000 --flip '3:q[5]' --vectors examples/guard_data.csv --until 25 --vcd data.vcd
./edgeweave run examples/guard8.ew --state 001000000 --flip '3:ext' --vectors examples/guard_parity.csv --until 25 --vcd parity.vcd
./edgeweave run examples/guard8.ew --state 001000000 --flip '5:q[5]' --vectors examples/guard_split.csv --until 25 --vcd split.vcd
~~~

| Second error | At 3 ns | At 5 ns | At 25 ns |
| --- | --- | --- | --- |
| Another check bit at 3 ns | Decoded count 1, failure flag high | Count 2, alarm high | Count 4, alarm high |
| Overall parity at 3 ns | Count 0, failure flag high | Count 1, alarm high | Count 3, alarm high |
| Another check bit at 5 ns | Count 0, failure flag low | Count 1, alarm low | Count 3, alarm low |

A nonzero syndrome and even total parity raise `failed`. At the next
rise the counter stores the next codeword and the alarm remembers
`failed`. In the first case the decoder has already chosen the wrong
phase and re-encodes it. In the second case the codeword still contains
just one bad bit, so the decoder repairs it. Both alarms correctly report
a corrupted pair. In the third case the second error arrives
[after capture](spacing.md#try-a-timed-flip) and is corrected separately.
The alarm records errors. It does not stop the counter.

## Set up a campaign

- `--times NS`, `--times START:END` or `--times START:END:STEP` specifies
  injection times in integer nanoseconds. The stride defaults to 1. Include
  the end when the grid reaches it. Give a simulation horizon with
  `--until` or the usual netlist or vector rules. The specified end must fit.
- `--bits` filters physical storage labels from `check --storage`.
  Use individual labels, including RAM cells such as `bank@2`. The default
  covers every stored bit. Output follows ascending time, then storage
  order regardless of the order of the filter.
- `--signals` chooses disjoint observable bits, slices or words. The
  default is the circuit's probe set. Watching an internal flag can give
  a different result from watching a registered output.
- Each trial starts a fresh simulation with the same `--state`, `--set`,
  `--vectors`, images, libraries, delays and case settings as the
  reference. The only new event is the selected single-bit flip.
  Use `run --flip` for a custom series of flips.
- The comparison uses settled levels at every integer nanosecond from
  injection through the horizon. It counts intervals analytically between
  events. A change inside one timestamp can still affect a capture.
  Inspect that with `capture`.

## Read the report

| Field | Meaning |
| --- | --- |
| `injection_ns`, `bit` | Time and physical storage label for replay |
| `first_diff_ns`, `latency_ns` | First unequal sample on any selected bit and elapsed time since injection |
| `first_known_ns` | First 0 versus 1 on any selected bit |
| `intervals` | Number of contiguous stretches of unequal samples, even if the differing bit changes |
| `diff_samples`, `last_diff_ns` | Count of unequal time points and last such point |
| `different_at_end` | The outputs still differ at the last sample. Future recovery remains possible |
| `unknown_flip` | The internal bit was x at injection and stayed x |
| `late` | The bit's storage output latency alone would place its update past the horizon |
| `failures` | Number of failed checks in this trial, independent of probe selection |

A blank time indicates that the event was absent. Two x values compare
equal. An x opposite 0 or 1 counts as a difference but cannot establish
a known opposite. For a detection test choose a probe whose change actually
means detection. The engine measures divergence from the reference and
does not assume any polarity or infer intent.

## Enforce a requirement

A valid campaign normally exits 0. The reference must pass all checks.
A failing reference stops with status 1 before the CSV. These options can
also produce status 1 after a completed report.

| Option | Failure condition |
| --- | --- |
| `--fail-on-difference` | At least one trial changes a selected probe |
| `--fail-on-check` | Any injected trial fails a check |
| `--detect-within N` | Any trial lacks a known opposite by injection time plus N, inclusive, within the horizon |

Use `--quiet` to omit CSV and `--stats` for totals on stderr.
Invalid inputs and limit errors return 2. The campaign buffers rows
until every trial finishes. Resource limits apply to the whole invocation.

| Option | Default | Unit |
| --- | ---: | --- |
| `--max-trials` | 4,096 | Time points multiplied by physical sites, capped at 1,000,000 |
| `--max-changes` | 1,000,000 | Reference probe bit changes after time zero |
| `--max-slots` | 10,000,000 | Simulator timestamps across the reference and all trials |
| `--max-work` | 100,000,000 | Circuit nodes per run, gate evaluations, logical storage captures and reference changes after each trial's injection |

## Reduce the observation count

[Find the fewest sample times](serial.md) that catch all trials with
a known opposite by adding `--minimum-samples`. This changes stdout
from a trial report to a schedule for `run --observe`. The deadline
option limits each trial's eligible observations independently.

## Check every combination

~~~sh
python3 tools/guard_study.py ./edgeweave
~~~

The [study](../tools/guard_study.py) checks all 16 starting counts, eight
latent error positions, seven distinct second positions and ten possible
times, for 8,960 ordered schedules. It compares four separate native
campaigns per seed to a scalar model that decodes by nearest codeword.
The [data](guard-study.csv) groups the 16 starting counts per row.
There are 4,480 pairs before the first rising edge. All raise the alarm,
and 3,360 change the count. All 4,480 pairs with the second error at
5–9 ns leave the count correct and the alarm low. These results cover
the specified delays, two distinct protected bits and a healthy alarm
register. They do not estimate a physical error rate.
