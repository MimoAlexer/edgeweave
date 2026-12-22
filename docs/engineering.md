# Engine and verification

## Parsing a hierarchy

The compiler parses declarations and module uses into ordered scopes.
The main file and any explicit libraries share one symbol table per design.
The parser checks the scope boundary at each end of file. A sorted table
of cumulative line counts maps an expanded declaration to its source file
and local line by binary search. This keeps paths out of per-bit storage.
A first pass checks port names and drivers against each complete scope,
so forward references are valid. A depth-first traversal detects recursive
definitions. It also computes saturated expansion sizes, rejecting a
branching design that exceeds the instance or declaration budget before
creating the expanded graph.

During expansion, bindings compose slices relative to the low bit of an
actual argument. The compiler retains each original argument for a second
bounds check after width inference. This catches an oversized slice even
when the module references only part of it. An output maps directly to
its caller's name. The compiler prefixes internal signals with the instance
path. Registers, controls and memory storage retain their ordinary timing.
The flat graph is checked for combinational cycles after expansion.

## Scheduled storage changes

A [timed flip](spacing.md) is a one-shot inversion in the internal
sample domain. The scheduler sorts a list of (time, storage bit)
pairs once. When it reaches a group of equal timestamps it marks the
selected bits. An ordinary capture computes its data including enable
and reset before consuming its mark. A second pass over just the group
handles bits without an active edge and RAM cells skipped by the write
decoder. Each marked bit is consumed once. A simultaneous capture
and flip therefore produce at most one new transport update per bit.
Prior arrivals remain scheduled. The sparse simulation jumps directly
to a flip time even if there are no other events.

The [independent oracle](../tests/flip_oracle.py) separates sampled
storage and delayed visible words in a dense timestamp model. Cases
cover opposite clock edges, held unknown data, reset, simultaneous
inversions and latencies longer than two full periods. The timing
study checks 36,960 two-flip schedules in continuous counter runs.

## Comparing injections against one reference

[Campaigns](campaign.md) store the reference probe values at zero and
the later changes of individual probe bits. A shared cursor advances
once through that list as injection times increase. Each trial starts
its comparison from the reference snapshot through the injection time.
It then merges sparse changes from both runs in time order. Every
reference-only change before a trial frame must be processed, including
the tail if a flip cancels the last event.

Two counters track unequal lanes and lanes with opposite known values.
Compare only after both sides finish each timestamp. Close a differing
interval at the preceding integer nanosecond when all probes agree
again. The inclusive sample count can reach 2^64. The
[differential tests](../tests/campaign_oracle.py) expand independently
run traces into individual samples on small horizons. The
[boundary tests](../tests/campaign.py) also check sparse cases spanning
the full time domain and ensure the work budget stops a simulation
before processing an unaffordable capture.

## Minimum observation schedules

The [sample planner](serial.md) closes a separate interval whenever the
number of known opposite probe bits falls to zero. An inclusive detection
deadline clips only these intervals. Trials with no such interval do not
constrain the cover.

A sample hits some collection of intervals. It can slide to the earliest
of their right endpoints without leaving any of them. Therefore a
minimum schedule exists among the finite set of right endpoints, even if
the horizon spans all 2^64 sample times. For one interval per eligible
trial, sorting by end and taking the first uncovered end is optimal. Each
choice witnesses another disjoint interval.

