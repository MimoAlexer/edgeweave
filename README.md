# Edgeweave

Edgeweave is a native C++20 simulator for digital circuits. Describe a
circuit in a text file, drive it over time, check expected values and
save the waveform as CSV or Value Change Dump (VCD).

The event engine models 0, 1 and x on bits and packed words. It supports
combinational gates, edge-triggered registers, independent clocks, ROMs,
writable memory and reusable modules. A separate evaluator checks up to
64 input assignments at once for exhaustive combinational tests
and searches for shortest failures in clocked circuits. For fixed inputs,
it can classify the cycles reached from every binary storage state.

## First run

On Linux, use GNU Make and a C++20 compiler. Tests and release tools use
Python 3.9+ with its standard library. No network access or package downloads
are needed.

~~~sh
make -j2
./edgeweave check examples/counter.ew
./edgeweave run examples/counter.ew --vcd counter.vcd --stats
make test
~~~

The four-bit counter advances on rising edges, holds at 2 while its enable is
low, then wraps from 15 to 0 at 175 ns. In the CSV, q3 is the most significant
bit. Open the waveform in a VCD viewer to inspect transitions.

~~~text
time_ns,tick,en,q3,q2,q1,q0
0,0,1,0,0,0,0
5,1,1,0,0,0,1
10,0,1,0,0,0,1
15,1,1,0,0,1,0
20,0,1,0,0,1,0
25,1,0,0,0,1,0
~~~

## Experiments to reproduce

Run `make study` to check the examples, measurements and figures
against independent reference calculations. All results refer to the
digital timing model and the inputs described in each study.

