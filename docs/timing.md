# Structural timing

The timing command finds a longest structural path to each requested endpoint.
It uses the same bit-level circuit as simulation, with no stimulus required.

~~~sh
./edgeweave timing examples/pipeline.ew --captures --signals out --top 1 --stats
~~~

~~~csv
type,endpoint,source,launch_clock,capture_clock,delay_ns,stages,path
capture,out[1],source[0],clk,clk,9,3,source[0] -> sum[0] -> shifted[1] -> next[1] -> out[1].D
~~~

In the example, the 9 ns total comprises 2 ns of clock-to-Q plus three
combinational stages. The receiving register's own clock-to-Q delay applies
after capture, so it belongs to paths starting at that register.

For different rise and fall delays, the default report uses the larger
delay at each gate. This is a conservative bound. Two buffers with delays
3/4 and 5/4 give a bound of 9 ns, although an isolated rising or falling
edge takes 8 ns in either direction. A [pulse train](pulse-study.md) can
produce different outputs even when two paths have the same delay.

Use a [logic cone](cones.md) to see the other structural inputs to the endpoint.

## Choose endpoints

~~~text
edgeweave timing FILE [--signals a,b] [--captures] [--edges] [--budget NS] [--top N]
                 [--quiet] [--stats]
~~~

- By default, analyze the probed bits. A DFF selected here is viewed at its Q
  output. Use --signals to override the probes with any named bits, including
  unprobed internal signals.
- With --captures, analyze the latest input of every flip-flop. The displayed
  path ends in .D, .EN or .RESET. Ties among those pins prefer data, then
  enable, then reset. Restrict the report with --signals using Q names. Quote slices such as 'out[2:1]'.
- A [RAM](memory.md#writable-memory) name selects the read port by default.
  With --captures, the same name selects stored bits across all rows.
  For example, 'front[1]' selects bit 1 in every row. The display name
  front@2[1] identifies row 2, bit 1. Internal decoder gates are omitted.
- Results are ordered by descending delay, with ties sorted by endpoint
  name in byte order. The default output limit is 10. Use --top N to change
  it. Choose a positive N at least as large as the endpoint count for a full
  report.
- A delay exactly equal to --budget passes. Any longer path returns status 1.
  The budget covers all selected endpoints even with --top 1 or --quiet.
  Use --stats to get the total endpoint count, number shown, worst delay and
  number of endpoints over budget.

## Separate rising and falling paths

Add --edges to keep a separate longest path for each direction. Here
are two paths through two gates. The first gate takes 3 ns to rise
and 8 ns to fall. The second takes 8 ns to rise and 3 ns to fall.
Only one path uses an inverter for its second gate.

~~~sh
./edgeweave timing examples/edge_path.ew --signals straight,inverted --edges
./edgeweave run examples/edge_path.ew
~~~

~~~csv
type,endpoint,edge,source,source_edge,launch_clock,capture_clock,delay_ns,stages,path
probe,inverted,rise,a,fall,,,16,2,a -> skew -> inverted
probe,straight,rise,a,rise,,,11,2,a -> skew -> straight
probe,straight,fall,a,fall,,,11,2,a -> skew -> straight
probe,inverted,fall,a,rise,,,6,2,a -> skew -> inverted
~~~

On the straight path, the slow direction of each gate is followed or
preceded by the fast direction of the other. Both totals are 11 ns.
The inverter puts both slow delays on the same path. Its rising
output follows a falling input by 16 ns. Its falling output follows
a rising input by 6 ns. The [netlist](../examples/edge_path.ew) checks
the actual transition times around input edges at 20 and 50 ns.

The default analysis adds 8 + 8 for either path. Try a budget of
11 ns with --signals straight. The default analysis exits 1. The two
edge-specific paths fit the budget exactly.

### How direction propagates

| Primitive | Input-to-output direction |
| --- | --- |
| BUF, AND, OR | Same |
| NOT, NAND, NOR | Opposite |
| XOR, XNOR | Either |
| MUX data pins | Same |
| MUX select pin | Either |

For each output direction, consider every compatible input direction
at each pin. Take the latest arrival, then add the gate's rise or fall
delay. Ties prefer the earlier pin and then a rising input. The same
rule applies to the primitive gates inside arithmetic and memory
operations. The paths are structural. Even an unreachable data arm or
a constant pin can appear, as in the ordinary report.

Registers launch in both directions at their fixed clock-to-Q delay.
The source_edge field describes the direction at Q or the primary
source. It is independent of the register's active clock edge.
With --captures, edge is the direction at the selected D, EN or RESET
pin. A different pin can win for each direction.

The --top count now limits individual rows. For equal delays and
endpoint names, a rising row comes first. The budget covers both
directions even if only one is printed. Statistics count distinct
endpoints, edge_paths, reported rows and over-budget rows.
These are binary transition paths. Unknown transitions, pulse
cancellation and transport collisions require a timed run.

### Check every eight-stage buffer and inverter chain

~~~sh
python3 tools/edge_study.py ./edgeweave
python3 tools/edge_study.py --netlist > all_paths.ew
./edgeweave timing all_paths.ew --edges --top 512 --stats --quiet
~~~

The [script](../tools/edge_study.py) generates a tree with 256 paths.
Each stage is a buffer or inverter with 1 ns rise and 9 ns fall delays.
The default bound is 72 ns everywhere. Both directional predictions
match simulation on all 256 paths. Just two paths reach 72 ns.

| Slower of the two directions | Paths |
| ---: | ---: |
| 40 ns | 70 |
| 48 ns | 112 |
| 56 ns | 56 |
| 64 ns | 16 |
| 72 ns | 2 |

For an isolated input rise, let k count stages with a falling output.
The total is 8 + 8k ns. An input fall swaps the directions, giving
8 + 8(8 − k) ns. There are exactly 8 choose k such paths. The script
checks this distribution as well as both event times on each path.

## Timing model

Primary inputs and periodic clock signals start at time zero. A register Q is
a new path source at its declared clock-to-Q delay. The analysis follows the
topological order of gates. A gate chooses the latest arriving input, with
ties going to the first pin in the expanded circuit. It adds its own delay to
that arrival. The algorithm retains one predecessor per node and walks it
backward only for the rows to be shown.

In version 2.8, memory trees place the least significant address bit
closest to the read output and first in the write decoder. Tied arrival
times can therefore show a different address bit than in 2.7. The path
delay and budget result are unchanged.

Arithmetic helpers add zero delay and do not appear as user stages.
A shift with a grounded output bit shows source 0. Packed words expand to
individual lanes. Cumulative path delays can exceed the range of a single
timestamp and are printed exactly.

Launch and capture clock names identify the register boundaries on the
reported path. A blank cell means that end has no associated register. If
several clocks feed an endpoint, the single longest path may omit a shorter
cross-domain path. Use the [crossings command](crossings.md) to inspect
every connected launch and capture pair on distinct clocks. Timing analysis
does not infer clock periods or verify synchronization.

Structural paths include all gate inputs, even paths that cannot be activated
by the supplied data. For example, a constant MUX select can make one arm
unreachable in a simulation. Budget results use the declared delays only.
Use [margins](margins.md) to measure setup and hold gaps in a timed
run. Structural timing does not model physical routing, clock skew,
process variation or analog effects.
