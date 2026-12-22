# Circuit recipes

Run these commands from the project directory after building Edgeweave.

## Simulate a datapath

The [packed counter](../examples/counter_word.ew) implements the same circuit
with one four-bit register. The [eight-bit ALU](../examples/alu.ew) adds,
subtracts, ANDs or XORs two inputs. Its test vectors cover wraparound,
partially known carries and an unknown operation selector.

~~~sh
./edgeweave run examples/counter_word.ew > count.csv
./edgeweave activity count.csv --signals q --until 180 --reject-x
./edgeweave run examples/alu.ew --vectors examples/alu.csv --vcd alu.vcd --stats
~~~

Use [bits and buses](words.md) to learn how packing, slices,
arithmetic and delays work. Each bus appears as a single column and a
single VCD vector. Trace tools can compare or measure its individual bits.

## Locate a fault that disappears into another history

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:20:4 --until 40 --signals 'serial,q[3:2]' --distinguish --require-unique --stats > locate.csv
./edgeweave run examples/serial6.ew --until 40 --observe locate.csv --quiet --stats
~~~

[All 37 cases have different readings](diagnosis.md) at the seven
selected times. Removing bit 2 leaves five pairs unresolved.

## Find two observations that catch 24 errors

~~~sh
./edgeweave campaign examples/serial6.ew --times 0:3 --minimum-samples --stats > plan.csv
./edgeweave run examples/serial6.ew --observe plan.csv --stats
./edgeweave run examples/serial6.ew --observe plan.csv --flip '0:q[3]' --stats
~~~

The final command exits 1 at the 35 ns check.
[Change the number of pins](serial.md) and compare the minima.

## Test an alarm deadline

~~~sh
./edgeweave campaign examples/guard8.ew --state 001000000 --bits 'q[5],ext' --times 0:4 --until 25 --signals alarm --detect-within 5 --stats
./edgeweave campaign examples/guard8.ew --state 001000000 --bits 'q[5],ext' --times 0:4 --until 25 --signals phase --stats
~~~

Every trial trips the alarm at 5 ns. Only half change the decoded count.
[Replay the three cases](campaign.md) and inspect the VCDs.

## Cross a correction edge

~~~sh
./edgeweave run examples/phase7.ew --flip '12:q[4]' --flip '14:q[5]' --until 27 --vectors examples/spacing12.csv
./edgeweave run examples/phase7.ew --flip '13:q[4]' --flip '15:q[5]' --until 27 --vectors examples/spacing13.csv
~~~

Both runs end with a zero syndrome. Only the second keeps the right
count. [Check the capture](spacing.md) and vary the clock-to-Q delay.

## Replay a hidden address error

~~~sh
./edgeweave check examples/scan4.ew --storage
./edgeweave basins examples/scan4.ew --replay-upset 0001010:1001010 --stats
./edgeweave equiv examples/scan4.ew examples/scan4.ew --clocked --signals echo --right-state 1001010 --stats
~~~

The [scanner](scan.md) remains two positions ahead with the same output
on every edge. Selecting the address along with the output exposes it.

## Check recovery after a storage error

~~~sh
./edgeweave basins examples/phase7.ew --upsets initial --recover-within 1 --stats
./edgeweave basins examples/phase7.ew --upsets initial --weight 2 --details > pairs.csv
./edgeweave basins examples/phase7.ew --upsets initial --image mask=examples/trust.hex --stats
~~~

The [phase test](upsets.md) checks all 112 single-bit and 336 double-bit
errors. Changing just the correction table changes the result even
though the clean cycle is identical.

## Check whether a shrinking signal settles

~~~sh
./edgeweave basins examples/spiral.ew --converge 0000000000000000
./edgeweave basins examples/spiral.ew --set gain=01000001 --orbit initial
./edgeweave run examples/spiral.ew --vectors examples/spiral65.csv --until 23 --vcd spiral.vcd
~~~

At gain 64/128 every start reaches zero. At 65/128 the example repeats
a square every four ticks. The [basin report](basins.md) explains why
this happens and lists every loop, including the loop on the axes.

