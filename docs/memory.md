# Memory tables

## Read-only memory

~~~text
input address 00
rom value address 1010 1011 1100 1101 after 2
at 5 address 0x
at 9 address x0
expect 2 value 1010
expect 7 value 101x
expect 11 value 1xx0
until 12
~~~

The first word occupies address 0. The next word occupies address 1, and
so on. An N-bit unsigned address needs exactly 2 to the power N words,
with 2 to 65,536 words per ROM. All words must have the same length and
contain only 0, 1 and x. The word length sets the width of the output.
You may declare the range explicitly or let the simulator infer it. The
address may be a scalar, a bus or a selected part of a bus.

If an address bit is unknown, take all compatible addresses and keep each
output bit on which their words agree. In the example above, 0x selects
either 1010 or 1011. The result is 101x. Address x0 selects either 1010
or 1100, giving 1xx0.

A read is asynchronous. Without a delay it settles with the surrounding
gates. With a delay, each output bit begins at x. The default mode gives it
an independent inertial timer. An address change that preserves a desired output bit leaves that
bit's timer intact. The delay applies once to the entire lookup.
ROM and RAM reads also support [rise/fall and transport delays](language.md#propagation-delays),
for example after 3/4 transport.

Each ROM counts toward the circuit's limit of 2,000,000 primitive nodes.
A ROM with 256 words of 8 bits uses 2,040 MUX gates. Traces and names
expose the ROM as a single signal. Timing and crossing reports can follow
paths from its address bits. When two address paths have equal delay,
the low address bit has priority in the representative timing path. Direct feedback through the address is a
combinational loop even when a read delay is present.

For two ROMs working together, see the [processor walkthrough](processor.md).

## Writable memory

~~~text
clock tick 5
input read_addr 01
input write_addr 01
input data 1000
input we 1
ram q read_addr write_addr data we tick init 0000 0011 1010 xxxx
dff prior q tick init xxxx
expect 5 prior 0011
expect 5 q 1000
at 12 we x
at 15 data 1010
expect 15 prior 1000
expect 15 q 10x0
until 15
~~~

The initializer lists 2 to 256 words in ascending address order. The word
count must be a power of two. Both addresses must have the corresponding
width. Each word has 1 to 64 bits. Data and the read port must match that
width. Enable and clock are scalar. The clock must be a primary input bit
or a periodic clock.

| Condition at the rising edge | Stored result |
| --- | --- |
| Enable is 0 | Every word holds its contents |
| Enable is 1 and the address is known | The addressed word receives data |
| Enable or address is uncertain | A row that might be written merges its prior contents with the data bit by bit |

A merge keeps equal bits and produces x elsewhere. Rows excluded by any
known address bit always hold their value. The model tracks each word
independently and can lose correlations between uncertain writes.

The read port behaves like a ROM lookup through the current contents.
Other registers capture its settled pre-write value on the write edge.
All stored bits update together. A zero-delay read then reflects the new
contents at that same timestamp. In the example, prior captures 0011
and q shows 1000 at 5 ns. An optional trailing after NS adds an inertial
read delay. It never delays the write itself.

Data, write address and enable may depend on the read port through the
stored registers. Feedback through the read address still needs a register
to break a combinational loop. Each RAM is a single signal in traces.
[Timing](timing.md) and [crossings](crossings.md) also report individual
storage bits. Names containing @ are report labels for stored words.

With --stats, ram_samples counts the individual stored bits examined for
possible writes. For the FIFO example, six accepted pushes of four bits
each give 24 samples. A write with one unknown address bit can examine
two rows. A disabled write examines zero rows.

## Queue example

The [FIFO](../examples/fifo.ew) keeps a read pointer, write pointer and
count. When full, both pointers refer to the same row. At 55 ns a pop
captures 1 before the simultaneous push stores 5 in its place. The front
moves to 2. The queue empties at 95 ns when 5 leaves. At 115 ns the
push succeeds while the simultaneous pop does nothing. The final pop
returns 6 at 125 ns. After a pop empties
the queue, the read port may still show old data. Use valid to decide
when front is meaningful. The last register holds the last successful pop.

## Load a memory image

A local text file can override selected words before simulation. The same
circuit can run different programs or start with different RAM contents.
Without an image, the declaration supplies every initial word. Use
**fill DEPTH BITS** in place of the word list to repeat a single word.

~~~text
input addr 000
rom code addr fill 8 11100000
at 1 addr 001
at 2 addr 010
at 3 addr 111
probe addr code
~~~

Save the circuit as lookup.ew and the following image as patch.hex.

~~~hex
# Two sequential bytes, then a partial word at address seven
03 A4
@7 b:1111x100
~~~

~~~sh
./edgeweave run lookup.ew --image code=patch.hex
~~~

~~~csv
time_ns,addr[2:0],code[7:0]
0,000,00000011
1,001,10100100
2,010,11100000
3,111,1111x100
~~~

For a ready-to-run example see the [programmable processor](processor.md#reprogram-without-editing-the-circuit).
RAM takes the same syntax after init, for example
**ram q rd wr data we clk init fill 16 00000000**. The regular ROM and
RAM size limits still apply. DEPTH is decimal. Filled tables together
can occupy up to 64 MiB including the per-word string objects.

### File format

- Initial address is zero. Separate tokens with whitespace. A hash starts
  a comment through the end of the line.
- A word uses exactly one hexadecimal digit per group of four bits, rounded
  up. Use upper or lowercase letters. Each x or X digit makes the
  corresponding group unknown. There is no 0x prefix. For an 8-bit memory
  the token 0x means 0000xxxx.
- For a partial high group, unused high bits must be zero. An unknown high
  digit sets just the available high bits to x. For a five-bit word 1f is
  valid, 20 is out of range, and x4 means x0100.
- Use b: followed by exactly the word width in 0, 1 and lowercase x digits
  to set individual unknown bits.
- Each word increments the address. Use @ followed by a hexadecimal index
  to seek to an absolute word address. A seek must have data before another
  seek or end of file. Holes keep the original contents. Empty images,
  repeated addresses and out-of-range writes are errors.

### Binding images

Use --image NAME=PATH on check, run, suite, sweep, truth, xprop, reach, timing, margins, capture, cone or crossings.
Repeat the option once per distinct memory. For equiv, use --left-image
NAME=PATH and --right-image NAME=PATH independently. Put the options after
the netlist paths and before any end-of-options marker. The path points to
a regular file relative to the current directory, or an absolute path.

NAME is the memory's output signal, without a range. For a memory directly
driving a module output use the caller's name. For a local memory use its
[instance path](modules.md#slices-and-local-names), such as core__rom_data.
Each suite scenario starts from the loaded contents. The simulator rejects
an image as a VCD destination, including a hard link to the image.
