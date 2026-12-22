# Find a shortest input sequence

Use reach to ask which input values can put a clocked circuit into a
particular state. The output is a complete CSV witness. Replay it with
the normal simulator to check each step or make a VCD waveform.

For the shortest difference between two circuits, use
[clocked equivalence](clocked.md). For a value just before register updates,
use [verification of sampled rules](verify.md).

## Buy an item

The [vending machine](../examples/vending.ew) charges five units. Its
two-bit input encodes wait, add one, add two and cancel as 00, 01, 10
and 11. A successful purchase sets vend and clears the credit.

~~~sh
./edgeweave reach examples/vending.ew --target vend=1 --target credit=000 --stats > payment.csv
./edgeweave run examples/vending.ew --vectors payment.csv --until 25 --vcd vend.vcd --stats
~~~

~~~csv
time_ns,coin[1:0],expect.vend,expect.credit[2:0]
0,00,0,000
5,01,0,001
15,10,0,011
25,10,1,000
~~~

The first row shows the declared inputs and settled initial state.
At most two units can be deposited per clock, so the purchase takes at
least three rising edges. Among the shortest choices the search finds
01, 10, 10 first. A depth limit of two misses the target.

The explicit --until 25 ends the replay at the witness's last row.
Without it the example's until 65 keeps the last coin input at 10,
so the machine can make a second sale at 55 ns.

## Check mutual exclusion

The [arbiter](../examples/arbiter.ew) grants at most one request per
edge. With two simultaneous requests it alternates priority.

~~~sh
./edgeweave reach examples/arbiter.ew --target grant_left=1 --target grant_right=1 --stats
~~~

This command intentionally returns status 1. It explores all four
reachable states and 16 transitions without finding both grants high.
The exhaustive result applies to binary request choices at active edges.

## Interface

~~~text
edgeweave reach FILE --target NAME=PATTERN [--target NAME=PATTERN ...]
                [--inputs a,b | --fixed] [--ternary] [--depth N]
                [--max-cases N] [--max-states N] [--max-transitions N]
                [--quiet] [--stats]
~~~

- Supply one or more targets. All must hold in the same sample. Each
  pattern must match its signal width. The digits 0, 1 and x match
  literally. A question mark accepts any level. Quote slices and wildcards
  in the shell, for example --target 'credit[2:1]=1?'. Overlapping
  target lanes are rejected. Any named signal may be a target.
- By default all primary inputs vary independently at each active clock
  edge. Input order follows declaration order with the most significant
  bit first. Each bit tries 0 then 1. --ternary adds x as a third choice.
  The last bit changes fastest. Equal-length paths are considered in
  lexicographic order under these rules.
- Use --inputs to list variable inputs or slices in the desired order.
  Every other input holds its declared initial value. With --fixed all
  inputs hold their initial levels. The initial sample always uses declared
  inputs, even when some of those levels are x.
- A repeated [--image](memory.md#load-a-memory-image) option can supply
  initial ROM and RAM data. Use the same images on replay.
- --depth counts active clock edges, with depth zero for initialization.
  A declared until time also limits the search. The earlier bound wins.
  Without an explicit bound the search can run to state-space exhaustion
  or the end of the unsigned 64-bit nanosecond time domain.

## Clock semantics

Use a design with one periodic clock, at least one register and no gate
or storage delays. All storage must share that clock. ROM, RAM, nested
modules, enable, reset, rising and falling edges are supported. Supply
the circuit without at statements, expectations or temporal checks so
the generated test can be replayed independently.

Time zero is tested after combinational settling. Later samples occur
after each active edge, simultaneous register updates and final settling.
All chosen inputs arrive at the edge before the registers sample their
data. Rising registers sample at the first rise, then every LOW + HIGH
nanoseconds. Falling registers sample HIGH nanoseconds after each rise.
For `clock tick 3/2 first 1`, the rising edges are at 1, 6, 11 and the
falling edges at 3, 8, 13 ns. With both types every edge is active.
The search makes no claim
about unsampled levels between edges.

## Outcomes and limits

| Status | Meaning |
| --- | --- |
| 0 | Target reached. The shortest witness goes to stdout unless --quiet is set. |
| 1, exhausted | All reachable states have been expanded without a match. |
| 1, bounded | The target did not occur within the specified or representable range. |
| 2 | Invalid input, I/O failure or a resource limit interrupted the search. |

The vector header lists variable inputs and expect. columns for each
target. Wildcards are replaced with the values actually seen at each step.
No CSV is printed on a miss. Diagnostics and --stats go to standard error.

The default limits are 65,536 input assignments per state, 65,536 stored
states and 1,000,000 inspected transitions. Adjust the three --max
options with positive integers. Stored state keys together have a 64 MiB
limit. The states count includes the initial state. The final matching
batch can finish before new states are stored. The transitions count
includes choices through the first hit. Search size can grow exponentially
with register and input width. Start with --inputs or --depth when
exploring a large design.
