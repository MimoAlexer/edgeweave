# Compare clocked circuits

Use equiv --clocked to compare two implementations over input sequences.
The command searches for the shortest sequence that produces different
observations. The circuits can have different internal state encodings,
numbers of registers or input declaration order.

## A decimal counter

The [reference](../examples/bcd.ew) increments a four-bit register and
wraps it at nine. The [candidate](../examples/bcd_rom.ew) gets its next
digit from a ROM. Both expose a digit bus and have step and clear inputs.

~~~sh
./edgeweave equiv examples/bcd.ew examples/bcd_rom.ew --clocked --stats
~~~

The comparison visits ten reachable state pairs and checks four binary
input choices from each pair. The outputs agree on all 40 transitions.

### Reproduce a fault

[This patch](../examples/bcd_fault.hex) changes the ROM word at address 9
to 1. The following two commands intentionally return 1 for a difference.

~~~sh
./edgeweave equiv examples/bcd.ew examples/bcd_rom.ew --clocked --right-image next=examples/bcd_fault.hex
./edgeweave equiv examples/bcd.ew examples/bcd_rom.ew --clocked --right-image next=examples/bcd_fault.hex --replay > rollover.csv
~~~

The first command shows both values at each step. Their first difference
appears in the last row, after ten increments.

~~~csv
time_ns,drive.step,drive.clear,left.digit[3:0],right.digit[3:0]
0,0,0,0000,0000
2,1,0,0001,0001
6,1,0,0010,0010
10,1,0,0011,0011
14,1,0,0100,0100
18,1,0,0101,0101
22,1,0,0110,0110
26,1,0,0111,0111
30,1,0,1000,1000
34,1,0,1001,1001
38,1,0,0000,0001
~~~

With --replay the left outputs become expected values. Run that vector
file against both designs. The reference passes 44 bit checks. The
patched candidate fails digit[0] at 38 ns and exits with status 1.

~~~sh
./edgeweave run examples/bcd.ew --vectors rollover.csv --quiet --stats
./edgeweave run examples/bcd_rom.ew --image next=examples/bcd_fault.hex --vectors rollover.csv --quiet --stats
~~~

### Investigate unknowns

~~~sh
./edgeweave equiv examples/bcd.ew examples/bcd_rom.ew --clocked --ternary --stats
~~~

With the original ROM and ternary inputs, the comparison finds a
difference at 26 ns. An unknown clear produces a partially known state.
When the previous digit is xxx0, the gate implementation knows the next
digit is odd. The ROM lookup also includes otherwise unreachable even
addresses 10, 12 and 14 whose words are zero. The resulting values are
xxx1 on the left and xxxx on the right. This is a difference in propagation
of x under the simulator's three-level semantics.

## Different initial states

Use `--left-state BITS` and `--right-state BITS` to override either
side's initial registers and RAM. `check FILE --storage` prints each
layout. A [four-cell scanner](scan.md) shows how a permanent address
shift can be invisible to the sampled data output. Supply the same
initialization with `run --state BITS` when replaying a witness.

## Comparison rules

~~~text
edgeweave equiv LEFT.ew RIGHT.ew --clocked [--inputs a,b | --fixed]
                [--signals y,z] [--depth N] [--ternary] [--max-cases N]
                [--max-states N] [--max-transitions N] [--replay]
                [--quiet] [--stats]
~~~

- Each design must satisfy the [state search rules](reach.md#clock-semantics).
  Periodic clocks must have equal low and high durations across the two
  designs and the same effective time of first rise. Clock names may differ
  unless you select the clocks themselves. When one design uses rising
  edges and the other falling edges, the comparison samples both. A
  register holds its value on its inactive edge.
- Variable inputs and outputs are matched by canonical name and width.
  Defaults are every primary input and the non-input probes. Use --inputs
  and --signals to select aligned names or slices. --fixed holds all
  inputs. Unselected inputs retain each design's own declared values.
- At time zero the left design supplies the starting values of the
  variable inputs to both sides. This is also the first replay row.
  Subsequent input choices are shared. At each active edge, compare
  the settled post-capture values. An x equals another x only.
- Use --left-image NAME=PATH or --right-image NAME=PATH to preload
  [memory](memory.md#load-a-memory-image) independently. Supply the same
  images on the corresponding run commands.
- Search order, input alphabet and resource limits follow
  [reachability](reach.md). The earlier of the two until times and any
  explicit --depth applies. --stats counts paired states, total register
  bits and transitions. --quiet suppresses CSV.

## Read the result

Status 0 means the outputs agree over the searched scope. The diagnostic
distinguishes an exhausted paired state space from a bounded comparison.
No CSV is emitted on agreement. Status 1 means a difference was found,
including a possible initial difference at time zero. Status 2 indicates an
invalid design, an exceeded resource limit or an I/O error. The comparison
covers the selected outputs and sample times. It does not check inter-edge
glitches or physical timing.