## Compare peaks and whole-cycle totals

~~~sh
./edgeweave switching examples/mask_output.ew --vectors examples/mask_gray.csv --gates --group total --window 1
./edgeweave switching examples/mask_inputs.ew --vectors examples/mask_gray.csv --gates --group total --window 1
~~~

The peak rises from 106 to 329 while the total nearly halves.
[Change the interval width](bursts.md) to see where the ordering reverses.

## Count hidden toggles and compare two multiplier layouts

~~~sh
./edgeweave switching examples/hidden.ew --gates --both-phases --budget 6
./edgeweave switching examples/mask_output.ew --vectors examples/mask_bursts.csv --gates --group total
./edgeweave switching examples/mask_inputs.ew --vectors examples/mask_bursts.csv --gates --group total
~~~

The sampling phase reveals six XOR transitions. The multiplier pair
shows how a circuit with the same function and gate count can switch
less often. A [shift of the starting offset](switching.md#same-duty-cycle-different-switching)
can reverse the result.

## Check a fixed-point product and a shift-and-add multiplier

~~~sh
./edgeweave run examples/qproduct.ew --vectors examples/qproduct.csv --vcd qproduct.vcd
./edgeweave run examples/serial_mul.ew --vectors examples/serial_mul.csv --vcd serial_mul.vcd
./edgeweave verify examples/serial_mul.ew --stats
~~~

The [signed example](qproduct.md) shows why −1 times −1 can wrap to −1.
The [clocked design](qproduct.md#a-clocked-multiplier) checks results,
latency and ready signaling under every binary request sequence.

## Average two signed readings

~~~sh
./edgeweave run examples/midpoint.ew --vectors examples/midpoint.csv --vcd midpoint.vcd
./edgeweave run examples/thermostat.ew --vectors examples/thermostat.csv
./edgeweave verify examples/thermostat.ew --cover
~~~

The [midpoint](midpoint.md) compares five rounding circuits, including a
case whose sign can be recovered despite an unknown input. The separate
[thermostat](words.md#signed-comparisons-and-shifts) checks two signed
thresholds at clock edges.

## Run a program

The [two-register processor](../examples/sum_cpu.ew) uses one ROM for
instructions and another for decoding. It adds the integers 6 through 1
and stops with 21 in register A. The [walkthrough](processor.md)
includes the instruction set, the register trace and a second program.

~~~sh
./edgeweave run examples/sum_cpu.ew --vcd sum_cpu.vcd --stats
./edgeweave timing examples/sum_cpu.ew --captures --top 3
~~~

To load a different byte program, run the [programmable CPU](processor.md#reprogram-without-editing-the-circuit).
This program exercises underflow and a taken branch. It halts at 57 ns with
A equal to 5 and B equal to 255.

~~~sh
./edgeweave run examples/cpu.ew --image instruction=examples/skip.hex --vectors examples/skip.csv --quiet --stats
~~~

To write a program with labels and inspect the assembled image, use the
[assembly tools](assembly.md). The triangular sum wraps to 20, then ADD
and XOR leave 4 in A at the halt.

~~~sh
./edgeweave asm8 examples/triangle.asm > triangle.hex
./edgeweave disasm8 triangle.hex
./edgeweave run examples/cpu.ew --image instruction=triangle.hex --vectors examples/triangle.csv --until 745 --quiet --stats
~~~

## Find a lost carry

~~~sh
./edgeweave xprop examples/unknown_carry.ew --examples
make study
~~~

The [two-bit example](xprop.md) reports two input pairs where the
carry should be known. The [full experiment](carry-study.md) explores
all 43,046,721 ternary pairs for each eight-bit adder.

## Replace every instance of a cell

~~~sh
./edgeweave equiv examples/library_adder.ew examples/library_adder.ew \
  --library examples/lib/word.ew \
  --left-library examples/lib/cell_or.ew \
  --right-library examples/lib/cell_xor.ew --stats
~~~

This checks all 512 binary inputs. Add --ternary --limit 1 to find the
first input with a lost carry. The [module guide](modules.md#separate-module-files)
explains how shared and per-side definitions fit together.

## Compare decimal counters

~~~sh
./edgeweave equiv examples/bcd.ew examples/bcd_rom.ew --clocked --stats
~~~

These [clocked designs](clocked.md) agree on all 40 binary transitions.
An optional one-word patch demonstrates a rollover failure at 38 ns.

## Change input persistence

~~~sh
./edgeweave histories examples/button_memory.ew --image freeze=examples/wrap.hex --image flip=examples/fair.hex --depth 32 --quiet --stats
./edgeweave histories examples/button_memory.ew --image freeze=examples/wrap.hex --depth 32 --quiet --stats
~~~

Both inputs are equally likely to be high on any given edge. The
[exact history counts](histories.md) show how a tendency to repeat
amplifies a fault that needs 32 consecutive highs.

## Exercise all patterns in one stream

~~~sh
./edgeweave verify examples/serial_majority.ew --cover --stats > stream.csv
./edgeweave run examples/serial_majority.ew --vectors stream.csv --until 95 --quiet --stats
~~~

Ten bits visit eight overlapping three-bit windows. See
[generating a shortest passing stream](cover.md) for the proof and
an independent enumeration.

## Find a shortest failing input

~~~sh
./edgeweave verify examples/debounce.ew --stats
./edgeweave verify examples/debounce.ew --image freeze=examples/wrap.hex --stats > button.csv
./edgeweave run examples/debounce.ew --image freeze=examples/wrap.hex --vectors button.csv --until 315 --vcd button.vcd
~~~

The patched design and its replay both exit with 1. Holding
the button high for 32 samples rolls the count back to zero. See
[the experiment](verify.md) for the search and counting method.

## Search for a payment

~~~sh
./edgeweave reach examples/vending.ew --target vend=1 --target credit=000 --stats > payment.csv
./edgeweave run examples/vending.ew --vectors payment.csv --until 25 --vcd vend.vcd --stats
~~~

The [reachability search](reach.md) finds a payment of one, two and
two units. The machine clears the credit and dispenses at 25 ns. The
second command replays the payment and checks both outputs at each step.

## Draw the counter feedback

~~~sh
./edgeweave cone examples/counter.ew --signals q1 --stats > q1.dot
./edgeweave cone examples/counter.ew --signals q1 --fanout --format json
~~~

The [logic cone](cones.md) driving q1 contains six primitive nodes and
six edges. The second command follows q1 toward the next counter bits.

## Try a FIFO

The [four-entry FIFO](../examples/fifo.ew) uses a writable register bank.
At 45 ns it rejects a push while full. At 55 ns it pops the oldest item
and stores a new one at the same address. See the [memory guide](memory.md)
for read timing and writes with uncertain inputs.

~~~sh
./edgeweave run examples/fifo.ew --vcd fifo.vcd --stats
./edgeweave timing examples/fifo.ew --captures --signals 'front[1]'
~~~

## Reuse one design with different data

The same four-stage register has two ready-to-run scenarios. The first holds
a value while its input changes. The second follows an unknown bit until it
shifts out of the register. The generated CSV can replay the first test.

~~~sh
./edgeweave suite examples/shift.ew examples/hold.csv examples/unknown.csv --jobs 2 --stats
./edgeweave run examples/shift.ew --vectors examples/hold.csv > capture.csv
./edgeweave run examples/shift.ew --vectors examples/unknown.csv --vcd unknown.vcd
./edgeweave run examples/shift.ew --vectors capture.csv --quiet --stats
~~~

The first column gives time in nanoseconds. Bare primary inputs drive the
circuit. Other columns check expected values. Leave a cell empty to skip its
action. See the [vector guide](vectors.md) for overrides and replay limits.

## Turn 65,536 additions into four tests

~~~sh
./edgeweave faults examples/ripple8.ew --compact --stats > four.csv
./edgeweave run examples/ripple8.ew --vectors four.csv --quiet --stats
./edgeweave faults examples/ripple8.ew --only-undetected
~~~

The tests check 36 result bits. Together they expose the same 185 single
stuck-at faults that the exhaustive input sweep exposes. The [adder study](fault-study.md)
explains why the remaining three faults are invisible and why three tests
cannot suffice. The [faults command](faults.md) also accepts slices and
individual internal wires.

## Compare probe positions

~~~sh
./edgeweave faults examples/ripple8.ew --signals 'result[8],result[7]' --minimum --stats --quiet
./edgeweave faults examples/ripple8.ew --signals 'result[8],result[4]' --minimum --stats > nine.csv
./edgeweave run examples/ripple8.ew --vectors nine.csv --quiet --stats
~~~

The minima are 15 and 9 respectively. See [where to place the second probe](probe-study.md)
for the 97 faults shared by both arrangements.

## Generate a truth table

[Three voters](../examples/majority.ew) produce a definite result whenever
two known inputs agree. Include unknown inputs to get all 27 combinations.
The [truth-table guide](truth.md) covers selection, limits and replay.

~~~sh
./edgeweave truth examples/majority.ew --ternary --stats > votes.csv
./edgeweave run examples/majority.ew --vectors votes.csv --quiet --stats
~~~

## Find an input that distinguishes two circuits

The [MUX voter](../examples/majority_mux.ew) agrees with the first voter on
all eight binary assignments. The second command below adds unknown inputs
and intentionally returns 1. It finds two differences, at x00 and x11.

~~~sh
./edgeweave equiv examples/majority.ew examples/majority_mux.ew --stats
./edgeweave equiv examples/majority.ew examples/majority_mux.ew --ternary --stats
~~~

The [comparison guide](truth.md#compare-two-designs) shows how to
replay just the failures through the event-driven simulator.

## Check a time interval

The [window demo](../examples/windows.ew) follows a pulse through a register
and a delayed buffer. Its checks cover startup, arrival and return to zero.

~~~sh
./edgeweave run examples/windows.ew --stats
~~~

An always check must hold for the full interval. An eventually check needs
one match. A known check rejects any unknown bit. The [language guide](language.md)
explains masks and inclusive boundaries.

## Find an unexpected pulse

The hazard demo feeds one OR gate with a signal and a delayed copy of its
inverse. The low pulse on y lasts from 5 ns up to the transition at 8 ns.
An inertial buffer removes the pulse at stable.

~~~sh
./edgeweave run examples/hazard.ew --vcd hazard.vcd > observed.csv
./edgeweave compare examples/hazard_ideal.csv observed.csv --signals stable --stats
./edgeweave compare examples/hazard_ideal.csv observed.csv
~~~

The first comparison passes. The last one intentionally returns 1 and shows
the exact differing samples.

~~~csv
signal,start_ns,end_ns,expected,actual
y,5,7,1,0
~~~

To check a run without a reference file, measure complete pulse widths
and reject residual unknowns after startup.

~~~sh
./edgeweave activity observed.csv --signals y,stable --until 20
./edgeweave activity observed.csv --from 4 --until 20 --reject-x --min-pulse 3
~~~

The [trace guide](traces.md) explains which pulses can be measured,
how to clip time windows and how to compare files with different column orders.

## Reverse the order of three buffers

~~~sh
./edgeweave timing examples/buffer_order.ew --signals ordered,reversed
./edgeweave run examples/buffer_order.ew --vectors examples/pulse_train.csv --signals ordered,reversed
./edgeweave run examples/pulse_train.ew --vcd pulses.vcd --quiet
./edgeweave activity pulses.vcd --from 14 --signals pulse,t3,i3,flat,mismatch
~~~

The first two commands show equal path delays with a 50 ns output
difference. The last two compare three delay models. The
[buffer study](pulse-study.md) explains how early filtering changes
the pulse widths reaching the final stage.

## Catch a glitch at a clock edge

~~~sh
./edgeweave run examples/mux_hazard.ew --vcd handoff.vcd --quiet
./edgeweave wave handoff.vcd --from 35 --until 64 --width 30 --signals select,mux,safe,sampled,guarded
./edgeweave sweep examples/mux_hazard.ew --delay mux=0:12 --delay tick=40:64 --signals mux,sampled,guarded --from 30 --stats > grid.csv
~~~

A seven-nanosecond dip reaches the register in 56 of the 325 combinations.
The protected register stays high. See [how to read the CSV](sweep.md) and
[the full experiment](hazard-study.md).

## Trace a delay back to its source

The [pipeline](../examples/pipeline.ew) launches data at 10 ns. The source
register takes 2 ns, the adder takes 4 ns, the shift takes 1 ns and the
multiplexer takes 2 ns. The new data arrives at the next register at 19 ns.
Compare the structural path calculation with the simulation.

~~~sh
./edgeweave timing examples/pipeline.ew --captures --signals out --budget 9 --stats
./edgeweave run examples/pipeline.ew --vcd pipeline.vcd
~~~

For gates with different rise and fall delays, compare the two paths
directly and confirm each output change.

~~~sh
./edgeweave timing examples/edge_path.ew --edges --signals straight,inverted
./edgeweave run examples/edge_path.ew
~~~

Both transitions of straight take 11 ns. The rising edge of inverted
takes 16 ns and its falling edge takes 6 ns.

The [timing guide](timing.md) covers path selection, clock domains,
budgets and the limits of structural analysis.

## See a change between recorded states

~~~sh
./edgeweave run examples/hidden.ew
./edgeweave capture examples/hidden.ew --register seen --only-hidden
./edgeweave capture examples/hidden.ew --register seen --phase sample --signals d,skew
~~~

The first trace keeps skew at zero. The second shows it was high at
sampling at 2, 6 and 14 ns. Use [capture](capture.md) to inspect all
three phases or export a single phase for analysis.

## Inspect what happens at a register edge

~~~sh
./edgeweave run examples/margins.ew --signals tick,d,launch,skew,flag
./edgeweave margins examples/margins.ew --signals guarded --setup 3 --hold 4 --until 58 --stats
~~~

At 6 ns the flag captures a 1 while the settled XOR output reads 0.
The guarded register has 8 ns of setup time and 4 ns of hold time.
The [margin guide](margins.md) explains the two settle phases and
compares three capture paths.

## Catch an invalid word at the transfer edge

~~~sh
./edgeweave run examples/transaction.ew --stats
./edgeweave capture examples/transaction.ew --register word --only-hidden
./edgeweave run examples/transaction.ew --delay arrived=3 --quiet --stats
~~~

The last command deliberately delays the request by 1 ns. It exits
with status 1. Four checks fail, including the requirement that the
payload be known when the register accepts it. See the
[transaction walkthrough](sampled.md).

## Change the phase of a sampling clock

~~~sh
./edgeweave run examples/clock_walk.ew --signals miss,seen
./edgeweave capture examples/clock_walk.ew --register seen --signals pulse --phase sample --from 1000
./edgeweave margins examples/clock_walk.ew --setup 1 --hold 1 --until 1159
~~~

Two registers start sampling at 8 ns. The one sampling every 48 ns
stays low. The other, sampling every 50 ns, first sees a 1 at 1,058 ns.
[Reproduce all 600 schedules](clocks.md) and replay a failed case.

## Follow a request across two clocks

The [round-trip handshake](../examples/handshake.ew) transfers a request and
its acknowledgement in opposite directions. A request sent while the first
is outstanding is ignored. The receiving side sees pulses at 15 and 45 ns.

~~~sh
./edgeweave crossings examples/handshake.ew --min-stages 2 --stats
./edgeweave run examples/handshake.ew --vcd handshake.vcd --stats
~~~

The rule `respond rising busy 1 12 accepted 1` requires each new request
to reach the receiver within 1 to 12 ns. The three [response rules](language.md#triggered-responses)
fire twice each. Look for `triggers=6 checks=18 failures=0` in the statistics.

The [crossings guide](crossings.md) explains the structural checks and
their limits. The simulator does not predict metastability.

