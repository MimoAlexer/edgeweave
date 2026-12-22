# Netlist language

Each nonempty line is one statement. Whitespace separates fields. A hash mark
starts a comment anywhere on the line. Directives are lowercase, gate names
uppercase and signal names case sensitive. Identifiers match
`[A-Za-z_][A-Za-z0-9_]*` except the CSV column name time_ns. Forward references
are allowed. A named signal has exactly one declaration.

In the syntax below, BITS is a string of 0, 1 or x, most significant bit
first. Names can include [bus declarations and bit selections](words.md). NS is a decimal integer from 0 through
18446744073709551615. Times are in nanoseconds. Brackets denote optional
syntax and are never typed.

~~~text
input NAME BITS
const NAME BITS
clock NAME LOW[/HIGH] [first NS]
gate NAME OP ARG... [after DELAY [MODE]]
rom NAME ADDRESS WORD0 WORD1 ... [after DELAY [MODE]]
ram Q READ_ADDR WRITE_ADDR DATA ENABLE CLOCK init WORD0 WORD1 ... [after DELAY [MODE]]
dff Q DATA CLOCK init BITS [edge rising|falling] [enable EN] [reset R BITS] [after NS]
at NS INPUT BITS
expect NS SIGNAL BITS
always START END SIGNAL PATTERN
eventually START END SIGNAL PATTERN
known START END SIGNAL
sampled REGISTER TARGET PATTERN [when GUARD]
sample_known REGISTER TARGET [when GUARD]
respond rising|falling|change TRIGGER MIN MAX TARGET PATTERN
probe SIGNAL...
until NS
module NAME IN... -> OUT...
end
use INSTANCE NAME ARG... -> RESULT...
~~~

- **input** declares a primary input and its initial value.
- **const** declares an immutable value. It cannot be driven or used as a
  clock and is never varied by truth or equiv.
- **module**, **end** and **use** define and instantiate [reusable
  subcircuits](modules.md). Module ports are positional.
- **clock** starts low. All durations are positive integer nanoseconds.
  The first rise is at LOW unless first specifies its time. Each rise
  is followed by HIGH ns high, then LOW ns low. HIGH defaults to LOW.
  So `clock tick 5` rises at 5, 15 and 25 ns. `clock pulse 44/4 first 1`
  rises at 1, 49 and 97 ns. See [sampling a pulse](clocks.md).
- **gate** creates one output driven by a function of other named signals.
  Omitted delays are zero. Gate outputs start at x before settling.
- **rom** looks up a word using an unsigned address. The first word is
  at address zero. See [memory tables](memory.md) for width, unknown
  address and delay rules.