| Experiment | Result |
| --- | --- |
| [One reading finds a fault. Seven locate it.](docs/diagnosis.md) | Three probes can distinguish all 666 pairs of cases. Any two probes leave at least five pairs unresolved. |
| [Two readings catch 24 errors](docs/serial.md) | On a six-stage register, choosing the largest group first took three observations. Reading at 31 and 35 ns caught every error. |
| [4,480 alarms, 3,360 wrong counts](docs/campaign.md) | Overall parity let the counter flag every pair before the next rise. In 1,120 cases the count stayed correct. |
| [Move two errors by 1 ns](docs/spacing.md) | The same pair of parity flips cost a count at 12 and 14 ns. Moving them to 13 and 15 ns let the counter recover. |
| [Same output, wrong address](docs/scan.md) | Of 508 disturbances in a four-cell RAM scanner, 12 never change the sampled output. Eight of those leave a permanent phase shift. |
| [A counter can be legal and still out of phase](docs/upsets.md) | One decoder restored the correct count after all 112 single-bit flips and lost it after all 336 double flips. |
| [A feedback path that almost halves each tick](docs/basins.md) | Increasing the gain from 64/128 to 65/128 cut the number of starts reaching zero from 65,536 to one. |
| [A smaller total and a larger peak](docs/bursts.md) | On a Gray-coded input, a mask placement cut transitions by 47.6% in one run but raised its peak from 106 to 329. |
| [A multiplier idle half the time](docs/switching.md#same-duty-cycle-different-switching) | Moving the mask to the inputs caused 48% more gate transitions on alternating samples, but 50% fewer in long bursts. |
| [One fixed-point overflow](docs/qproduct.md) | One product caused 75.9% of squared error over 65,536 pairs. Clipping corrected the sign, then rounding cut the remaining total by 73.8%. |
| [Two ways to miss a signed average](docs/midpoint.md) | Both shortcuts miss on 25% of signed byte pairs. Adding first makes each error 128 times as large. |
| [The same 50% chance of a high](docs/histories.md) | Changing how often an input repeats made a counter fault about 290 million times as likely in 32 samples. |
| [Every majority decision in one stream](docs/cover.md) | Just 16 of 1,024 ten-bit streams test all eight three-bit patterns. The search found the first one, 0001011100. |
| [A button held for 32 samples](docs/verify.md) | A single failing sequence among 4,294,967,296 binary histories was found in 64 state transitions. |
| [Sampling a 4 ns pulse](docs/clocks.md) | At 48 ns, 22 of 24 offsets miss every pulse. At 50 ns, all 24 offsets catch two. Each grid has 48 high samples. |
| [Moving one output probe](docs/probe-study.md) | With carry observed, moving the other probe from bit 7 to bit 4 cut the minimum test count from 15 to 9. Both choices expose 109 faults, with 97 in common. |
| [Testing an eight-bit adder](docs/fault-study.md) | Watching only the carry requires 17 tests to detect 97 faults. Watching the full sum reveals 185 faults in just four tests. |
| [What a register samples](docs/capture.md) | In 131,072 of 524,288 samples, a wire was high at sampling and low on either side. |
| [Three buffers in reverse](docs/pulse-study.md) | A 50 ns pulse disappeared when the same three buffers were reversed. |
| [A selector with both inputs high](docs/hazard-study.md) | A register still captured 0 in 2,730 of 54,925 timing cases. A redundant term prevented all of them. |
| [Two correct binary adders](docs/carry-study.md) | With unknown inputs, one adder lost known bits on 5,699,750 of 43,046,721 pairs. The other lost none. |
| [Timing every eight-stage chain](docs/timing.md#check-every-eight-stage-buffer-and-inverter-chain) | The timing report matched all 512 simulated transitions. Only two of 256 paths reached the 72 ns upper bound. |

To see a signal change twice during the same clock edge, compare the
settled waveform with the three capture phases.

~~~sh
./edgeweave run examples/hidden.ew
./edgeweave capture examples/hidden.ew --register seen --only-hidden
~~~

## See the timing

~~~sh
./edgeweave run examples/pulse.ew --vcd pulse.vcd --quiet
./edgeweave wave pulse.vcd
~~~

~~~console
0..34 ns    1 ns per column
           0         10        20        30
           |....:....|....:....|....:....|....
request   |_____--___---_______-----__________|
filtered  |xxx__________---_______-----_______|
sampled   |____________--------________----___|
_ low   - high   x unknown   * mixed
~~~

The pulse at 5 ns is shorter than the buffer delay. It never reaches
filtered. The flip-flop samples it at 6 ns and delivers it at 12 ns.

## Write a circuit

Save this as toggle.ew, then run the command below it. A rising edge captures
the old inverted Q. The output toggles every 10 ns and has a 20 ns period.

~~~text
clock tick 5
gate next NOT q
dff q next tick init 0
probe tick q
expect 5 q 1
expect 15 q 0
until 20
~~~

~~~sh
./edgeweave run toggle.ew --vcd toggle.vcd
~~~

~~~text
time_ns,tick,q
0,0,0
5,1,1
10,0,1
15,1,0
20,0,0
~~~

The [language guide](docs/language.md) covers every statement, timing rule and
gate. The [implementation notes](docs/engineering.md) explain scheduling,
validation, test oracles and benchmark measurements.

## Explore the examples

| Goal | Starting point |
| --- | --- |
| Run a program that sums 6 through 1 | [Two-register processor](docs/processor.md) |
| Assemble and inspect a byte program | [Assembler and disassembler](docs/assembly.md) |
| Load a program or patch memory | [ROM and RAM images](docs/memory.md#load-a-memory-image) |
| Inspect simultaneous reads and writes | [Four-entry FIFO](docs/memory.md#queue-example) |
| Reuse one definition for eight adder stages | [Modules and internal probes](docs/modules.md) |
| Swap a one-bit cell across four positions | [Load separate module files](docs/modules.md#separate-module-files) |
| Prove a four-cycle shift-and-add multiplier | [A clocked multiplier](docs/qproduct.md#a-clocked-multiplier) |
| Check two signed temperature thresholds | [Thermostat with hysteresis](docs/words.md#signed-comparisons-and-shifts) |
| Try an eight-bit ALU and uncertain carries | [Bits and buses](docs/words.md) |
| Supply reusable inputs and expected outputs | [Vector files](docs/vectors.md) |
| Run independent scenarios in parallel | [Regression suites](docs/vectors.md#run-a-suite) |
| Identify the faulty bit and time | [Pairwise diagnosis and probe choice](docs/diagnosis.md) |
| Find a minimum observation schedule | [Exact sample selection and passive replay](docs/serial.md) |
| Measure how soon disturbed bits reach an alarm | [Timed error campaigns](docs/campaign.md) |
| Flip bits at chosen times | [Injection order and correction intervals](docs/spacing.md) |
| Replay two starting words, including hidden RAM | [State overrides and paired event traces](docs/scan.md) |
| Test exact recovery after storage errors | [Counter phase and transient upsets](docs/upsets.md) |
| Find all cycles or prove convergence from every binary start | [Basins and orbits](docs/basins.md) |
| Find a shortest input sequence to a state | [Reachability and replay](docs/reach.md) |
| Check unknown outputs against binary completions | [Unknown propagation](docs/xprop.md) |
| Measure which faults an existing test file exposes | [CSV coverage](docs/faults.md#grade-an-existing-vector-file) |
| Find a provably smallest set of test inputs | [Exact selection](docs/faults.md#prove-a-minimum) |
| Test stuck wires and generate a compact suite | [Fault coverage](docs/faults.md) |
| Generate exhaustive vectors and replay differences | [Truth tables and equivalence](docs/truth.md) |
| Compare two clocked implementations | [Shortest counterexamples](docs/clocked.md) |
| Count all passing, incomplete and failing histories | [Exact counts and input persistence](docs/histories.md) |
| Generate one passing test for all sampled rules | [Shortest covering sequence](docs/cover.md) |
| Check all reachable sampling edges | [State verification and shortest replay](docs/verify.md) |
| Check a bus when its register accepts a transfer | [Sampled checks](docs/sampled.md) |
| Check deadlines after each request | [Triggered responses](docs/language.md#triggered-responses) |
| Extract a bus at each clock edge | [Trace sampling](docs/sampling.md) |
| Inspect a waveform in a terminal | [Text waveform view](docs/traces.md#terminal-waveforms) |
| Check a rolling limit on simultaneous toggles | [Sliding intervals](docs/bursts.md#window-rules) |
| Count transitions inside gates, registers and RAM | [Switching by bit and load pin](docs/switching.md) |
| Find a transient and measure pulse widths | [Trace comparison and activity](docs/traces.md) |
| Trace a signal's drivers or loads | [Logic cones in DOT and JSON](docs/cones.md) |
| Compare inertial and transport delays | [Pulse filtering](docs/pulse-study.md#three-delay-models) |
| Change duty cycle and starting phase | [Clock waveforms and pulse capture](docs/clocks.md) |
| Vary delays and measure which glitches get through | [Delay sweeps](docs/sweep.md) |
| Follow the longest declared delay | [Timing paths](docs/timing.md) |
| Track rising and falling edges through gates | [Directional timing and 256-path experiment](docs/timing.md#separate-rising-and-falling-paths) |
| See the exact values present when a register samples | [Capture phases](docs/capture.md) |
| Measure setup and hold gaps at a register | [Observed pin timing](docs/margins.md) |
| Inspect a two-clock handshake | [Clock-domain crossings](docs/crossings.md) |

The [recipe collection](docs/recipes.md) gives commands and expected
results for each workflow. Here are two quick experiments.

~~~sh
./edgeweave run examples/sum_cpu.ew --vcd sum_cpu.vcd --stats
./edgeweave equiv examples/add8.ew examples/ripple8.ew --stats
~~~

The processor halts at 197 ns with 21 in register A. The comparison checks
the nested ripple adder against a nine-bit ADD over all 65,536 input pairs.

## Commands

~~~text
edgeweave check FILE [--storage] [--state BITS] [--set NAME=BITS] [--flip NS:MASK] [--vectors CSV] [--signals a,b] [--delay ...] [--case INDEX]
edgeweave run FILE [--state BITS] [--set NAME=BITS] [--flip NS:MASK] [--vectors CSV] [--observe CSV] [--signals a,b] [--delay ...] [--case INDEX] [--until NS] [--vcd PATH] [--quiet] [--stats] [--max-slots N]
edgeweave sweep FILE --delay SIGNAL=START:STOP[:STEP] [--delay ...] [--signals a,b] [--vectors CSV] [--from NS] [--until NS] [--min-pulse NS] [--reject-x] [--max-cases N] [--max-slots N] [--only-failures] [--quiet] [--stats]
edgeweave suite FILE VECTORS.csv [MORE.csv ...] [--delay ...] [--case INDEX] [--jobs N] [--until NS] [--max-slots N] [--quiet] [--stats]
edgeweave compare EXPECTED ACTUAL [--signals a,b] [--from NS] [--until NS] [--quiet] [--stats]
edgeweave sample TRACE [--signals a,b] [--from NS] [--until NS] [--relative] [--every NS | --clock NAME [--edge rising|falling|change] [--before]] [--when NAME] [--max-rows N] [--quiet] [--stats]
edgeweave wave TRACE [--signals a,b] [--from NS] [--until NS] [--width N] [--quiet] [--stats]
edgeweave activity TRACE [--signals a,b] [--from NS] [--until NS] [--reject-x] [--min-pulse NS] [--quiet] [--stats]
edgeweave campaign FILE --times START[:END[:STEP]] [--bits a,b] [--signals y,z] [--vectors CSV] [--until NS] [--delay ...] [--case INDEX] [--fail-on-difference] [--fail-on-check] [--detect-within NS] [--minimum-samples | --distinguish [--pair-scope SCOPE] [--require-unique] [--max-pairs N]] [--max-intervals N] [--max-trials N] [--max-slots N] [--max-work N] [--max-changes N] [--quiet] [--stats]
edgeweave switching FILE [--signals a,b | --gates] [--group kind|node|total] [--both-phases] [--vectors CSV] [--from NS] [--until NS] [--delay ...] [--case INDEX] [--budget N] [--window NS [--peak-budget N] [--max-window-entries N]] [--reject-x] [--top N] [--max-slots N] [--quiet] [--stats]
edgeweave basins FILE [--set NAME=BITS ...] [--states | --cycles | --orbit BITS|initial | --upsets BITS|initial | --replay-upset SOURCE:FLIPPED] [--weight N] [--details] [--recover-within N] [--max-trials N] [--converge BITS] [--max-states N] [--max-work N] [--quiet] [--stats]
edgeweave histories FILE --depth N [--inputs a,b | --fixed] [--ternary] [--max-cases N] [--max-states N] [--max-transitions N] [--quiet] [--stats]
edgeweave verify FILE [--cover] [--inputs a,b | --fixed] [--ternary] [--depth N] [--max-cases N] [--max-states N] [--max-transitions N] [--quiet] [--stats]
edgeweave reach FILE --target NAME=PATTERN [--target ...] [--inputs a,b | --fixed] [--ternary] [--depth N] [--max-cases N] [--max-states N] [--max-transitions N] [--quiet] [--stats]
edgeweave faults FILE [[--inputs a,b] [--ternary] | --vectors CSV] [--signals y,z] [--sites x,y] [--max-cases N] [--compact | --minimum | --only-undetected] [--fail-on-undetected] [--max-work N] [--quiet] [--stats]
edgeweave xprop FILE [--inputs a,b] [--signals y,z] [--max-cases N] [--examples | --replay] [--limit N] [--quiet] [--stats] [--fail-on-loss]
edgeweave truth FILE [--inputs a,b] [--signals y,z] [--ternary] [--max-cases N] [--quiet] [--stats]
edgeweave equiv LEFT.ew RIGHT.ew [--inputs a,b] [--signals y,z] [--ternary] [--max-cases N] [--limit N] [--replay] [--quiet] [--stats]
edgeweave equiv LEFT.ew RIGHT.ew --clocked [--left-state BITS] [--right-state BITS] [--inputs a,b | --fixed] [--signals y,z] [--depth N] [--ternary] [--max-cases N] [--max-states N] [--max-transitions N] [--replay] [--quiet] [--stats]
edgeweave cone FILE [--signals a,b] [--fanout] [--captures] [--through-registers] [--depth N] [--max-nodes N] [--format dot|json] [--quiet] [--stats]
edgeweave timing FILE [--signals a,b] [--delay ...] [--case INDEX] [--captures] [--edges] [--budget NS] [--top N] [--quiet] [--stats]
edgeweave capture FILE --register Q [--signals a,b] [--phase all|prior|sample|settled] [--only-hidden] [--fail-on-hidden] [--vectors CSV] [--from NS] [--until NS] [--delay ...] [--case INDEX] [--max-slots N] [--quiet] [--stats]
edgeweave margins FILE [--signals q1,q2] [--setup NS] [--hold NS] [--reject-x] [--allow-incomplete] [--only-failures] [--vectors CSV] [--until NS] [--delay ...] [--case INDEX] [--max-slots N] [--quiet] [--stats]
edgeweave crossings FILE [--from CLOCK] [--to CLOCK] [--signals q1,q2] [--min-stages N] [--fail-on-crossing] [--quiet] [--stats]
edgeweave asm8 PROGRAM.asm
edgeweave disasm8 IMAGE.hex
edgeweave --help
edgeweave --version
~~~

The sampling, wave, comparison and activity tools accept [CSV and VCD traces](docs/traces.md#vcd-input).
Use a single dash to read one input from standard input. The end time
is inclusive. For an event simulation with a periodic clock, supply an
explicit end, a finite check window or a vector file. State searches
can exhaust the graph without an explicit end.
Otherwise the default end is the latest drive or expectation, or zero. **Set an end time to see delayed outputs beyond the last stimulus.**

| Option | Behavior |
| --- | --- |
| --library PATH | Add a file of [module definitions](docs/modules.md#separate-module-files) to any netlist command. Repeat to combine files. For equiv, scope a file with --left-library or --right-library. |
| --image NAME=PATH | Load a local memory image. Repeat for distinct memories. Use --left-image or --right-image with equiv. |
| --flip NS:MASK | Schedule one [storage upset](docs/spacing.md#try-a-timed-flip) by packed mask or physical bit names. Repeat to schedule more. |
| --state BITS | Override all register and RAM initialization in [event replays and state searches](docs/scan.md#using-starting-words-with-other-circuits). Use check --storage for the layout. |
| --set NAME=BITS | Set an initial input value. Repeat for other inputs or disjoint slices. |
| --delay NAME=N | Override a delay for run, check, timing, margins, capture, campaign, switching or suite. Use [ranges and --case](docs/sweep.md#replay-a-case) for one sweep configuration. |
| --signals a,b | On run and check, replace the probe list with the selected names or slices. |
| --vectors CSV | Apply timed drives and expectations. With faults, grade an [existing test suite](docs/faults.md#grade-an-existing-vector-file). |
| --until NS | Override the end time. A run cannot skip an expectation. |
| --vcd PATH | Write a deterministic waveform of the selected probes to a regular file. |
| --quiet | Suppress CSV while continuing to check expectations and write requested traces. |
| --stats | Report event counts, RAM bit samples and queue size on standard error. |
| --max-slots N | Abort before visiting more than N distinct simulation times, including zero. |

Exit status 0 means success, 1 means a failed check, difference or missed reachability target, and 2
means an input, command, I/O or execution error. The check command validates
structure and any declared horizon. Use run for a supplied stimulus or
[verify](docs/verify.md) for a state search over sampled rules.

VCD files are staged beside their destination and replaced after a complete
run, including one with failed expectations. Choose a separate file for each
stream. A shell can truncate a redirection target before launching Edgeweave.

## Examples and verification

| Command | What to inspect |
| --- | --- |
| ./edgeweave run examples/adder.ew | All eight Boolean rows of a full adder |
| ./edgeweave run examples/counter.ew | Enable changes on rising edges and modulo-16 rollover |
| ./edgeweave run examples/crossing.ew | Two clocks rising together at 15 and 45 ns |
| ./edgeweave run examples/controls.ew | Falling-edge capture, enable, reset and delayed output |
| ./edgeweave run examples/pulse.ew | A 2 ns pulse rejected by a 3 ns buffer and captured by a DFF |
| make demo | CSV on stdout, a payment witness and waveforms under build/ |
| make test | Black-box truth, delay, validation, timing, trace and demo tests |
| make sanitize | Separate GCC AddressSanitizer and UndefinedBehaviorSanitizer build and tests |
| make study | Reproduce twenty-two digital logic experiments, including the checked-in data and figures |
| make probe-study | Rerun all 511 native output-selection searches and compare the CSV and chart |
| make bench | Five self-checking end-to-end benchmarks |
| make verify-release | Build a source archive in dist/, extract, rebuild, test and repack it |
| make verify-all | Include every native output-subset search in the clean release check |

## Model limits

Words are limited to 65,536 bits and a design can expand to 2,000,000
primitive nodes. Additional [module expansion limits](docs/modules.md#expansion-limits) apply to instances. A DFF clock must be a single primary input bit or periodic
clock. Each bit has one driver. Delays use integer nanoseconds. This is a
functional timing model. The margins command measures simulated gaps
against user-selected thresholds. It does not predict metastability or
model analog behavior, drive strength or tri-state resolution. The
netlist language covers a subset of digital logic, with its own syntax.
