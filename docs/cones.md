# Trace a logic cone

A logic cone shows the gates and storage connected to a selected bit.
Use the default direction to ask what drives a signal. Use --fanout
to find the pins the signal drives. Both views follow the actual
expanded circuit and include controls, clocks and feedback.

~~~sh
./edgeweave cone examples/counter.ew --signals q1 --stats > q1.dot
./edgeweave cone examples/counter.ew --signals q1 --format json
~~~

![Counter bit q1 gets its next value from the XOR of q1 and the carry from q0 and en.](counter-cone.svg)

The [counter](../examples/counter.ew) updates q1 on the rising edge of
tick. The AND gate c1 produces the carry when both q0 and en are high.
The XOR gate d1 uses that carry to toggle q1. This feedback is valid
because it passes through a flip-flop. Edge labels name the receiving
pin. A heavy outline marks a root, a dashed outline a traversal boundary,
and a dashed connection a clock pin.

The diagram is the DOT output rendered with Graphviz. This optional
command converts a DOT file to a vector diagram on machines with dot
installed. Edgeweave and its tests do not require Graphviz.

~~~sh
dot -Tsvg q1.dot -o q1.svg
~~~

## Select the scope

~~~text
edgeweave cone FILE [--signals a,b] [--fanout] [--captures] [--through-registers]
               [--depth N] [--max-nodes N] [--format dot|json] [--quiet] [--stats]
~~~

- By default each probed bit is a root. Use --signals to select whole
  words, slices or individual bits. Overlapping roots are rejected.
- With --captures, start from register bits. Without --signals this
  includes every register and RAM cell. A selected RAM lane starts at
  that stored bit in every row. Otherwise RAM names refer to read ports.
- A selected register expands like any other root. A register reached
  later is a boundary. Use --through-registers to continue across
  storage. Feedback never revisits a node for expansion.
- The breadth-first walk assigns each node its shortest distance in
  connections from any root. --depth N includes nodes at depth N and
  stops there. Zero selects only the roots. The report includes every
  traversed edge, including tied pins and edges back to visited nodes.
- The default limit of 4,096 distinct nodes prevents an unexpectedly
  large report. An exceeded limit returns 2 before any output. Use a
  smaller depth or raise --max-nodes. --quiet keeps the limit active.
  --stats reports roots, distinct nodes, edges, DFFs and maximum depth.
- The same [memory images](memory.md#load-a-memory-image) used by run
  can be supplied with --image NAME=PATH.

## Follow storage and arithmetic

~~~sh
./edgeweave cone examples/fifo.ew --signals 'front[1]' --captures --depth 1 --format json
./edgeweave cone examples/fifo.ew --signals tick --fanout --depth 1 --quiet --stats
./edgeweave cone examples/pipeline.ew --signals 'out[3]' --format dot > pipeline.dot
~~~

For the FIFO, the first command selects four storage bits, one per row,
and follows their data, clock and decoded enable pins. The second counts
27 driven clock pins including storage. For the pipeline, the ADD expands
to individual XOR, AND and OR gates. A path can go through helpers with
zero delay. Use the [timing report](timing.md) for the longest delay.

## JSON contract

The object contains direction (fanin or fanout), nodes and edges.
Nodes are listed in discovery order. Each includes name, kind, declaration
line, depth, root and hidden. Internal helpers such as sum$42 and storage
bits such as front@2[1] have hidden set. Their names identify the expanded
circuit and may change after editing the design. A shared constant's
line points to the declaration that first needed it.

A node from a [module library](modules.md#separate-module-files) also has
library_index, the one-based position of the corresponding --library file.
Its line is local to that file. A node in the main file omits library_index.
This keeps the same JSON when a design moves between directories.

The optional boundary field is depth or register. Nodes report delay_ns,
except clocks. A symmetric clock reports half_period_ns. An asymmetric
clock reports low_ns and high_ns instead. Both asymmetric clocks and
clocks with an explicit first rise include first_rise_ns.
Gates with positive delay or
transport mode also expose rise_ns, fall_ns and mode. For unequal delays,
delay_ns is the larger value. Inputs, constants, clocks and
registers include initial, the declared level before any stimulus.
A DFF records its active edge and its reset_value when present.

Edges carry from, to and pin. They always point from driver to sink,
including in a fanin traversal. Binary pins are A and B. MUX uses S,
D0 and D1. A DFF uses D, CLK, EN and RESET as applicable. Two connections
between the same pair of nodes remain separate if their pins differ.
This is a structural graph. For the events that actually occurred use
[trace sampling](sampling.md) or [activity](traces.md).