For recurring windows, build one row of endpoint bits per eligible
trial. A row requires just one of its intervals to be hit. Run the same
[exact cover search](#exact-test-selection) used for stuck-at tests,
starting with a valid cover obtained from each trial's first close.
The solver verifies all original rows before returning. Finally walk
the reference history again in increasing sample order to emit the
expected words.

`run --observe` keeps a separate snapshot of the requested bits. Drain
earlier schedule entries against the held snapshot, apply changed bits
from the settled frame, then check entries at the frame time. Drain the
tail at the horizon. The observer never schedules a drive or a simulator
slot. Passive checks therefore coexist with inline and vector checks.

## Telling two injected runs apart

For [pairwise diagnosis](diagnosis.md), retain the sparse settled
probe changes from every trial, including their shared prefixes.
At time zero each trial starts with the clean snapshot and records
any deviations. A shared capture at the injection time can change a
probe identically in both runs, so keeping only trial deviations
from the clean run at later times would lose information.

The clean-versus-trial windows are already available from the ordinary
campaign. For each selected trial pair, merge the two sorted histories.
A generation marker per probe lane initializes only the lanes reached
by this pair. Compare after both sides settle at a shared timestamp.
Every interval with at least one known opposite supplies an opportunity
to distinguish the pair. Unknown comparisons are inconclusive and
cannot be treated as transitive equivalence.

Merge work is bounded before search. One unit is reserved per potential
trial pair. Each recorded trial change consumes one unit to store it
plus one unit for each other run that might read it. Filtered scopes
retain this conservative charge. The resulting interval problem uses
the same exact schedule solver as ordinary detection.

## Internal switching

The [switching observer](switching.md) builds one load count per scalar
node from all primitive input pins and storage controls. This preserves
repeated inputs and RAM clock fanout independently of the scheduler's
optimized subscriber lists. During replay the observer stores each
node's last level. It accounts for touched nodes at a settled boundary
and optionally at each pre-commit sample. Each update advances the
baseline for the next boundary. The initial value and a window's starting
state contribute unknown-bit coverage without inventing transitions.

For N nodes, P pins, R groups, K reported rows and T observed touches,
the cost beyond simulation is O(N + P + T + R log(K + 1)) and storage
is O(N + R). --top limits the sorted output. A quiet per-node report
uses one accumulator for all selected nodes. Overflow in the transition
counters stops the command before it writes the CSV.

[Sliding peak measurement](bursts.md) combines the two observation
phases into a single increment per active group and time. It expires
increments at or before the open left boundary, then checks the updated
per-group and combined totals. All increments are nonnegative, so an
empty timestamp cannot produce a new maximum. A strictly larger test
preserves the earliest tie. Age is a subtraction between ordered times,
so expiry never requires adding a width to a near-maximum timestamp.
Every saved increment enters and leaves the queue at most once. One-slot
and full-span windows need only counters.

## Product columns

The elaborator constructs only the columns needed for the selected
product. Each column contains partial products, carries from the preceding
column and any signed correction bit. A triple compresses to a parity bit
and a majority carry. A final pair uses XOR and AND. The parity stays in
this column and the carry moves to the next one. No carry is required
from the last column. Discarded low columns omit their final parity.
Column zero cannot generate a carry. This makes a one-bit high product a
constant and avoids false feedback paths.

For signed products of width w, each term with exactly one sign pin has
negative weight. A NAND complements that partial product. The resulting
offset is twice the sum of powers of two from w−1 through 2w−3. To cancel
it modulo 2 to the power 2w, add ones at positions w and 2w−1. This is the
Baugh–Wooley construction. At width one the corrections cancel.

Each mirrored pair of partial products enters the same adder. Exchanging
the two operands exchanges symmetric input pins there. Both parity and
majority remain unchanged even with unknown inputs. The rest of the
column uses a deterministic queue. Gate-local x propagation can still
be conservative when multiple terms depend on the same unknown.

A first pass counts required helper gates using column heights, rejects
over-budget graphs before allocating them and needs O(w) time. The
emission pass uses O(w) temporary space plus O(w²) nodes. At width eight,
the numbers of combinational gates, excluding constants, are 151 for MUL,
361 for MULH, 365 for SMULH, 369 for UMUL and 373 for SMUL. The
[clocked multiplier](qproduct.md#a-clocked-multiplier) provides an
independent behavioral check of the unsigned result.

## Order comparisons

Each pair of operand bits forms a block with a strict win
`(~a & b)` and a pass condition `(~a | b)`. A higher block wins
immediately or lets a lower win through its pass condition. The
combined pass is the AND of both pass conditions. Reduce adjacent
pairs in a balanced tree. For an inclusive test use the pass condition
as the low bit's win. For signed order swap the two sign pins before
inverting the left pin. Each independent pin then has fixed polarity
through an AND/OR network. Evaluating unknowns at the two extrema of
that order bounds every completion, and ternary AND/OR propagate those
bounds exactly. The [signed midpoint](midpoint.md) uses both comparisons.

## How work is scheduled

The parser resolves names to integer indices. It groups equal-width
operands with a disjoint-set structure. Concatenations use a separate
width dependency queue. The elaborator assigns each visible signal a
contiguous group of bit indices, then adds internal nodes for arithmetic
and equality. ROMs use one binary MUX tree per output lane. A table
of N words of W bits needs (N − 1) × W MUXes and up to three shared
constant nodes. An address bit drives one tree level. Only the final
visible MUXes carry read delay. The scheduler handles only scalar gates and registers. It builds a fanout list for each
net and a separate subscriber list for each clock source. Kahn's algorithm
ranks the combinational graph, including delayed gates, while cutting at
register outputs. If vertices remain, following remaining predecessors until
one repeats yields a cycle witness. This iterative walk avoids stack exhaustion
and excludes acyclic descendants of the loop.

Explicit drives and expectations are sorted once. Two cursors compete with
the earliest scheduled write in an ordered map keyed by time and signal.
A clock contributes at most one future toggle. Each inertial gate can erase
its one pending write directly. A delayed DFF queues only changes from its
last sample, preserving the order of all transitions. Comparing a capture to
the current Q would lose a return transition when another value is in flight.
A delay is checked against remaining simulation time before addition to avoid
unsigned overflow.

A transport gate tracks the last desired value independently of the level
visible on its output. With unequal delays, each active bit also has a
deque of projected writes. New arrivals retract older writes from the back
whose delivery times would collide with or follow them. Each pending write
leaves the deque once, either by retraction or by delivery from the front.
There is no deque allocation for equal-delay transport gates.

The zero-delay work queue visits dirty gates by increasing topological rank.
A dirty bit suppresses duplicate visits within each settle phase. A separate
dirty list defers positive-delay decisions until after simultaneous register updates.
Only changed nets need a probe comparison. CSV intentionally writes full rows
for readability. VCD writes deltas ordered by the requested probe list.

For N signals and E pins, graph construction and validation take O(N + E)
after name binding. A scheduled insertion or cancellation costs O(log P) for
P pending writes. A dirty zero-delay gate costs O(log N) to queue or retire.
Idle intervals incur no work per nanosecond. A design with a fast periodic
clock still incurs work at every clock edge.

## Writable memory

RAM storage uses one enabled DFF per bit and a shared write-address
decoder. A partial address drives x only on compatible row enables. The
existing DFF merge rule then retains matching stored bits. Readout uses
the same MUX trees as ROM. A RAM with N rows, W bits and A address bits
adds N × W storage bits, (N − 1) × W MUXes, 2 × (N − 1) decoder ANDs
and A inverters. The structural reports treat each storage bit as an
independent launch or capture register. A write and an external capture
on the same edge both use the settled state before any storage commits.

A memory contributes a single clock listener. On a rising edge the
scheduler first reads the settled write enable. A disabled bank needs
no cell visits. A known address selects one row. For an uncertain
address, enumerate subsets of its unknown bits and sample just those
possible rows. With A address bits and U unknowns, sampling work is
O(A + W × 2^U) for an enabled write. Every register, including memory
cells, samples before any zero-delay register output changes.

For sequential access, low address bits toggle most frequently. The
read tree places the low bit at the output MUX. The write decoder splits
on low bits first. This reduces fanout for frequent transitions. High
bits can still touch many gates on a random access.

## Capture snapshots

The [capture command](capture.md) carries the last settled levels forward
by updating only touched nets. At each selected register edge, it copies
the requested lanes immediately before the simultaneous register sample.
After the second settle, the three states are available for a per-bit
comparison. Since all lanes of a register share the clock and active
edge, the command checks the first lane of the requested register view.
It retains two vectors of visible bit values independent of trace length.

## Register assertions

[Sampled checks](sampled.md) index rules by the first selected DFF
bit. The simulator collects the rules for triggered registers immediately
after the first settle. It orders them by source line and compares
against the live values before any register update. Each triggered word
contributes at most one evaluation per rule regardless of width. The
temporary list and one seen flag per rule are private to each run. A
final scan reports missing samples without scheduling a slot at the
horizon. The checker keeps no waveform history.

## Register pin timing

The [margin checker](margins.md) observes the settled values immediately
before each capture, then checks the post-commit frame. It revisits each
touched net so a temporary change that disappears in the second settle
phase remains observable. One source can feed multiple monitored D, EN
or RESET pins. A linked list of listeners on that source visits only the
affected pins.

To measure hold violations without a queue per pin, keep one edge count
per clock and polarity. Each pin remembers the count at its last change.
At the next change, the captures since the prior change are a suffix of
the clock history. The captures inside the hold threshold are another
suffix. Their intersection has the smaller count. These are exactly the
captures whose first following change arrives too soon. Compute the same
intersection at the end to count unverified windows.

For a periodic clock, the latest edge of the selected polarity and the
low and high durations suffice to count recent edges. Divide the elapsed
time by the sum of both durations. If the sum would overflow, there is
no room for another complete cycle. State search uses the same check
before converting a depth into a timestamp. For an irregular input clock,
store timestamps within the hold window once per clock and polarity.
The ordinary event engine never adds a timestamp solely to expire a
hold window. Pin memory stays constant even when many checks overlap.

## Window checks

The scheduler merges sorted window boundaries with its other event sources.
Active checks subscribe to only the bit indices they inspect. The simulator
queues any affected check once per timestamp, even if many subscribed bits
change. It evaluates only the final settled state. A check retires after
the first decisive match or violation, or when its interval ends. No time
loop is needed to account for levels held between events.

## Triggered responses

Each response rule subscribes to its trigger and target bits. It keeps a
queue of trigger times and at most one scheduled alarm. The oldest request
determines the next opening or deadline. Since all requests for this rule
have the same offsets, a matching sample retires the entire eligible prefix.
Each request enters and leaves the queue once. At a deadline the simulator
tries the final settled sample before reporting a failure. The run horizon
also wakes every rule, including rules that have never fired.

## Sampling a trace

Uniform sampling computes the first grid point inside each constant
interval with integer remainders. It bounds the number of rows before
adding one to an interval count, including for the full 64-bit domain.
In quiet mode one addition can account for a long interval. Clock
sampling keeps the previous settled state, including the one preceding
the requested start time. This prevents a missed boundary edge.

## Compressing a terminal waveform

The chart starts with one nanosecond per column. Each cell stores the set
of observed levels as three flag bits. When another event would overflow
the requested width, the chart merges adjacent cells by taking the union
and doubles the column duration. This preserves evidence of short pulses
and works with a single pass over a pipe. The chart requires space
proportional to the selected lanes times the requested width, even for
a full 64-bit time range.

## Sweeping delays

The [sweep](sweep.md) enumerates the requested ranges as a Cartesian product.
Integer division checks its size before multiplication, including a range
that spans the entire timestamp domain. Each case reuses the compiled
topology and vector file. It replaces the selected per-bit delays and
starts with fresh signal values, memory and event queues. All other
parameters stay fixed. The single-threaded case order matches the CSV.

After the first frame, the monitor inspects only touched signal bits.
Each change closes a constant interval and feeds it to the same level
counter used by activity. The last interval closes at the simulation
end, even after a long quiet tail. No intermediate waveforms are saved.

Replay uses the same range parser and computes the index directly.
Starting at the rightmost axis, the remainder selects the value and
the quotient carries the remaining index to the next axis. This takes
one division per axis regardless of the number of earlier cases.
The replay oracle compares CSV, VCD bytes, checks and exit status with
explicitly parameterized circuits. Separate gates model disjoint slices
of a word to check that other lanes retain their original delays.

## Running scenarios concurrently

The suite command parses and compiles the design once. Each worker copies
only the netlist's initial drives and expectations, merges one vector file
and constructs a fresh simulator. The shared circuit, including its gates,
clock listeners, RAM metadata and assertion specifications, stays immutable.
All register state, pending events, assertion state and diagnostic output
are private to a scenario.

Workers use an atomic counter to claim file positions and store each result
in the corresponding slot. The caller participates in the work. After all
workers join, the main thread prints summaries and diagnostics in argument
order. A file that fails during parsing or simulation leaves its numeric
fields blank. The batch remains usable even when a later file is invalid.

## Parallel evaluation of truth tables

A separate combinational evaluator processes 64 assignments at a time.
Each signal has two 64-bit masks recording which assignments are
definitely zero and which are definitely one. An unknown bit appears in
neither mask. For example, AND takes the union of the zero masks and
the intersection of the one masks. A MUX preserves equal known branches
even under an unknown selector.

A backward pass over the topological order marks gates contributing to
the selected outputs. Each batch evaluates only this subgraph. Repeated
runs of input digits are generated from the first assignment number and
column stride. Neither working storage nor compilation depends on the
total row count. CSV output is streamed. The ordinary simulation command
still loads all supplied vector actions before scheduling a replay.

The equivalence command aligns matching input and output views by name
and range. It supplies the same assignment masks to two evaluators. The
union of XORs between corresponding zero and one masks identifies the
assignments on which at least one output differs. Counting this mask
once per batch avoids counting a case repeatedly when several bits differ.
Unused lanes in the final batch are excluded before reporting.

## Binary consensus for unknown inputs

The [xprop audit](xprop.md) evaluates every binary assignment once.
For a selected input bit, the first half of the table fixes it at zero
and the second half fixes it at one. The halves have identical suffix
ordering. Merging corresponding cells keeps a common value and produces
x otherwise. This gives the table for the unknown choice.

Recursing over the two original halves and the merged half in 0, 1, x
order visits all ternary assignments exactly once. At a leaf the folded
row contains the consensus of its binary completions. A second table
evaluator streams ordinary three-level results in 64-case batches in
the same order. Any known result that disagrees with consensus raises
an error. The audit counts genuine ambiguity and lost information
separately.

For B variable input bits and W observed bits, the binary table plus
working storage uses (2 × 2^B − 1) × W bytes. The case count is 3^B.
The recursion requires only B levels. The 64 MiB table budget limits
the required depth. For 16 variable bits and 9 outputs these two byte
arrays total 1,179,639 bytes. Circuit storage and aggregate counters
are separate.

## Stuck-at coverage

The [faults command](faults.md) begins with the same 64-lane good-circuit
table as truth. A fault overlay swaps the known-zero and known-one masks
on a single bit. High lanes now test stuck-at-0 and low lanes test
stuck-at-1. Unknown lanes stay unknown. All current primitives are monotone
in information, so resolving a previously unknown site can never change a
known output to its opposite. Counting definite 0↔1 changes makes one
perturbation per site and batch sufficient for both polarities.

A heap schedules live fanout gates in rank order. A queued flag prevents
duplicate visits across tied pins and reconvergent branches. The overlay
stores only changes and clears touched flags after each site. Direct
observers are tested at the site itself. The engine ORs definite
differences across observed bits and masks off lanes outside the last
batch before counting. The [independent reference](../tools/ripple_fault_oracle.py)
tests both stuck levels separately by rebuilding every stage.

For F faults and C cases, compact selection uses F × ceil(C / 64)
64-bit mask words plus C + F 32-bit counters. Each score is the number
of still-uncovered faults that case exposes. Greedy selection decrements
other cases' scores the first time a fault is detected. A reverse scan
removes redundant cases using per-fault multiplicities. Remaining cases
are emitted in ascending assignment order, with expectations recomputed
from the good table.

The work limit charges each batch for input bits, live gates, site visits
and changed fanout edges. Compaction adds per-detection score updates,
case and fault scans, covered mask words and reconstructed rows. Its
memory cap covers the matrix and score arrays. Circuit storage, queues,
summary counts and selected row IDs are additional. The two limits are
independent of elapsed time and exclude operating system I/O.

When grading a [CSV file](faults.md#grade-an-existing-vector-file), sorted
stimulus events define dense case indices for the fault matrix. Each case
retains its original timestamp for reporting. Drives update a suffix of a
64-lane input mask. The last lane retains the final level even in a short
batch. A separate mask per checked bit enables detection only where the
file has explicit observations. A second sequential pass consumes skipped
drives before reconstructing each retained row, so a compact file can
stand alone. The work budget also charges explicit file actions.

## Exact test selection

The [minimum option](faults.md#prove-a-minimum) starts with a working
greedy cover. A fault's support is the bitset of tests that detect it.
The solver drops empty supports and removes every support containing
another retained support. Covering the smaller one necessarily covers
the larger one. It then tries a second greedy pass, taking the test
with the most remaining detections from the rarest uncovered fault.

Pairwise disjoint supports require distinct tests. The solver builds up
to eight deterministic packings and sharpens each bound. If k disjoint
supports can be covered by k tests, every test must belong to one
of those supports. A remaining target intersecting just one support
therefore restricts the possible choice within that support. If their
intersection becomes empty, at least k+1 tests are needed.

When the bounds disagree, an explicit search stack branches on an
uncovered fault. Every valid solution includes a test from that row.
A trail records newly covered targets so that backtracking restores
the previous state without copying the matrix. The search prunes a
branch when its chosen test count plus the lower bound cannot improve
the best known suite. It imposes no ordering on subsequent tests.
For up to 64 reduced constraints, a cache retains the earliest test for
each identical detection pattern, with a cap of 65,536 cached patterns.
Uncached duplicate candidates remain valid and affect only search time.

The final pass checks every original nonempty support, including omitted
supersets. Bitset scans, score updates, target scans, duplicate checks and
verification all consume the shared work budget. Matrix storage is reused.
Additional storage includes the sorted target list, two temporary bitsets,
a search stack, trail and bounded pattern cache. Small exhaustive subset
oracles and an [independent adder model](probe-study.md#verification)
check the native search.

## Clocked state search

For a synchronous circuit, the [reach command](reach.md) explores states
in breadth-first order. Each expansion evaluates as many as 64 independent
input choices in parallel. The evaluator sets the clock and fresh inputs,
settles the gates in topological order, computes all active captures, commits
them together and settles the gates again. Enable and reset use the same
mask-based MUX operations as the combinational evaluator.

Each key contains the ternary values of all stored bits, including RAM.
With both edge types in use it also includes clock phase. The search
tests the settled target before merging duplicate states. A combinational
target may respond to a new input even when no register changes. Future
behavior from identical keys is independent of the previous inputs, since
every variable input gets a fresh value at the next step.

A FIFO discovery order and ascending assignment numbers preserve the first
predecessor for each state. The final transition can match a target without
inserting a key. Walking predecessors reconstructs the path. A second pass
generates its vector rows, which can be checked on the event-driven engine.

The [verify command](verify.md) reads the same planes just before
the captures commit. A per-rule mask selects the active polarity
and enabled lanes. Unknown guard bits are violations. The first
bad lane wins, with source order breaking ties. Only lanes through
that choice count toward coverage. A transition is checked even if
its successor key has already been visited. Coverage lives outside
the key because this query checks safety on all transitions and asks
whether each rule was enabled somewhere in the graph.

With [verify --cover](cover.md), reject failing lanes before storing
successors. Append a packed bit per rule to each key. A set bit means
this path enabled the rule at least once. To test for completion,
intersect the passing lanes with the enabled mask for each still-missing
rule. The first set lane gives the shortest passing replay. The per-path
bits are included in both the visited key and the key memory budget.

The clocked form of equiv uses the same search on pairs of machines.
It aligns their variable inputs and observations, takes the union of
active edge types and retains both register vectors in each key. A
difference in either mask of any output bit marks a mismatching lane.
The joint key is necessary even when every visible output currently
agrees. One circuit may already have stored a different future result.

## Classifying feedback loops

[Basins](basins.md) seeds the same bit-parallel stepper with 64 storage
words per batch. Holding input levels and advancing through a full set
of active clock edges makes the successor a function of the storage
word alone. A rising and falling pair is one step. Each successor must
be fully known. This excludes exactly the cases where the requested
binary graph would need an unknown state.

After evaluation, one linear scan counts incoming edges. Removing
vertices with no incoming edges eventually leaves exactly the disjoint
cycles. The first unvisited word of a cycle in numerical order is its
minimum. Walking from there gives its period. Reversing the removal
order then assigns every remaining word its successor's basin and entry
point, adding one to its distance. Classification is iterative and linear
in the number of words. It never walks the same long transient for each
starting word. Registers are laid out in declaration order independently
of the storage order used in the evaluator.

The [independent ROM oracle](../tests/basin_oracle.py) follows individual
paths to their first repeat. [Feedback experiments](basins.md) also
use closed-form attractor counts and independent event replays.

## Transient storage errors

For the [upset report](upsets.md), classification stores each recurrent
word's offset from its cycle minimum. A selected seed identifies the
cycle and the width fixes the number of masks of the requested weight.
Enumerating masks needs at most 22 levels of recursion. Before allocating
the mask table, its exact size and trial count are computed in 64 bits.
Each phase and mask combination is then one XOR and a constant number
of graph lookups. The phase at first entry is compared with the phase the
reference reaches after the same elapsed time. This permits precise
classification even when recovery takes more than one full period.
Detailed rows stream directly. Summaries use one accumulator per mask.

The [paired ROM oracle](../tests/upset_oracle.py) advances an untouched
and a disturbed copy in lockstep. The [counter study](upsets.md) checks
the full trial table against independently constructed codewords and
against direct rotation of one-hot words.

## Event replay of a state pair

[Paired replay](scan.md) restarts both copies from a shared storage
layout. Separate simulator instances initialize the registers, saved
samples, RAM and clock queues from the selected packed words. A settled
frame observer packs every storage bit at each whole-step boundary.
It includes addresses hidden by the read port and unchanged slots that
an ordinary trace may omit. The observer checks every step against the
bit-parallel successor graph before emitting a row. Closing both cycles
requires only the damaged transient length plus the larger period.

An [independent oracle](../tests/pair_oracle.py) walks generated ROMs
and mixed-edge machines using scalar updates. The scanner experiment
separately checks every possible initial disturbance using both event
simulation and paired-state exploration with a single output selected.

## Counting histories

[Histories](histories.md) retains two layers of nonfailing state and
coverage keys. Each key's multiplicity is an exact nonnegative integer
stored in base one billion. For a group with weight W, each legal
input lane contributes W to its successor's weight. Population
counts of the batch masks give the total contributions to passing,
uncovered and newly failed categories. The previous failed count is
multiplied by the full alphabet size before adding the new failures.
Checked sums must balance at every depth, including in quiet mode.

A separate [oracle](../tests/histories_oracle.py) enumerates raw
prefixes without merging states. Tests include unequal clock durations,
mixed polarities, complete extinction of the nonfailing frontier and
counts wider than native integers. The button example also compares
with an independent suffix-length recurrence.

## Test strategy

- The delay sweep tests compare 31 cases and 97 rows with individual
  run and activity commands. A separate [multiplexer model](hazard-study.md)
  predicts 219,700 rows analytically, including edge coincidences.
- The xprop oracle enumerates binary completions of each ternary input
  on shuffled graphs, correlated paths, word operations and ROM lookups.
  A separate carry-set model checks every row of the
  [eight-bit adder study](carry-study.md).
- The truth oracle enumerates each unknown pin's Boolean possibilities and
  checks all 87 distinct input tuples across the nine operators. It also
  fully reevaluates 12 seeded DAGs with shuffled declarations.
- The word oracle enumerates all 729 pairs of three-bit ternary words,
  substitutes each possible Boolean input and checks the consensus of
  integer results. It also exercises 96-bit carry chains. Independent
  packed VCD decoding, CSV round trips and per-lane comparisons check I/O.
- The ROM oracle enumerates compatible locations for every ternary
  address of width 2 through 5. It checks consensus and per-bit delay
  behavior. Directed cases also follow ROM data through the structural
  timing and clock-crossing reports.
- The truth-table suite checks every row of shuffled ternary DAGs,
  packed ROM and arithmetic circuits, partial inputs and the last
  incomplete batch. A 1,024-row table replays through the event engine
  and checks 10,240 ALU output bits.
- Hierarchy tests exercise ripple addition, nested slice composition,
  separately clocked registers and independent writable memory instances.
  The shipped ripple implementation is compared with the flat reference
  over all 65,536 binary operand pairs.
- The equivalence oracle compares random integer datapaths, reordered
  ports, full and partial batches, and ternary-only differences. Saved
  counterexamples must pass on the reference and fail on the candidate.
- Independent paired state searches check 23 circuit pairs in report and
  replay modes. Fourteen shortest counterexamples pass on the reference
  and fail on the candidate. Other cases cover scope, resource limits,
  clock phase and intentionally different input declarations.
- A separate state search checks 38 shortest-path and miss cases, then
  replays 28 witnesses on the event engine. Cases cover mixed clock edges,
  controls, unknown bits, lexical tie breaking and unchanged state keys.
  Additional tests target RAM rows, time overflow and 64-lane boundaries.
- A level-by-level graph oracle checks 219 node records and 330 pin
  connections across sixteen cone traversals. Separate cases cover RAM
  storage, duplicate-pin wiring and a chain of 5,000 buffers.
- All 256 byte encodings round-trip through disasm8 and asm8. A Python
  instruction model predicts 560 rising-edge samples for 28 programs.
  The tests load each program into the gate-level CPU and compare all
  register values and program counters against that model.
- Image tests generate sparse overlays from an independent table, including
  widths up to 69 bits, and compare loaded circuits with inline versions.
  They also check per-instance initialization, VCD alias rejection and
  independent images for equivalence checks.
- RAM tests compare stored words against independent ternary updates
  and check asynchronous reads before and after simultaneous writes.
  A FIFO oracle models accepted pushes and pops with a Python deque,
  including replacements at capacity and attempts to pop from empty.
- Transport tests compare against an independent reference that finds the
  most recent source transition whose delivery time has passed. They cover
  243 five-sample ternary trains and 16 packed networks. The
  [pulse study](pulse-study.md) checks stage order against dense histories
  for every setting of three delays from 1 to 12 ns.
- [Directional timing](timing.md#separate-rising-and-falling-paths) is
  checked by deriving the permitted directions from each primitive truth
  table and enumerating every path and direction on 16 small generated
  circuits. A separate tree exercises both input transitions on all 256
  choices of buffer or inverter across eight stages.
- The delay oracle advances every nanosecond and uses stable history windows
  for inertial gates and sample history for DFFs. It compares 24 randomized
  mixed-delay designs and explicit pulse boundaries against CLI CSV.
- Release tests reconstruct CSV from the VCD tokens, including 128 ordered
  probes, check byte stability and exercise output alias and failure handling.
- The regression suite compares each summary with a separate CLI run,
  including invalid files, unknown RAM writes and timeouts. Serial and
  parallel runs must agree byte for byte, even on failing diagnostics.
- VCD input tests compare independently generated compressed vectors,
  aliases and multi-scale timestamps with dense CSV samples. A second
  path round-trips the native writer, including more than 94 identifiers
  and therefore multi-character codes.
- The CSV vector suite drives a shift register with 128 ternary inputs. A
  sliding window of the input history provides 1,281 checks. The resulting
  trace also replays as a fresh set of vectors.
- A separate reference expands small traces one integer time at a time,
  groups unequal pairs, and compares them to the streaming interval output.
  Additional cases span the entire unsigned 64-bit time range.
- Timing tests enumerate the upstream paths in 12 small randomized designs,
  then check launch and capture clock names, path lengths, pin-order ties
  and endpoint sorting against the native report.
- Clock-domain tests enumerate forward routes from registers and compare
  the resulting pairs with a reverse search. They check branches, repeated
  paths, filters and the two-way handshake demo.
- Register-control tests cover all 243 ternary combinations of stored bit,
  input bit, enable, reset and reset value, plus all 24 clause orders and
  randomized delayed captures.
- A separate capture oracle checks 687 CSV rows covering mixed clock
  domains, packed selections, delayed commits, feedback and x transitions.
  The exhaustive hidden-change experiment checks 524,288 samples across
  all 65,536 binary histories with two drives per cycle.
- Margin tests compare 378 pin reports against dense histories with two
  phases per timestamp. They cover simultaneous changes, irregular clocks,
  controls, unknowns, overlapping checks and finite observation windows.
- The window suite compares timed results with dense integer sampling,
  including overlaps, masked matches, held levels and signals that change
  more than once during a single timestamp.
- Response tests sample independent reference traces at each nanosecond
  and scan the clipped interval for every qualifying edge. Separate boundary
  cases cover held levels, shared replies and deadlines beyond 64-bit time.
- Directed tests cover simultaneous capture, unknown edges, timing boundaries,
  expectation failures, integer limits, 45 invalid designs through both
  commands and a 30,000-gate graph. Demo acceptance tests compare each row
  to independently calculated expected values.

Run make test against the release executable. The optional make sanitize target
uses GCC's address and undefined-behavior sanitizers. On traced runners where
LeakSanitizer cannot inspect sibling threads, the following keeps address and
undefined-behavior checks active while disabling leak detection.

~~~sh
ASAN_OPTIONS=detect_leaks=0 UBSAN_OPTIONS=halt_on_error=1 make sanitize
~~~

## Measured CLI runs

Version 1.0.0 sample measurements from a shared Linux x86-64 host reporting AMD EPYC 9V74,
GCC 14.2, -O2, single process. Run make bench to reproduce. The Python harness
generates inputs outside the timed interval, warms each workload once and
times five complete invocations with --quiet --stats, including startup,
parsing, validation, simulation and exit. Both workloads verify final states
and work counts. Ranges reflect machine load and are not performance promises.

| Workload | Time slots | Gate evaluations | DFF captures | Median | Range |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sparse feedback and 25,000 idle gates | 500,001 | 275,001 | 250,000 | 53.83 ms | 49.75–74.01 ms |
| Synchronous 16-bit counter | 200,001 | 599,997 | 1,600,000 | 44.06 ms | 42.63–44.56 ms |

The sparse design evaluates the 25,000 idle gates once at startup. Its one
active inverter runs once at startup and once for each of 250,000 rising
edges. The counter checks all 16 output bits after 100,000 increments.

A third workload added in 2.7.0 sweeps a 256-word, 16-bit register bank.
The first 1,024 rising edges write the address into both data bytes.
The remaining 3,072 scan the bank with writes disabled. Checks verify an
unwritten word, initial wraparound and two subsequent reads.

### State-search benchmark

The version 3.8 benchmark expands a ten-bit accumulator with all possible
ten-bit increments. Every word is reachable from zero and adding binary
values cannot produce an unknown word. The benchmark checks that all
1,024 states and 1,048,576 transitions were explored without a match.
On the shared Linux host, one warm-up and three measured runs of the
native CLI gave 60.84 to 63.89 ms with a median of 61.29 ms. This includes
loading the netlist and reporting the result. Timings depend on host load.

### Long transient benchmark

The fifth workload, added in 6.0, builds a 20-bit saturating countdown.
The CLI checks 1,048,576 starting states. A single fixed point at zero
has a longest approach of 1,048,575 steps and a total distance of
549,755,289,600. After one warm-up on the shared Linux runner, five
end-to-end invocations took 110.68 to 229.09 ms with a 155.16 ms median.
All included startup, construction and classification of the state graph
and output of the summary. Reproduce with `make bench`.

### Memory benchmark

On the same shared Linux runner, one warm-up and seven alternating
invocations of each release produced these measurements. Both executables
ran the same generated file with --quiet --stats and passed 64 checks.

| Build | Gate evaluations | Median | Range |
| --- | ---: | ---: | ---: |
| 2.7.0 | 13,539,696 | 999.14 ms | 906.66–1025.04 ms |
| 2.8.0 | 708,734 | 44.41 ms | 34.56–155.92 ms |

Both visited 8,193 time slots and counted 16,809,984 logical captures.
The optimized run sampled only 16,384 RAM bits. Wall time varies with
host load and address patterns. The work counts are reproducible.

### Interpreting statistics

Work counts refer to expanded bit operations. The captures count includes
registers that logically sample and hold their prior contents. The
ram_samples count shows how many RAM bits the simulator actually examined
for possible updates. Each point expectation
contributes one check per bit. Each window contributes one check. The triggers
field counts rule activations, each of which adds one check. A rule with
zero activations adds one failed check. The remaining stats fields count distinct visited times (including initialization,
explicit drives and expectations), actual gate evaluations, edge samples,
canceled pending inertial writes, retracted transport writes, peak scheduled writes excluding presorted
drives and checks, checks performed, and failures. These counts are independent
of host timing.
