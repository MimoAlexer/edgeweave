# Two clocks, the same total and different misses

A 4 ns pulse repeats every 48 ns. Start a register sampling every 48 ns
at any of the even offsets from 2 to 48 ns. Only two of those 24 starts
ever see the pulse. Change the sample period to 50 ns, and **every
start catches two pulses in its first 24 samples**.

Both runs give 48 highs out of 576 samples. Counting how many starting
offsets missed every pulse reveals the difference.

![Rows of samples at 48 and 50 ns periods](clock-study.svg)

## Try it with two registers

~~~sh
./edgeweave run examples/clock_walk.ew --signals miss,seen
~~~

~~~csv
time_ns,miss,seen
0,0,0
1058,0,1
1158,0,0
~~~

The [design](../examples/clock_walk.ew) uses three declarations.

~~~ew
clock pulse 44/4 first 1
clock locked 24 first 8
clock shifted 25 first 8
~~~

A clock starts low. In `clock NAME LOW[/HIGH] [first NS]`, LOW is the
duration after a fall, HIGH the duration after a rise. HIGH defaults
to LOW, and the first rise defaults to LOW ns after time zero. Each
duration and the first rise must be positive. The pulse goes high at
1 ns, low at 5 ns, high at 49 ns, and so on.

Both registers begin at 8 ns. The register named miss samples at 8, 56,
104 ns and so on. It always falls in the 44 ns gap. The other register
moves 2 ns forward in the pulse cycle at each step. Once it catches up,
it sees two consecutive highs. Ordinary change traces show one rising
edge on its output. The capture report lists each sample.

~~~sh
./edgeweave capture examples/clock_walk.ew --register seen --signals pulse --phase sample --from 1000
~~~

~~~csv
time_ns,pulse
1008,0
1058,1
1108,1
1158,0
~~~

Pulse transitions land on odd nanoseconds and sample edges on even
ones. No coincidence rule is needed. To check the observed setup and
hold intervals, run through the end of the final hold window.

~~~sh
./edgeweave margins examples/clock_walk.ew --setup 1 --hold 1 --until 1159
~~~

The shifted register has a 1 ns minimum on both sides. This is a
deterministic digital experiment. It omits analog effects such as
metastability, and seeing two pulses still leaves many unseen.

## Replay a missed pulse

The [single-register version](../examples/pulse_sampler.ew) asks a
different question. Will this sampler see a high by 1,200 ns? This
uses a fixed deadline, so the 48 ns clock gets 25 samples and the
50 ns clock gets 24.

~~~sh
./edgeweave sweep examples/pulse_sampler.ew --delay tick=24:25 --delay tick.first=2:48:2 --signals seen --only-failures --stats
~~~

Expect exit 1 and 22 failing rows. Case 3 starts at 8 ns and samples
every 48 ns, missing all pulses. Case 27 uses the same offset with a
50 ns period and passes. Replay either case with a VCD.

~~~sh
./edgeweave run examples/pulse_sampler.ew --delay tick=24:25 --delay tick.first=2:48:2 --case 3 --vcd missed.vcd
./edgeweave run examples/pulse_sampler.ew --delay tick=24:25 --delay tick.first=2:48:2 --case 27 --vcd caught.vcd
~~~

The first axis sets **both** low and high durations. To vary the pulse
width while keeping its low time unchanged, use `--delay pulse.high=1:8`.
That also changes its period. See [delay sweeps](sweep.md) for rules
on simultaneous overrides.

## Check all 600 schedules

~~~sh
python3 tools/clock_study.py ./edgeweave
python3 tools/clock_study.py --emit 50 | ./edgeweave run - --quiet --stats
~~~

The [study](../tools/clock_study.py) measures 25 even periods from 24
through 72 ns. Each generated circuit runs 24 registers at the offsets
above. For each register the first 24 rising edges contribute to the
[raw rows](clock-study.csv). Some early starts have extra edges while
the last register finishes. Those edges are outside the count.
The 14,400 samples must match the pulse equation `(t - 1) % 48 < 4`
in both the built-in checks and the reconstructed change trace. The
second command emits one of these circuits with 576 checks.

There is also a counting test independent of the pulse equation. Label
the 24 even positions in a cycle 0 through 23, with 0 at 2 ns. Positions
0 and 1 see a high. For a period P, each sample advances P/2 positions
around the ring. Put `d = gcd(P/2, 24)`. A starting position can only
visit positions with the same remainder modulo d. Over 24 samples it
visits each of those positions d times.

| P in ns | d | High samples per start | Starts with no high | Total highs |
| --- | --- | --- | --- | --- |
| 46 | 1 | 2 | 0 | 48 |
| 48 | 24 | 0 or 24 | 22 | 48 |
| 50 | 1 | 2 | 0 | 48 |

At any sample number the 24 starts still occupy all 24 positions in
some order. Exactly two are high. This is why every period has the same
aggregate count, even when an individual register never sees a pulse.
