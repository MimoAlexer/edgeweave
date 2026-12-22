# The waveform shows 0. The register sees 1.

In this [four-signal design](../examples/hidden.ew), an input changes
at the same time as a rising clock edge. A register named launch
copies the input. Another register named seen samples the XOR of the
input and launch. Both use the same edge.

~~~sh
./edgeweave run examples/hidden.ew
~~~

~~~csv
time_ns,d,launch,skew,seen
0,0,0,0,0
2,1,1,0,1
6,0,0,0,1
10,0,0,0,0
14,1,1,0,1
~~~

The XOR wire, skew, stays low in every recorded row. Its settled
assertion passes throughout the run. How does seen capture a 1?

![Three phases at 2 ns. The new input and the old register make the XOR high at sampling.](capture-study.svg)

## Inspect all three phases

~~~sh
./edgeweave capture examples/hidden.ew --register seen --only-hidden
~~~

~~~csv
time_ns,@phase,d,launch,skew,seen
2,prior,0,0,0,0
2,sample,1,0,1,0
2,settled,1,1,0,1
6,prior,1,1,0,1
6,sample,0,1,1,1
6,settled,0,0,0,1
14,prior,0,0,0,0
14,sample,1,0,1,0
14,settled,1,1,0,1
~~~

At 2 ns, the new input is 1 and the old launch value is 0.
Their XOR is 1. Both registers sample simultaneously, so seen takes
the 1 before launch updates. Once that update reaches the XOR, it falls
back to 0. The following two assertions both pass.

~~~ew
always 0 16 skew 0
expect 2 seen 1
~~~

The first assertion checks settled values. The second checks the
register that stored the intermediate value. Both changes happen at
one integer timestamp. They describe the order of evaluation in a
digital model, without specifying a physical pulse width.

Use [sampled assertions](sampled.md) to turn a value in the sample
row into a check. For example, appending `sampled seen skew 0` to
this design fails at 2, 6 and 14 ns. The existing settled check still
passes.

## Choose a register and a phase

~~~text
edgeweave capture FILE --register Q [--signals a,b] [--phase all|prior|sample|settled]
                   [--only-hidden] [--fail-on-hidden] [--vectors CSV] [--from NS] [--until NS]
                   [--delay ...] [--case INDEX] [--max-slots N] [--quiet] [--stats]
~~~

Use a DFF output name, word or slice as the register. The command
observes every active edge of its clock, even if reset or enable
prevents the data from reaching Q. All lanes in a DFF word share
the same edge. Internal RAM cells are excluded.

| Phase | Values |
| --- | --- |
| prior | Previous settled state, immediately before any writes in this time slot |
| sample | New drives and due arrivals after combinational settling, before simultaneous DFF updates |
| settled | State after zero-delay register updates and the second settle |

A register with positive clock-to-Q delay can still show the old level
in the settled row. Its new level arrives at the scheduled future time.
For the full sequence of settled frames, use run.

- By default each edge has three rows. The @phase column distinguishes
  the repeated timestamps. Use --phase with a single phase to emit
  ordinary, strictly increasing CSV samples. These are snapshots at
  the selected edges. A change between them can be absent.
- --signals overrides the probe list, including unprobed internal
  names. Words and slices remain packed. A hidden bit has identical
  prior and settled values and a different value at sampling. This
  includes transitions involving x. Each bit is tested independently.
- --only-hidden retains edges with at least one hidden bit among the
  selected signals. --fail-on-hidden returns status 1 if any occur,
  regardless of the chosen output phase. --quiet suppresses the CSV.
  --stats reports edges examined, affected edges, hidden bit occurrences,
  output row count and the ordinary assertion totals.
- The --from and --until limits are inclusive. Simulation still starts
  at zero. Assertions before --from still apply. A window with no
  active edges gives a header and zero data rows. [Margins](margins.md)
  treats an unsampled pin as a failed timing check.
- Use vectors, memory images and [delay overrides](sweep.md#replay-a-case)
  exactly as in run. Command status is 1 on a failed netlist or vector
  check even when no hidden bits are flagged.

~~~sh
./edgeweave capture examples/hidden.ew --register seen --phase sample --signals skew,seen
~~~

~~~csv
time_ns,skew,seen
2,1,0
6,1,1
10,0,1
14,1,0
~~~

Here the seen column contains the old Q values at the moment of
sampling. The skew column gives the input to seen.

## Check every eight-cycle binary history

~~~sh
python3 tools/capture_study.py ./edgeweave
~~~

The [study](../tools/capture_study.py) chooses two binary values per cycle.
One is driven 1 ns before the edge, the other on the edge. Eight cycles
give 16 independently chosen bits and 65,536 possible binary histories.
The simulator processes 4,096 histories per packed register. The script
checks every bit of all three phases against direct XOR calculations.

| Observation | Samples |
| --- | ---: |
| Register samples | 524,288 |
| XOR high at sampling | 262,144 |
| XOR high at sampling and low on both sides | 131,072 |

For a fixed prior launch value, there are four equally represented pairs
of drives. Exactly one pair first matches the register, then differs from
it. The XOR is low, high and low in succession. This explains the quarter
of all samples in the last row. The [per-cycle counts](capture-study.csv)
group by prior and sample levels. The settled XOR is always low.
This enumeration describes the selected input grid. It does not predict
how often hardware sees a timing failure.

Use --cycles 1 through 8 to shorten the run. To reproduce one history,
supply its zero-based integer index. Its bits, most significant first,
specify the drive pairs in order. For example, index 108 over four cycles
is 01 10 11 00. It has hidden changes at 2 and 6 ns.

~~~sh
python3 tools/capture_study.py --cycles 4 --history 108 | ./edgeweave capture - --register seen --only-hidden
~~~

The --write option on the full eight-cycle run regenerates the figure
from the first capture of the small example and the CSV from the full
enumeration. Make study checks both artifacts byte for byte.
