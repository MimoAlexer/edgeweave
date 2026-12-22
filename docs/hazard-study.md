# Both data inputs stay high. Why does the output dip?

A multiplexer switches from one high input to another. In the ideal
truth table, its output stays high. In a circuit built from two AND
gates and an OR gate, the old path can switch off before the new one
switches on. This is a static-1 hazard.

## See the dip

~~~sh
make -j2
./edgeweave run examples/mux_hazard.ew | ./edgeweave wave - --signals select,mux,safe,sampled,guarded --from 35 --until 64 --width 30
~~~

~~~console
35..64 ns    1 ns per column
          35        45        55
          |....:....|....:....|....:....
select   |_____-------------------------|
mux      |----------_______-------------|
safe     |------------------------------|
sampled  |---------------_______________|
guarded  |------------------------------|
_ low   - high   x unknown   * mixed
~~~

Select rises at 40 ns. The old path goes low at 42 ns, and the new one
goes high at 49 ns. With a 3 ns OR delay, the raw output is low from
45 ns through 51 ns. A register captures that 0 at 50 ns. By 52 ns the
output is high again, but the register still holds the wrong value.

The [netlist](../examples/mux_hazard.ew) adds one redundant term to
protect a second register. The usual selector computes
<code>(¬select ∧ a) ∨ (select ∧ b)</code>. Including
<code>∨ (a ∧ b)</code> preserves every binary truth-table row.
The extra path stays high while both inputs are high. No selector
transition can interrupt it in this experiment.

![Register captures by output delay and rising edge for the fixed 2 ns and 9 ns paths](hazard-study.svg)

The chart holds both path delays fixed. Each row changes the final OR
delay. Each column moves the rising edge. **56 of 325** cells capture a
low value. A delay of 7 ns passes the pulse. A delay of 8 ns suppresses it.

## Vary all four parameters

~~~sh
python3 tools/hazard_study.py ./edgeweave
~~~

The [sweep command](sweep.md) varies each of the three gate delays
independently from 0 through 12 ns, and the first rising edge from 40
through 64 ns. The simulation measures 30 through 70 ns. Startup has
settled by then, and there is only one rising edge in the window.

| Observation | Cases |
| --- | ---: |
| Timing combinations | 54,925 |
| Raw output dipped | 11,050 |
| Raw register captured low | 2,730 |
| Protected output dipped | 0 |
| Protected register captured low | 0 |

These are counts in one integer grid. They are not probabilities of
failure in hardware. The model includes inertial delays and simultaneous
digital events. It does not model analog pulse shapes, metastability or
setup and hold requirements.

## Check the boundary independently

Call the old and new path delays A and B, the OR delay F, and the sample
time T. The gap is B − A. A pulse appears exactly when the gap is
positive and at least F. At equality the scheduled change commits before
the closing edge can cancel it. For a passing pulse, the register captures
low exactly when

~~~text
40 + A + F ≤ T < 40 + B + F
~~~

The [verification script](../tools/hazard_study.py) predicts every field
of all 219,700 signal rows with this rule. It checks both the
[CSV summary](hazard-study.csv) and the picture against regenerated
results. The first five columns count all path pairs by output delay.
The remaining columns describe the fixed pair in the graphic, with 1
for a low capture. Use --quick to check just that slice or --write
to regenerate both artifacts. Running make study checks this experiment
and the [unknown-carry study](carry-study.md).
