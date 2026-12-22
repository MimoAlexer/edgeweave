# When an unknown bit has a definite answer

Digital logic can lose information when a signal follows two paths into
the same gate. For instance, a XOR a always gives zero on binary inputs.
If a is unknown, a three-level XOR sees two x values and returns x.

The xprop command compares those simulated bits with the consensus of
every possible binary completion. In each completion, every use of a
particular input bit receives the same value.

## Try a carry

~~~sh
./edgeweave xprop examples/unknown_carry.ew --stats
~~~

~~~csv
signal,patterns,exact_known,sim_known,lost_zero,lost_one,ambiguous
out_xor,81,42,40,0,2,39
out_or,81,42,42,0,0,39
~~~

Both outputs have a definite binary answer on 42 patterns. The XOR
version misses two of those answers. Inspect the individual cases.

~~~sh
./edgeweave xprop examples/unknown_carry.ew --examples
~~~

~~~csv
case,drive.left[1:0],drive.right[1:0],sim.out_xor,exact.out_xor,sim.out_or,exact.out_or
43,11,x1,x,1,1,1
67,x1,11,x,1,1,1
~~~

To expose the same two misses as failing simulation expectations, use
the exact values in a [vector file](vectors.md). The last command below
intentionally returns status 1.

~~~sh
./edgeweave xprop examples/unknown_carry.ew --replay > lost.csv
./edgeweave run examples/unknown_carry.ew --vectors lost.csv --stats
~~~

Read the [full ripple-adder study](carry-study.md) for the eight-bit
results and a second way to compute them.

## Options

~~~text
edgeweave xprop FILE [--inputs a,b] [--signals y,z] [--max-cases N]
                 [--examples | --replay] [--limit N]
                 [--fail-on-loss] [--quiet] [--stats]
~~~

- Use a zero-delay combinational design. The audit uses the same input
  and output selection rules as [truth](truth.md). The inputs vary in
  0, 1, x order, rightmost bit fastest. Other inputs hold their declared
  values. Every selected output must be known on every fully binary
  assignment of the variable bits. An unresolved x there returns 2.
- This is a static analysis. Timed drives and expectations do not change
  the truth table. Use a circuit without timed stimuli for a clean replay.
  A memory can be initialized with [--image](memory.md#load-a-memory-image).
- The summary uses one row per selected output bit, most significant first.
  exact_known counts patterns where all completions agree. sim_known
  counts definite simulated values. lost_zero and lost_one are the cases
  where the simulation returns x despite a unanimous 0 or 1. ambiguous
  counts patterns whose completions disagree.
- --examples prints the first ten patterns with any lost bit. --replay
  prints those same cases with the consensus outputs as expected values.
  Both use the zero-based ternary assignment number. The replay uses
  this number as a synthetic time in nanoseconds. A positive --limit
  changes the number of emitted cases. The full audit still runs.
  With no losses both modes print just the header. Replay only if at
  least one data row was emitted.
- --stats counts loss_patterns once per input assignment, even if several
  output bits are affected. The other counts sum over output bits. The
  table_bytes value covers the binary table and merge workspace only.
- By default at most 65,536 ternary patterns are allowed. Raise
  --max-cases to admit a larger search. The binary table and merge space
  together cannot exceed 64 MiB. See the [algorithm](engineering.md#binary-consensus-for-unknown-inputs).
- With --fail-on-loss any lost bit gives status 1. Without it the audit
  returns 0 after a successful analysis. Invalid input and execution
  errors return 2. --quiet suppresses CSV.

This calculation treats different variable input bits as independent.
If two pins have to carry the same value, connect them to one source
in the design. The consensus operates on each output bit separately.
