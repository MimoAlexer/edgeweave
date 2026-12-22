# Exhaustive truth tables

Generate input assignments and expected outputs from a zero-delay
combinational design. The output is an ordinary [vector file](vectors.md).

~~~sh
./edgeweave truth examples/majority.ew
~~~

~~~csv
time_ns,drive.a,drive.b,drive.c,expect.vote
0,0,0,0,0
1,0,0,1,0
2,0,1,0,0
3,0,1,1,1
4,1,0,0,0
5,1,0,1,1
6,1,1,0,1
7,1,1,1,1
~~~

Add --ternary to include x as a third choice on each input bit. The
[majority circuit](../examples/majority.ew) still produces 1 when the
inputs are x, 1 and 1. It produces x when they are x, 0 and 1. Each
assignment is independent.

~~~sh
./edgeweave truth examples/majority.ew --ternary > votes.csv
./edgeweave run examples/majority.ew --vectors votes.csv --quiet --stats
~~~

To compare designs with registers or writable memory, see
[clocked equivalence](clocked.md).

To distinguish a genuinely ambiguous bit from a missed known value, run
[the xprop audit](xprop.md).

## Select a manageable input space

~~~text
edgeweave truth FILE [--inputs a,b] [--signals y,z] [--ternary]
                [--max-cases N] [--quiet] [--stats]
~~~

- By default, vary every primary input in declaration order. The output
  columns are the non-input probes. Without a probe statement, that means
  every top-level combinational output and constant.
- Use --inputs to select variables in the listed order. All remaining
  input bits retain their declared initial values. Use const for a fixed
  signal that should never be varied.
- Use --signals to choose output columns, including unprobed signals or
  copies of the input values. Both filters support slices. Quote names
  with brackets. Within one list, a bit may appear only once.
- Assignments start at zero. In each input column the high bit comes
  first. The last column's low bit changes fastest. The digits advance
  through 0, 1 and optionally x. The time_ns field is the assignment index.
- With B variable bits, there are 2^B binary or 3^B ternary rows. The
  default limit is 65,536. A larger space is rejected before any rows are
  printed. Set --max-cases to a positive number to change the limit.
- --quiet skips printing and --stats reports the number of variable and
  output bits, assignments, batches and gates in the selected output logic.

## Test a slice of an ALU

The ALU includes two operands, an operation selector and a constant named
zero. Vary the left operand and operation only. This keeps right and zero at
their declared values. Four operations on 256 values produce 1,024 rows.

~~~sh
./edgeweave truth examples/alu.ew --inputs op,left --signals result,equal,is_zero > alu-cases.csv
./edgeweave run examples/alu.ew --vectors alu-cases.csv --quiet --stats
~~~

To evaluate every binary operand and operation, request 262,144 cases.
Skip printing to measure the evaluator alone.

~~~sh
./edgeweave truth examples/alu.ew --inputs left,right,op --signals result --max-cases 262144 --quiet --stats
~~~

## Scope and replay

The circuit can contain modules, constants, gates, packed operations and ROMs. Clocks, DFFs,
RAMs and positive delays are rejected, even outside the selected outputs.
The truth command validates syntax but ignores timed drives, checks and
the simulation horizon when computing the function.

For replay, choose a design whose own timed directives do not conflict
with the generated vectors. A run merges both sources, including their
expectations. Any explicit horizon must include the last row. Large CSV
files require enough memory for all drives and checks during replay.

## Compare two designs

~~~text
edgeweave equiv LEFT.ew RIGHT.ew [--inputs a,b] [--signals y,z] [--ternary]
                [--max-cases N] [--limit N] [--replay] [--quiet] [--stats]
~~~

This command compares functions over all selected assignments. It uses
the same input order, limits and zero-delay restrictions as truth. Under
the default selection, both designs must have the same set of primary
input columns and the same set of non-input probe columns. Names and
ranges must agree. Declaration and probe order may differ.

Use --inputs to choose the same variables in both files. Remaining input
bits stay at their initial values in each design. Use --signals to choose
the outputs. A match then applies only to these variables, fixed values
and outputs. Use --ternary to include x assignments. An output x matches
only x, even on a binary input assignment.

The [gate voter](../examples/majority.ew) and
[MUX voter](../examples/majority_mux.ew) agree on every binary assignment.

~~~sh
./edgeweave equiv examples/majority.ew examples/majority_mux.ew --stats
~~~

Adding x reveals a difference. The gate voter can settle from two matching
known votes. If the first vote is x, the MUX voter can lose this information
because its equality check is x. The following command exits with status 1.

~~~sh
./edgeweave equiv examples/majority.ew examples/majority_mux.ew --ternary --stats
~~~

~~~csv
case,drive.a,drive.b,drive.c,left.vote,right.vote
18,x,0,0,0,x
22,x,1,1,1,x
~~~

A differing assignment appears once, even when several outputs differ.
The command prints at most ten rows by default. Use --limit N to choose a
different maximum. A zero limit prints only the header. Use --quiet to
suppress all CSV. The engine still compares every assignment. With --stats,
differing_cases gives the full count and reported gives the rows printed.

## Replay a counterexample

The --replay option changes the output into vectors containing only
differing assignments. The left design supplies the expected outputs.
The original assignment index is the replay time. The first command
below intentionally exits 1. The reference replay passes. The candidate
replay fails at 18 ns, preserving the requested VCD for inspection.

~~~sh
./edgeweave equiv examples/majority.ew examples/majority_mux.ew --ternary --limit 1 --replay > witness.csv
./edgeweave run examples/majority.ew --vectors witness.csv --quiet --stats
./edgeweave run examples/majority_mux.ew --vectors witness.csv --vcd mismatch.vcd
~~~

If the designs agree there are no failing vectors. A header alone cannot
be used as a vector file. For a complete set of passing cases use truth.
