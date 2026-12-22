# Find the busiest interval

The [switching report](switching.md) can enforce a limit on the number
of transitions within **any sliding interval**. A whole-run total can
miss a short burst. This example compares the same two 385-gate
multipliers as the [operand isolation experiment](switching.md#same-duty-cycle-different-switching)
under a different input pattern.

![Masking the inputs reduces total transitions by 47.6 percent and raises the peak at 171 ns](burst-study.svg)

The [stimulus](../examples/mask_gray.csv) cycles through every byte in
reflected Gray order, so the data operand changes one bit at a time.
The other operand is 255. Enable is high for 128 samples then low for
128 samples. Here the first active block begins at 43 ns. This offset
produced the largest **increase** in peak switching across all 256 offsets.

At 170 ns both operands are 255. At 171 ns the input mask clears all
16 MUX outputs together and 313 internal multiplier outputs fall to zero.
The output-mask layout changes only 53 gate levels at that instant.
Its own maximum occurs at 82 ns, when 106 gates change. The ratio of
329 to 106 compares the two separate maxima.

## Reproduce the peaks

~~~sh
./edgeweave switching examples/mask_output.ew --gates --group total --vectors examples/mask_gray.csv --window 1
./edgeweave switching examples/mask_inputs.ew --gates --group total --vectors examples/mask_gray.csv --window 1
~~~

The second command produces this report.

~~~csv
group,bits,pins,rises,falls,to_x,from_x,toggles,pin_toggles,unknown_bits,peak_toggles,peak_start_ns,peak_end_ns
TOTAL,385,737,9192,9192,0,0,18384,31088,0,329,170,171
~~~

The vector file contains two complete cycles, including the transition
back to the starting value. Its totals of 35,084 and 18,384 correspond
to 17,542 and 9,192 per cycle. Two cycles let a window include the end
of one period and the beginning of the next. Each run checks 8,208 result
bits. The figure shows the first period.

Add --peak-budget 200 to both commands. The first passes. The second
exits 1 and identifies the interval (170, 171] ns. Use --budget N to
limit the total known toggles over the measurement interval separately.
Both constraints can be active together.

## Window rules

- --window W uses a positive integer width in nanoseconds. At endpoint
  t, count transitions strictly after max(from, t − W) through t inclusive.
  Early windows can be shorter than W. At W = 1 count changes in one
  integer timestamp. With --both-phases, the sample and settled transitions
  at that timestamp both count.
- Each group reports its own maximum and earliest tied interval. A group
  with no binary changes reports 0 and the baseline time for both endpoints.
  The three extra columns are peak_toggles, peak_start_ns and peak_end_ns.
- --stats and --peak-budget use the **joint** peak of every selected bit.
  Summing separate peaks would overstate the result when maxima occur at
  different times. An equal budget passes. Peak counts include known rises
  and falls. Use --reject-x to fail the run on any selected unknown.
- --top N sorts by peak, then by whole-window toggle count, then by name.
  The global limits still include all selected bits.
- --max-window-entries N limits stored group and timestamp pairs with
  toggles still in the sliding interval. The default is 4,000,000.
  Excess storage demand returns 2 before any CSV is written. Windows of
  one nanosecond or at least the measured duration need no queue. Quiet
  node reports collect a single aggregate history. A detailed node report
  can therefore need more entries under the same input. Kind reports
  maintain one history per kind in either mode.

## What changes with the offset and width

Input masking reduces total gate transitions at all 256 enable offsets.
At one nanosecond it raises the peak at 253 offsets, ties at one and
lowers it at two. Offset 14 gives the median peaks, 107 and 217.
The calculation counts digital state changes without assigning actual
energy, current or propagation time to an internal gate.

At offset 43 the isolated design has the larger peak at widths of
1 through 28 ns. A 29 ns window changes the result.

| Width | Mask the output | Mask the inputs |
| ---: | ---: | ---: |
| 1 ns | 106 | 329 |
| 28 ns | 2,117 | 2,149 |
| 29 ns | 2,210 | 2,204 |
| 256 ns | 17,542 | 9,192 |

Across all offsets there is a small exception to the trend. At 128 ns
input masking gives a lower peak every time. At 129 ns both boundaries
of a 128-sample active block fit inside one interval. At offset 85 that
raises its peak to 9,208 versus 9,206. At 130 ns every offset favors the
input mask again.

## Audit the experiment

~~~sh
python3 tools/burst_study.py ./edgeweave
python3 tools/burst_oracle.py --phase 43 > windows.csv
python3 tools/burst_oracle.py --sweep > by-width.csv
~~~

The [native replay checks](../tools/burst_study.py) cover every offset
at W = 1, every width from 1 to 256 at offset 43, and the three widths
around the exception at offset 85. The [Python oracle](../tools/burst_oracle.py)
packs the complete gate state at each sample, counts differing bits and
scans all integer endpoints using prefix sums. It covers all 65,536
offset and width combinations. Compare the [single-step peaks](burst-offsets.csv),
[all widths at offset 43](burst-study.csv) and [counts by width](burst-widths.csv).
Pass --write to the study script to regenerate these files, the input
vectors and the figure.