- **ram** creates a small register bank with an asynchronous read and
  a rising-edge write port. The optional delay applies to reads. See
  [writable memory](memory.md#writable-memory) for same-address behavior.
- **dff** declares an edge-triggered D flip-flop, its initial Q, synchronous
  controls and optional clock-to-Q delay. Data may refer to a later declaration, including logic
  that depends on Q. The clock source must be an input or clock.
- **at** drives a primary input. Times may appear out of order. At time zero
  this overrides the initial level without creating a clock edge.
- **expect** tests a final value at an exact time, even when no other event
  occurs then. An expected x requires x. A mismatch does not stop subsequent
  checks. The first 20 mismatches and the final failure count go to stderr.
- **sampled** and **sample_known** inspect values at the register's
  [sampling edge](sampled.md), before simultaneous Q updates.
- **probe** selects signals and column order. Multiple lines append. Omit all
  probe lines to trace top-level signals and instance outputs. Internal
  signals need an explicit probe such as probe dut__mid.
- **until** sets the inclusive horizon once per file. The command-line
  override takes precedence. Drives later than the horizon are ignored.
  Expectations later than the selected horizon are an error. With a
  [CSV vector file](vectors.md), the default horizon is the last action
  across both files, even for a circuit with a periodic clock.

Duplicate probes, duplicate drives or expectations for the same signal and
time, invalid arity, unknown signals and multiple drivers are errors. A gate
cycle is rejected even if some gates have positive delays. A register breaks
the cycle.

## Time windows

The simulator evaluates each time window after the time slot has fully settled.
START and END are inclusive absolute times in nanoseconds. A held value
counts throughout its interval, even if no gate fires there.

| Statement | Requirement |
| --- | --- |
| always 4 10 ready 1 | ready must stay high at every time from 4 to 10 |
| eventually 5 8 q 1?0x | q must match the pattern at least once, including at 8 |
| known 7 20 data | Every selected bit must remain 0 or 1 from 7 through 20 |

A pattern has one digit per bit, most significant first. The question mark
accepts any bit. An x specifically requires an unknown. Overlapping windows
are independent. A single-point window is valid. A window contributes one
check regardless of width. In contrast, expect checks each bit separately.

An always or known failure reports the earliest offending timestamp. A missed
eventually requirement reports the end time and final observed value. A
failed window counts once even if the signal later changes again. Completed
runs still preserve CSV and requested waveforms.

A finite window can supply the horizon for a periodic clock. Without an
explicit end, use the latest of window ends, drives and point expectations.
Truncating a check with an earlier end time is an error. See the
[window demo](../examples/windows.ew) for an executable example.

## Triggered responses

Use a response rule to check each occurrence of an event. For example,
the [two-clock handshake](../examples/handshake.ew) contains these rules.

~~~text
respond rising busy 1 12 accepted 1
respond rising accepted 5 12 busy 0
respond falling busy 1 3 accepted 0
~~~

When busy rises at 3 ns, the first rule requires accepted to reach or hold
1 at least once from 4 through 15 ns. The second rise at 33 ns creates a
separate requirement from 34 through 45 ns. Both pass at the last allowed
instant. A target that goes high too early still passes if it stays high
until the window opens.

- The trigger is a single bit, including a selected bus bit or gate output.
  A rising edge is 0 to 1 and a falling edge is 1 to 0. Use change to
  include transitions to or from x. Initialization never fires a rule.
- Only the final settled values count. MIN and MAX are inclusive offsets
  in nanoseconds from the trigger. Use 0 0 to test the same timestamp.
  Target patterns accept 0, 1, x and ?, just like time windows.
- Each trigger contributes one check. Overlapping requests may share a
  matching sample. A rule that never fires counts as one failure so a
  missing stimulus cannot silently pass.
- Set until or --until to leave time for the last response. A response
  rule by itself does not extend the horizon. At the end of a run, any
  outstanding request fails even if its deadline would be later. A match
  in the observed part of its interval is sufficient.

## Gate truth rules

| OP | Arguments | Output |
| --- | --- | --- |
| BUF | a | a |
| NOT | a | invert a, preserving x |
| AND | a b | 0 if either is 0, 1 if both are 1, otherwise x |
| OR | a b | 1 if either is 1, 0 if both are 0, otherwise x |
| XOR | a b | 1 if known and different, 0 if known and equal, otherwise x |
| NAND | a b | inverted AND |
| NOR | a b | inverted OR |
| XNOR | a b | inverted XOR |
| MUX | select when0 when1 | choose the matching arm, or return the common arm value for unknown select when equal, otherwise x |

These operations work bit by bit. In a MUX only the selector is scalar.
The [word operators](words.md) include ADD, SUB, MUL, MULH, SMULH, UMUL,
SMUL, EQ, LT, LE, SLT, SLE, CAT, SHL, SHR and ASR.

Unknowns are local to gate pins. In particular XOR of x and x is x even if
the two arguments name the same net. No symbolic correlation is assumed.

## Register controls

By default a DFF captures on a rising edge. Add edge falling to sample on a
definite 1 to 0 change. The four optional clauses after the initial word can
appear in any order, once each. Enable and reset are active-high scalar
signals. Both act synchronously at the selected clock edge. A reset value
must have exactly the width of Q.

~~~text
clock tick 2
input data 1100
input en 1
input clear 0
dff q data tick init 0000 edge falling enable en reset clear 0101 after 6
at 6 en 0
at 12 clear 1
expect 10 q 1100
expect 14 q 1100
expect 18 q 0101
until 18
~~~

| Reset | Enable | Next sample |
| --- | --- | --- |
| 1 | Any | Reset word |
| 0 | 1 | Data input |
| 0 | 0 | Last sampled state |

An omitted enable is high and an omitted reset is low. The stored sample
starts at the initial word. For an unknown enable, merge the data with that
stored sample bit by bit. Equal bits survive and differing bits become x.
For an unknown reset, merge the reset word with the result of the enable
decision using the same rule. A known asserted reset always wins.

In the example, q samples 1100 at 4 ns. The disabled edge at 8 ns holds
that sample while the pin still shows 0000. The new value arrives at
10 ns. The reset at 12 ns reaches Q at 18 ns. See the longer
[control demo](../examples/controls.ew) for uncertain controls and a second
register sampling on the opposite edge.

## One timestamp

1. Apply all external drives, clock toggles and scheduled arrivals together.
2. Settle zero-delay combinational logic.
3. Evaluate [sampled assertions](sampled.md) and sample every DFF whose
   selected clock edge occurred. A transition through x never counts.
   Time zero establishes levels and produces no edge.
4. Apply any [timed flips](spacing.md) to the new stored samples.
   Commit zero-delay Q outputs together and schedule delayed Q transitions.
   Settle the affected zero-delay logic again.
5. Evaluate affected positive-delay gates from this final state. Run
   point, window and response checks and observe the final values once.

For a drive and sampling edge at the same time, the new input value reaches the
DFF through zero-delay gates before sampling. If two DFFs exchange values,
both capture their peer's old Q. An earlier delayed Q arriving at this time is
already visible during sampling. The [margin checker](margins.md)
can inspect the levels before and after simultaneous register commits.
Use [capture](capture.md) to see the values at all three phases.

## Propagation delays

Gates, ROM reads and RAM reads accept a delay in nanoseconds. Choose a
single delay or write RISE/FALL to give the two directions separate
delays. Either both are positive or both are zero. Each bit has its own
timing. A transition into 1 uses RISE, into 0 uses FALL, and into x
uses the smaller delay. The initial output of a delayed gate is x.

~~~ew
input a 0
gate filtered BUF a after 5/2 inertial
gate wire BUF a after 5/2 transport
at 20 a 1
at 24 a 0
probe a filtered wire
expect 25 filtered 0
expect 25 wire 1
expect 26 wire 0
until 30
~~~

**Gates default to inertial delays.** The desired output must persist for the delay.
A new desired value cancels a pending transition. An unchanged desired value
keeps the original due time, even if an operand changed. A pulse exactly as
wide as the delay passes because due writes occur before re-evaluation.
A transient between the two settle phases never restarts the timer.

**Transport gates** schedule every change in their desired output.
A fixed delay preserves every pulse, including a pulse shorter than
the delay itself. The example above uses different rise and fall
delays. Its four-nanosecond input pulse becomes a one-nanosecond
transport pulse from 25 ns to 26 ns. The inertial buffer rejects it.

With unequal delays, a later transition can have an earlier or equal
arrival time. A new arrival replaces older, still-pending writes to the
same bit at or after that time. If it already matches the resulting
projected level, no extra write is needed. For example, shorten the high
pulse above to 3 ns. The low and high transitions would both arrive at
25 ns. The low transition wins, leaving the output low. The statistics
count displaced transport writes as retractions. Completed transitions
always stand. See [the buffer study](pulse-study.md) for a longer example.

**DFF delays are transport.** Each captured value is visible after the fixed
delay, even if another capture occurs in the meantime. Consecutive identical
samples need only one queued transition. A reversal remains queued even if
it matches the current Q.

## Traces

CSV starts with time_ns, followed by the probe names, then an initial row and
one row per time when a probed value changed. Packed columns carry explicit ranges such as q[3:0]. The last row need
not be at the horizon. VCD contains a 1 ns timescale, a single edgeweave module, declared
probes in the same order, an initial dump and subsequent changes only. A
terminal timestamp marks the horizon if it follows the last change. No wall
clock, path or machine identifiers appear in the trace.
