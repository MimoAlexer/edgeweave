# Reusable subcircuits

A module names a circuit once and gives it input and output ports. Each
use creates separate registers, memory and delayed events. The following
file creates a two-stage shift register with the same one-bit stage used twice.

~~~ew
module stage d clk -> q
dff q d clk init 0
end

clock tick 5
input serial 1
use first stage serial tick -> head
use second stage head tick -> tail
at 8 serial 0
probe tick serial head tail
expect 5 head 1
expect 5 tail 0
expect 15 head 0
expect 15 tail 1
until 20
~~~

The first edge transfers the high input into head. The second stage samples
the old value of head, so tail goes high one clock later. Both module calls
bind directly to the original clock source.

Use --signals to trace internal wires without changing a probe statement.
For example, inspect the carry between the two four-bit adders and the
packed nine-bit sum.

~~~sh
./edgeweave run examples/ripple8.ew --signals dut__mid,result --delay dut__mid=2 --until 3
~~~

## Ports and instances

~~~text
module NAME INPUT... -> OUTPUT...
  BODY
end
use INSTANCE NAME ARGUMENT... -> RESULT...
~~~

- List at least one input and one output. Each formal port is a distinct
  bare name. The caller supplies one argument per input and one new bare
  result name per output, in order. The arrow is a separate token.
- An input argument may be a scalar, a bus or a slice. Pass clocks through
  input ports. Use const inside the module for an immutable local word.
- The body can contain const, gate, dff, rom, ram and use statements.
  Every output must have exactly one driver. Inputs cannot be driven.
  A module cannot read a top-level wire implicitly.
- Definitions and signal references may come after a use. Define modules
  only at the top level. Module and instance names must be unique within
  their respective scopes. Recursive module calls are rejected.
- The compiler checks local names, port counts and recursion even for
  unused modules. Widths, slice bounds and combinational cycles are checked
  with concrete connections after instantiation. Normal register feedback
  remains legal across module boundaries.

## Slices and local names

~~~ew
module center p -> y
gate y BUF p[2:1]
end
input data 10100101
use high center data[7:4] -> high_pair
use low center data[3:0] -> low_pair
expect 0 high_pair 01
expect 0 low_pair 10
~~~

A slice inside a module is relative to the connected argument. Here
p[2:1] selects data[6:5] in high and data[2:1] in low. Each use infers
its own widths. A single bit can drive a scalar port without a suffix.

The default trace includes top-level declarations and exposed instance
outputs. To inspect local signals, join each instance name and the local
signal name with two underscores. For example, dut__low__bit0__partial
is the intermediate XOR from the lowest bit of the ripple adder below.
Explicit probes, checks and structural reports can select these names.
To wire a local signal into another circuit, expose it as an output port.
A port is a connection to its caller's signal, so use the caller's name
for it. Module-local identifiers and instance names reserve the double
underscore. Any duplicate flattened signal name is an error.

## Compare an implementation with a reference

[ripple8.ew](../examples/ripple8.ew) contains an eight-bit adder built from
two four-bit adders. Each four-bit adder calls the same single-bit full
adder four times. [add8.ew](../examples/add8.ew) instead zero-extends
both operands and adds them with the built-in ADD operator. The result is
nine bits wide, including the carry.

~~~sh
./edgeweave run examples/ripple8.ew --vectors examples/ripple.csv --vcd ripple.vcd
./edgeweave timing examples/ripple8.ew --signals dut__mid
./edgeweave equiv examples/add8.ew examples/ripple8.ew --stats
./edgeweave equiv examples/add8.ew examples/ripple8.ew --inputs 'left[3:0],right[3:0]' --ternary --stats
~~~

The first comparison exercises every pair of eight-bit binary inputs.
The second tests all 6,561 ternary assignments to the low four bits of
each operand, holding their upper bits at zero.

## Separate module files

Use --library PATH on any command that reads a netlist. An explicit file
can supply one or more complete module definitions. Put test stimuli, probes
and the top circuit in the main file. Paths are relative to the working
directory. Edgeweave reads the named files in command-line order. It never
searches a directory for definitions or opens paths embedded in a netlist.

[The four-bit adder](../examples/library_adder.ew) asks for a module
named add4. [The word library](../examples/lib/word.ew) defines add4 in
terms of four uses of full. Choose one of two definitions of full at load
time. [One uses OR](../examples/lib/cell_or.ew) for the carry path.
[The other shares the sum XOR](../examples/lib/cell_xor.ew).

~~~sh
./edgeweave run examples/library_adder.ew \
  --library examples/lib/word.ew --library examples/lib/cell_or.ew
~~~

This adds 10 + 7 + 1. The five-bit result is 10010. The next command loads
the same main file twice and changes the cell used in all four positions.

~~~sh
./edgeweave equiv examples/library_adder.ew examples/library_adder.ew \
  --library examples/lib/word.ew \
  --left-library examples/lib/cell_or.ew \
  --right-library examples/lib/cell_xor.ew --stats
~~~

Both sides agree on all 512 binary input triples. Append --ternary --limit 1
to test all 19,683 triples containing 0, 1 or x. This comparison returns
status 1 for 2,322 differences. The first one is reproducible with these inputs.

~~~csv
case,drive.a[3:0],drive.b[3:0],drive.cin,left.result[4:0],right.result[4:0]
250,0001,000x,1,0001x,000xx
~~~

The two possible sums are 2 and 3, so bit 1 is high. The shared XOR loses
that fact. See the [carry experiment](carry-study.md) for the wider case.

Each side of equiv has its own namespace. A plain --library contributes
to both. Repeat --left-library or --right-library to add dependencies to
just one side. Every definition in a namespace must have a unique name,
even for unused modules. Forward references and references back into the
main file work. Definitions must begin and end within the same file.

Library paths must be real file operands. Reserve - for the main netlist
or vector data. Options go after the design file or files and before a
suite's literal -- separator. As with memory images, use a separate VCD
path. Errors name the offending file and its local line. The [cone JSON
report](cones.md#json-contract) identifies the file by its position.

## Expansion limits

The compiler allows up to 64 nested module levels, 100,000 instances,
200,000 expanded declarations and 1,000,000 input bindings in a design
with instances. An instance prefix can occupy up to 1,024 bytes.
A 64 MiB budget covers expanded identifiers, initialization data and
copied memory tables. The ordinary limit of 2,000,000 primitive nodes
also applies.
