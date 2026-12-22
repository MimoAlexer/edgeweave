# Does a counter recover the right phase?

A counter can return to a legal state and stay one tick ahead forever.
Edgeweave can check whether a disturbed machine **matches an undisturbed
copy on the same tick**, for every phase and every choice of flipped
storage bits.

~~~sh
./edgeweave basins examples/phase7.ew --upsets initial --recover-within 1 --stats
./edgeweave basins examples/phase7.ew --upsets initial --image mask=examples/trust.hex --stats
./edgeweave basins examples/phase7.ew --upsets initial --weight 2 --stats
~~~

The [seven-bit counter](../examples/phase7.ew) stores a four-bit count
and three check bits. Every rising edge advances the count and encodes it
again. With its normal correction table, it recovers from every single
flip on the next edge. Loading [eight zeroes](../examples/trust.hex)
makes the same circuit trust the four count bits. Both versions have the
same fault-free trace and identical [basin summaries](basins.md).

~~~csv
cycle,period,basin,max_distance,total_distance,initial_distance
0000000,16,128,1,112,0
~~~

Both return to the cycle in one tick from any damaged single-bit state.
Only 48 of the 112 trials restore the correct count with the second table.

## Read one trial

~~~sh
./edgeweave basins examples/phase7.ew --upsets initial --image mask=examples/trust.hex --details
~~~

Find the row below. The upset flips bit 0 just as the clean machine is
at phase zero. On the next edge, the clean machine reads 1 and the
disturbed copy reads 2. Both counts are legal. The lead of one persists
through wraparound.

~~~csv
source,phase,bit,flipped,cycle,entry,distance,phase_offset,outcome
0000000,0,q[0],0000001,0000000,1010010,1,1,shifted
~~~

If the original phase was i, the period is P and the damaged copy first
enters the same cycle at phase j after d steps, the offset is
**(j − i − d) modulo P**. The distance matters because the reference
keeps moving. Both copies now advance one phase per step. A nonzero
offset cannot disappear without another disturbance or input change.

| Outcome | Meaning |
| --- | --- |
| `exact` | Both full storage words match after d steps and remain equal. |
| `shifted` | Both copies reach the same cycle, with a permanent nonzero phase offset. |
| `different` | The damaged copy enters another cycle. The phase offset is blank. |

To check a pair on the event engine, use the same two words and image.

~~~sh
./edgeweave basins examples/phase7.ew --image mask=examples/trust.hex --replay-upset 0000000:0000001 --stats
~~~

Both copies use a fresh clock. The [scanner example](scan.md) shows
how to save their individual waveforms and compare selected outputs.

## Command reference

~~~sh
./edgeweave basins examples/phase7.ew --upsets 0000000 --weight 2 --details
./edgeweave basins examples/ring_priority.ew --upsets initial --max-trials 256 --quiet --stats
~~~

- `--upsets initial` or `--upsets BITS` follows the given seed to its
  cycle. Trials start only on that cycle, one per phase and bit choice.
  Phase zero is the **smallest packed word** in the cycle. A transient
  seed selects a cycle and is never itself disturbed.
- `--weight K` flips exactly K distinct storage bits at once, default 1.
  K must be between one and the storage width. The mask acts once at a
  completed step boundary. Inputs stay fixed and no more faults occur.
  The [state order and step definition](basins.md#command-reference)
  include all RAM cells. A mixed-edge step includes the rise and fall.
- By default, each row covers one bit or combination, in declaration
  order and most significant bit first. Combinations are joined by
  `+`. The last two columns summarize **exact** recovery times only.
  With no exact recoveries, the maximum is blank and the sum is zero.
- `--details` emits each trial, in phase order then bit-choice order.
  The field `cycle` identifies the damaged destination by its smallest
  word. Entry is the first word on it. Distance is zero if the upset is
  already on a cycle. `--quiet` suppresses both reports. `--stats`
  still prints counts and the selected cycle on stderr.
- `--recover-within N` requires every trial to recover exactly within N
  steps, including the boundary. Failure returns status 1, identifies
  the first failing trial and still completes the report. Without this
  option a shifted trial is a measurement. A separate `--converge`
  applies to **all** binary starts and requires a fixed point.
- The trial count is P × C(width, K). `--max-trials` defaults to
  1,048,576. Each trial adds one unit to `--max-work`. Limits are
  checked before the trial table is emitted, even in quiet mode. A
  malformed option, unknown successor or exhausted budget returns 2.

For two errors at different times or with transport latency, use a
[timed flip schedule](spacing.md).

This model covers transient storage changes in a fixed-input,
zero-delay design. It assumes no changes to gates or clocks.
[Permanent stuck-at tests](faults.md) address a different failure model.

## Six ways around a 16-phase cycle

![Exact recovery and persistent slips by counter design](upset-study.svg)

Each bar counts every phase and every mask of the given weight equally.
It describes a conditional test, with no claim about physical error rates.
The [data](upset-study.csv) include 10,752 trials.

- A [binary count](../examples/phase4.ew) uses every possible word.
  Each single flip jumps to another phase immediately.
- A [one-hot ring](../examples/ring.ew) rotates a single one. A flip
  leaves either no ones or two ones, and rotation preserves that count.
- [Restarting](../examples/ring_reset.ew) at phase zero after an invalid
  word recovers exactly when the original next phase was zero. This
  happens in 16 of 256 trials.
- [Keeping the lowest set bit](../examples/ring_priority.ew) recovers
  exactly in 121 trials. This is optimal for a deterministic repair
  using only the current one-hot word. All 16 ways of losing the one
  produce the same empty word. Each two-hot word can come from either
  of its two set bits. A fixed repair can align with at most one prior
  phase per damaged word, even if it takes several ticks. The upper
  bound is 1 + C(16, 2) = 121, and the priority rule attains it.
- The seven-bit versions use the same transition table except for the
  small syndrome decoder. Regenerating parity alone succeeds exactly
  when all flips hit check bits. There are 16 × C(3, K) such trials.

### Why the single-error decoder misses all double flips

For each count, the three check bits are formed by XORing the columns
3, 5, 6 and 7 corresponding to its asserted data bits, least significant
first. A mismatch between stored and recomputed check bits identifies
the flipped column. The three parity positions have columns 1, 2 and 4.
All seven nonzero three-bit values occur once. A data error is undone
before incrementing. A check error is overwritten during encoding.

This is a Hamming (7,4) code. Each of 16 valid words and its seven
single-bit neighbors occupy eight distinct words. Together these groups
cover all 128 possibilities exactly once. A two-bit error therefore
lands in another count's group. The next count is legal but stays out of
phase. All 336 double flips take that path. The parity-only version
survives the 48 trials that change two check bits and leave the count
intact.

## Reproduction

~~~sh
python3 tools/upset_study.py ./edgeweave
./edgeweave run examples/phase7.ew --vectors examples/phase7.csv --until 165 --vcd phase.vcd
~~~

The study walks damaged state sequences to their first repeat and uses
nearest-codeword distance as an independent reference decoder. It checks
the full native detailed report for one and two flips on all six designs,
then through all seven weights on both encoded designs. It also replays
fault-free vectors through both decoder tables and compares the traces.
Add `--write` to regenerate the diagram, data and vectors.
