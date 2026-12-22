# Clock-domain crossings

Use this report to locate data paths from one register clock to another,
including paths shorter than the one selected by the timing command.

~~~sh
./edgeweave crossings examples/handshake.ew --min-stages 2 --stats
~~~

~~~csv
launch_clock,capture_clock,source,capture,logic_stages,sample_stages,path
consumer,producer,rx2,ack1,0,2,rx2 -> ack1.D
producer,consumer,req,rx1,0,2,req -> rx1.D
~~~

In the [handshake](../examples/handshake.ew), req toggles in the producer
domain. The consumer samples it through rx1 and rx2. The reverse path brings
the captured level back through ack1 and reply. The producer waits for that
round trip before admitting another request. Both paths meet a structural
two-stage requirement.

## Options

~~~text
edgeweave crossings FILE [--from CLOCK] [--to CLOCK] [--signals q1,q2]
                    [--min-stages N] [--fail-on-crossing] [--quiet] [--stats]
~~~

The default report lists every distinct connected pair of register bits on
different clock sources, sorted by receiving Q name and then sending Q name.
It cuts paths at register boundaries. Primary data inputs are excluded.
Different clock signals count as different domains even when they have the
same period. Opposite edges of the same source share a domain. A control
path into a capture register ends with .EN or .RESET. Data, enable and reset
are considered in that order when equally short routes tie.

- --from and --to filter by launch or capture clock name. A primary input
  used as a DFF clock is valid. Select individual bits of a clock bus.
- --signals filters receiving Q signals. It accepts whole register words and
  selected bits or ranges. Probe declarations do not restrict this report.
  For a [RAM](memory.md#writable-memory), this selects stored bits in all
  rows. The name front@2[1] in a report means row 2, bit 1 of front.
  Dependencies from the write address and write enable end at .EN.
- --fail-on-crossing returns 1 when any selected pair crosses clock domains.
- --min-stages N returns 1 if any selected crossing has fewer than N
  consecutive sampling stages. Otherwise reporting a crossing is successful.
- --quiet suppresses CSV. --stats writes counts of receiving bits, crossing
  pairs and violations to stderr.

## Reading a row

A reverse breadth-first traversal selects one path per pair, preferring
fewer expanded primitive gates and then input pin order from the receiver
back toward the source. Gate delays do not influence this choice. Internal
arithmetic helpers are omitted from the displayed path and logic_stages.
A carry can create several launch-bit dependencies for one receiving bit.

Since version 2.8, the low address bits of memories are closest to the
read port and appear first in the write decoder. On reconvergent paths
this can change which path represents a pair and its displayed logic_stages
relative to 2.7. The connected register pairs and sampling stages are unchanged.

The sample_stages field starts at one for the receiving register. It
increases while the current Q feeds exactly one subsequent DFF on the same
clock and edge with no gate or control fanout. A branch, a combinational
consumer, a changed edge or clock, or an enabled or resettable downstream
register stops the count. A probe is observational and does not stop the count.

## Scope

The report describes structural connectivity. It does not prove metastability
margin, pulse capture, bus coherence, reset sequencing or protocol correctness.
In particular, counting two stages on each bit of a bus cannot ensure the
receiver sees a coherent word. Verify the transfer protocol and the physical
implementation separately. The [margins command](margins.md) can flag
short setup or hold intervals on the actual digital inputs to a receiver.
