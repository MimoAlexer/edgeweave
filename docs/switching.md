# Count internal switching

Use switching to count changes at primitive gate outputs, including the
helpers generated for arithmetic and memory. It runs the event simulator
with ordinary assertions, drive vectors, clock schedules and delay models.
For pulse widths or level occupancy on a saved waveform, use
[activity](traces.md).

~~~sh
./edgeweave switching examples/hidden.ew --gates
./edgeweave switching examples/hidden.ew --gates --both-phases --budget 6
~~~

The first report has zero toggles. The second reports three rises and
three falls. The [XOR](../examples/hidden.ew) goes high when the register
samples and returns low when storage updates. Both phases occur at the
same integer time. [Capture](capture.md) shows the actual bit values.

~~~csv
group,bits,pins,rises,falls,to_x,from_x,toggles,pin_toggles,unknown_bits
XOR,1,1,3,3,0,0,6,6,0
~~~

## Selection and counting

~~~text
edgeweave switching FILE [--signals a,b | --gates] [--group kind|node|total]
                        [--both-phases] [--vectors CSV] [--from NS] [--until NS]
                        [--delay ...] [--case INDEX] [--reject-x] [--budget N]
                        [--window NS [--peak-budget N] [--max-window-entries N]]
                        [--top N] [--max-slots N] [--quiet] [--stats]
~~~

- The default selection is every scalar node, including primary inputs,
  generated clocks, constants, register bits, RAM cells and internal gates.
  The circuit's probe list has no effect. Use --gates for combinational
  gates only. Use --signals for disjoint visible words, bits or slices.
- Default grouping is by [primitive kind](cones.md). The node grouping
  gives a row per bit, including hidden names such as `q@0` or `sum$14`.
  The total grouping always gives one row, even for an empty selection.
- Each bit starts with its settled level at --from, which defaults to
  zero. Count subsequent changes through --until inclusively. An offset
  between events uses the last settled state. Even a zero-length window
  checks the baseline for unknown values.
- With --both-phases, also compare against the sample value just before
  a batch of clocked captures. Changes during zero-delay gate evaluation
  between these observation points are invisible. Explicit propagation
  delays can introduce additional timestamps.
- With --window, calculate the [peak number of toggles](bursts.md)
  over any interval of the specified width. Sort by peak first.
- Otherwise sort groups by decreasing toggle count, then by name. Use --top N to
  print the first N. Sorting, filtering and --quiet leave assertion checks
  active for the whole simulated interval. --stats writes totals for the
  entire selection to standard error.

| Column | Meaning |
| --- | --- |
| group | Kind, bit name or TOTAL |
| bits | Number of selected primitive outputs |
| pins | Connected load pins driven by those bits, including consumers outside the selection |
| rises, falls | Known 0→1 and 1→0 transitions |
| to_x, from_x | Transitions to and from unknown values |
| toggles | Sum of rises and falls |
| pin_toggles | Sum of each bit's toggles times its number of load pins |
| unknown_bits | Distinct selected bits that were x in any observed state |

A driver connected to both inputs of one gate counts twice. Register
data, clock, enable and reset each contribute a pin. RAM counts every
elaborated bit, even when a fast address lookup avoids visiting cells
during a write. Probes, testbench checks and unused destination wires
add no loads.

The command returns 1 when a circuit check fails, the total toggles
**exceed** --budget, or a selected x occurs with --reject-x. An equal
budget passes. Both switches apply before --top truncates the report.
Use --reject-x alongside the budget when signal certainty matters.
Invalid flags and execution errors return 2. --library and --image
work as in [run](../README.md), and [delay overrides](sweep.md#replay-a-case)
can select one configuration from a grid.

## Same duty cycle, different switching

The [first circuit](../examples/mask_output.ew) multiplies a and b
continuously and forces the 16-bit result to zero when disabled. The
[second](../examples/mask_inputs.ew) forces both eight-bit inputs to zero
before multiplication. Both contain 369 multiplier gates and 16 MUXes.
They agree on all 131,072 binary inputs.

~~~sh
./edgeweave equiv examples/mask_output.ew examples/mask_inputs.ew --max-cases 131072 --stats
./edgeweave switching examples/mask_output.ew --gates --group total --vectors examples/mask_bursts.csv --reject-x
./edgeweave switching examples/mask_inputs.ew --gates --group total --vectors examples/mask_bursts.csv --reject-x
~~~

The [input ramp](../examples/mask_bursts.csv) goes from 0 to 255 and
back to zero with the gain b held at 85. The enable is high twice and
low twice. Moving the mask to the inputs reduces gate-output toggles
from 18,012 to 15,076. Use [mask_shifted.csv](../examples/mask_shifted.csv)
to change just the starting offset. The count rises from 18,062 to
20,106. Both runs check every result bit at all 257 timestamps.

![Input masking gives 48% more toggles for alternating samples and 50% fewer for long blocks](isolation-study.svg)

For a block length L the pattern repeats every 2L samples. Every offset
has 128 enabled samples and 128 disabled samples. The figure compares
the sum of gate toggles for each layout across all 2L offsets. A negative
bar means input masking wins. For L = 2 the apparent tie hides four
different outcomes.

| Offset | Mask the output | Mask the inputs | Toggles saved |
| ---: | ---: | ---: | ---: |
| 0 | 18,012 | 15,076 | 2,936 |
| 1 | 18,062 | 18,200 | −138 |
| 2 | 18,104 | 18,808 | −704 |
| 3 | 18,062 | 20,106 | −2,044 |

For long runs of disabled samples, internal multiplier nodes stay at
zero. Alternating samples continually clear and rebuild the entire
partial product. The cost of those boundaries can outweigh the savings.

These totals count settled binary gate outputs in this specific zero-delay
model. The selected metric matters. At offset zero, for example, the
gate-driven pin count goes **up** from 27,944 to 30,328 even as gate-output
toggles fall. Include primary input loads as well and the pin totals
become 34,072 and 32,886. Real energy also depends on capacitance, delay,
voltage, internal currents and the implemented technology.

## Reproduce the experiment

~~~sh
python3 tools/isolation_study.py ./edgeweave
python3 tools/isolation_oracle.py 85 > model.csv
~~~

The [study](../tools/isolation_study.py) runs both circuits for each of
510 offsets at gain 85. It checks gate counts by kind and compares the
multiplier and masking totals separately against a [packed Python model](../tools/isolation_oracle.py).
Each integer in that model holds the levels of one primitive at 256
samples. A second calculation counts the block boundaries directly.

For a group of nodes let E be its number of transitions over one unmasked
cycle, and W its number of high levels summed over all samples. Masking it
gives a mean of **((L − 1) E + 2 W) / (2 L)** transitions. Across the
2L possible offsets, each adjacent pair occurs inside a high block L − 1
times. Each sample also occurs once at entry and once at exit.

At gain 85 the multiplier has (E, W) = (16,768, 25,408), the two input
words have (510, 2,048) and the product word has (1,590, 1,789).
Substituting these counts gives **8,924 − 17,823 / L** mean toggles
saved. It predicts the tiny advantage of 12.5 per offset for L = 2.

Inspect the [phase data](isolation-phases.csv), [eight summaries](isolation-study.csv)
and the [model extended to all 256 gains](isolation-gains.csv). That
extension covers 130,560 gain and schedule combinations. Its only tie
occurs at gain 2, L = 8 and offset 11, which the native program confirms
at 1,834 toggles per layout. Other signals and circuit structures can
have different crossover points. Use --write on the study script to
refresh the two example files, three result tables and chart.
