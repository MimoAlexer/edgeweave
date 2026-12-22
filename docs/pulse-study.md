# Three buffers, two orders, one 50 ns difference

All eleven input pulses are 8 ns or shorter. One arrangement of three
inertial buffers produces a single 50 ns output pulse. Reversing those
same buffers removes every pulse. Both arrangements take 14 ns to pass
an isolated edge.

![Measured waveforms showing where the pulse forms and why reversing the order removes it](pulse-study.svg)

## Reproduce the result

~~~sh
make -j2
./edgeweave timing examples/buffer_order.ew --signals ordered,reversed
./edgeweave run examples/buffer_order.ew --vectors examples/pulse_train.csv --signals ordered,reversed
~~~

~~~csv
time_ns,ordered,reversed
0,x,x
14,0,0
100,1,0
150,0,0
~~~

The [two chains](../examples/buffer_order.ew) receive the same
[input pulses](../examples/pulse_train.csv). Both outputs start
unknown, settle low at 14 ns and are observed through 179 ns.
Here is how a high output outlasts any individual input pulse.

1. The 1 ns stage passes every pulse. Two adjacent highs are separated
   by a 2 ns gap.
2. The 3 ns stage requires a stable low for 3 ns to pass a falling edge.
   It fills the short gap. Its output now stays high from 90 to 105 ns.
3. The 10 ns stage accepts this longer high at 100 ns. Subsequent low
   intervals of 4, 5 and 6 ns all end before the falling transition can
   commit. The final low starts at 140 ns and reaches the output at 150 ns.

When the 10 ns stage goes first, it rejects every high in the input.
The next two stages see no pulse.

## Test all three-stage combinations totaling 14 ns

~~~sh
python3 tools/pulse_study.py ./edgeweave
~~~

The script varies three positive integer delays from 1 to 12 ns. It
checks all 1,728 simulations against a separate calculation using the
preceding input samples for each stage. Exactly 78 ordered triples
sum to 14 ns. The [data file](pulse-study.csv) lists each one. Pulse
intervals are half-open, so [100,150) includes 100 and excludes 150.

| Output pulses | Arrangements |
| ---: | ---: |
| 0 | 21 |
| 1 | 42 |
| 3 | 12 |
| 5 | 3 |

Ignoring order gives 16 groups of delays. In six groups, different
orders produced different waveforms. To inspect any row, take the case
number in the first column and replay it against the original grid.
Case 33 is the 1 → 3 → 10 ns arrangement.

~~~sh
./edgeweave run examples/buffer_order.ew --vectors examples/pulse_train.csv --delay first=1:12 --delay second=1:12 --delay ordered=1:12 --case 33 --stats --quiet --vcd order.vcd
./edgeweave wave order.vcd --signals pulse,second,ordered,reversed --from 80 --until 159 --width 80
~~~

## Three delay models

The [second netlist](../examples/pulse_train.ew) applies the same
sequence to two chains whose rise/fall delays are 3/4, 5/4 and 6/6 ns.
It also includes one 14 ns inertial buffer. Each path takes 14 ns for
an isolated rising or falling edge.

~~~sh
./edgeweave run examples/pulse_train.ew --vcd pulses.vcd --quiet --stats
./edgeweave activity pulses.vcd --from 14 --signals pulse,t3,i3,flat,mismatch
~~~

| Signal | Complete high intervals | Time high |
| --- | ---: | ---: |
| Input | 11 | 54 ns |
| Transport chain | 11 | 54 ns |
| Inertial chain | 3 | 50 ns |
| Single inertial buffer | 0 | 0 ns |
| XOR of both chains | 8 | 26 ns |

The two chains differ by just 4 ns in total high time. Comparing samples
shows **26 ns of disagreement**. The inertial chain loses 15 ns of highs
and fills 11 ns of gaps. All eleven pulses remain ordered on the
transport path in this input sequence.

Two [independent models](../tools/pulse_oracle.py) use dense sample
histories and explicit intervals to check the second circuit. The
[study script](../tools/pulse_study.py) compares every sample on all
nine probes, along with the first circuit and the full grid. Use
--quick for the two fixed examples or --write to regenerate the
summary and chart. Make study runs this and the other experiments.

All results use the simulator's [digital delay rules](language.md#propagation-delays).
Real gates can attenuate, distort or pass pulses differently. The
experiment does not predict a device's electrical behavior.
