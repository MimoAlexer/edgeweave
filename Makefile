CXX ?= c++
PYTHON ?= python3
VERSION := $(strip $(shell cat VERSION))
CXXFLAGS ?= -O2
VERSION_DEFINE = -DEDGEWEAVE_VERSION='"$(VERSION)"'
WARNINGS = -Wall -Wextra -Wpedantic -Wconversion -Wshadow
BUILD ?= build
BIN ?= edgeweave
SOURCES := $(wildcard src/*.cpp)
OBJECTS := $(patsubst src/%.cpp,$(BUILD)/%.o,$(SOURCES))

.PHONY: all test demo bench study probe-study sanitize package
all: $(BIN)

$(BIN): $(OBJECTS)
	$(CXX) $(CXXFLAGS) -pthread $(LDFLAGS) $^ $(LDLIBS) -o $@

$(BUILD)/main.o: VERSION

$(BUILD)/%.o: src/%.cpp | $(BUILD)
	$(CXX) $(CPPFLAGS) $(VERSION_DEFINE) $(CXXFLAGS) -std=c++20 -pthread $(WARNINGS) -MMD -MP -c $< -o $@

$(BUILD):
	mkdir -p $@

-include $(OBJECTS:.o=.d)

test: $(BIN)
	@set -e; for suite in tests/*.py; do \
		echo "Running $$suite"; \
		$(PYTHON) "$$suite" "$(abspath $(BIN))"; \
	done

demo: $(BIN) | $(BUILD)
	"$(abspath $(BIN))" campaign examples/serial6.ew --times 0:20:4 --until 40 --signals 'serial,q[3:2]' --distinguish --require-unique --stats > $(BUILD)/locate.csv
	"$(abspath $(BIN))" campaign examples/serial6.ew --times 0:20:4 --until 40 --signals 'serial,q[3]' --distinguish --require-unique --stats > $(BUILD)/ambiguous.csv || test "$$?" = 1
	"$(abspath $(BIN))" run examples/serial6.ew --until 40 --observe $(BUILD)/locate.csv --quiet --stats
	"$(abspath $(BIN))" run examples/serial6.ew --until 40 --signals 'serial,q[3:2]' --flip '0:q[0]' --vcd $(BUILD)/merge-first.vcd --quiet
	"$(abspath $(BIN))" run examples/serial6.ew --until 40 --signals 'serial,q[3:2]' --flip '4:q[5]' --vcd $(BUILD)/merge-second.vcd --quiet
	"$(abspath $(BIN))" compare $(BUILD)/merge-first.vcd $(BUILD)/merge-second.vcd --from 4 --quiet --stats
	"$(abspath $(BIN))" campaign examples/serial6.ew --times 0:3 --minimum-samples --stats > $(BUILD)/plan.csv
	"$(abspath $(BIN))" run examples/serial6.ew --observe $(BUILD)/plan.csv --vcd $(BUILD)/serial-good.vcd --stats
	"$(abspath $(BIN))" run examples/serial6.ew --observe $(BUILD)/plan.csv --flip '1:q[2]' --vcd $(BUILD)/serial-upset.vcd --stats || test "$$?" = 1
	"$(abspath $(BIN))" campaign examples/serial6.ew --times 0:248:4 --until 271 --signals 'q[1:0]' --minimum-samples --stats > $(BUILD)/pair.csv
	"$(abspath $(BIN))" run examples/serial6.ew --observe $(BUILD)/pair.csv --until 271 --quiet --stats
	"$(abspath $(BIN))" campaign examples/guard8.ew --state 001000000 --times 0:4 --bits 'ext,q[5]' --signals alarm --until 25 --detect-within 5 --stats > $(BUILD)/alarm.csv
	"$(abspath $(BIN))" campaign examples/guard8.ew --state 001000000 --times 0:4 --bits 'ext,q[5]' --signals alarm --until 25 --detect-within 4 --quiet || test "$$?" = 1
	"$(abspath $(BIN))" run examples/guard8.ew --state 001000000 --flip '3:q[5]' --vectors examples/guard_data.csv --until 25 --vcd $(BUILD)/guard-data.vcd --stats
	"$(abspath $(BIN))" run examples/guard8.ew --state 001000000 --flip '3:ext' --vectors examples/guard_parity.csv --until 25 --vcd $(BUILD)/guard-parity.vcd --stats
	"$(abspath $(BIN))" run examples/guard8.ew --state 001000000 --flip '5:q[5]' --vectors examples/guard_split.csv --until 25 --vcd $(BUILD)/guard-split.vcd --stats
	"$(abspath $(BIN))" run examples/phase7.ew --flip '12:q[4]' --flip '14:q[5]' --vectors examples/spacing12.csv --until 27 --vcd $(BUILD)/early.vcd --stats
	"$(abspath $(BIN))" run examples/phase7.ew --flip '13:q[4]' --flip '15:q[5]' --vectors examples/spacing13.csv --until 27 --vcd $(BUILD)/late.vcd --stats
	"$(abspath $(BIN))" capture examples/phase7.ew --register q --signals q,phase,syndrome,next --flip '13:q[4]' --flip '15:q[5]' --from 15 --until 15 > $(BUILD)/flip-edge.csv
	"$(abspath $(BIN))" run examples/phase7.ew --flip 12:0010000 --flip 14:0100000 --delay q=2 --until 27 > $(BUILD)/delayed-upset.csv
	"$(abspath $(BIN))" check examples/scan4.ew --storage > $(BUILD)/scan-map.csv
	"$(abspath $(BIN))" basins examples/scan4.ew --replay-upset 0001010:1001010 --stats > $(BUILD)/scan-pair.csv
	"$(abspath $(BIN))" equiv examples/scan4.ew examples/scan4.ew --clocked --signals echo --right-state 1001010 --stats
	"$(abspath $(BIN))" run examples/scan4.ew --vectors examples/scan4.csv --until 27 --vcd $(BUILD)/scan-clean.vcd --stats
	"$(abspath $(BIN))" run examples/scan4.ew --vectors examples/scan4.csv --state 1001010 --until 27 --vcd $(BUILD)/scan-shift.vcd --stats
	"$(abspath $(BIN))" compare $(BUILD)/scan-clean.vcd $(BUILD)/scan-shift.vcd --signals echo --quiet --stats
	@echo "Expect the changed memory cell to be observable on echo at 12 ns."
	"$(abspath $(BIN))" equiv examples/scan4.ew examples/scan4.ew --clocked --signals echo --right-state 0001110 --replay > $(BUILD)/scan-first.csv || test "$$?" = 1
	"$(abspath $(BIN))" run examples/scan4.ew --state 0001110 --vectors $(BUILD)/scan-first.csv --until 27 --vcd $(BUILD)/scan-fault.vcd --stats || test "$$?" = 1
	"$(abspath $(BIN))" compare $(BUILD)/scan-clean.vcd $(BUILD)/scan-fault.vcd --signals bank,echo || test "$$?" = 1
	"$(abspath $(BIN))" basins examples/phase7.ew --upsets initial --recover-within 1 --stats > $(BUILD)/single.csv
	"$(abspath $(BIN))" basins examples/phase7.ew --upsets initial --weight 2 --stats > $(BUILD)/double.csv
	@echo "Disabling syndrome correction leaves 64 single-bit errors out of phase."
	"$(abspath $(BIN))" basins examples/phase7.ew --image mask=examples/trust.hex --upsets initial --details --recover-within 1 --stats > $(BUILD)/parity.csv || test "$$?" = 1
	"$(abspath $(BIN))" run examples/phase7.ew --vectors examples/phase7.csv --until 165 --vcd $(BUILD)/phase7.vcd --stats
	"$(abspath $(BIN))" basins examples/fade.ew --converge 00000000 --stats
	"$(abspath $(BIN))" basins examples/spiral.ew --converge 0000000000000000 --stats
	"$(abspath $(BIN))" basins examples/spiral.ew --set gain=01000001 --stats > $(BUILD)/spiral.csv
	"$(abspath $(BIN))" basins examples/spiral.ew --set gain=01000001 --orbit initial
	"$(abspath $(BIN))" run examples/spiral.ew --vectors examples/spiral65.csv --until 23 --vcd $(BUILD)/spiral.vcd --stats
	"$(abspath $(BIN))" switching examples/mask_output.ew --vectors examples/mask_gray.csv --gates --group total --window 1 --peak-budget 200 --stats > $(BUILD)/steady.csv
	@echo "Expect the input mask to exceed the same peak budget at 171 ns."
	"$(abspath $(BIN))" switching examples/mask_inputs.ew --vectors examples/mask_gray.csv --gates --group total --window 1 --peak-budget 200 --stats > $(BUILD)/burst.csv || test "$$?" = 1
	"$(abspath $(BIN))" switching examples/mask_inputs.ew --vectors examples/mask_gray.csv --gates --group total --window 29 --stats
	"$(abspath $(BIN))" switching examples/hidden.ew --both-phases --gates --budget 6 --stats
	"$(abspath $(BIN))" equiv examples/mask_output.ew examples/mask_inputs.ew --max-cases 131072 --stats
	"$(abspath $(BIN))" switching examples/mask_output.ew --gates --group total --vectors examples/mask_bursts.csv --reject-x --stats
	"$(abspath $(BIN))" switching examples/mask_inputs.ew --gates --group total --vectors examples/mask_bursts.csv --reject-x --stats > $(BUILD)/mask.csv
	"$(abspath $(BIN))" switching examples/mask_inputs.ew --gates --group total --vectors examples/mask_shifted.csv --reject-x --stats
	"$(abspath $(BIN))" run examples/qproduct.ew --vectors examples/qproduct.csv --vcd $(BUILD)/qproduct.vcd --stats
	"$(abspath $(BIN))" run examples/serial_mul.ew --vectors examples/serial_mul.csv --vcd $(BUILD)/serial_mul.vcd --stats
	"$(abspath $(BIN))" verify examples/serial_mul.ew --stats
	"$(abspath $(BIN))" run examples/midpoint.ew --vectors examples/midpoint.csv --vcd $(BUILD)/midpoint.vcd --stats
	"$(abspath $(BIN))" run examples/thermostat.ew --vectors examples/thermostat.csv --stats
	"$(abspath $(BIN))" verify examples/thermostat.ew --cover --stats
	"$(abspath $(BIN))" histories examples/button_memory.ew --image freeze=examples/wrap.hex --depth 32 --stats > $(BUILD)/persistent.csv
	"$(abspath $(BIN))" histories examples/button_memory.ew --image freeze=examples/wrap.hex --image flip=examples/fair.hex --depth 32 --stats > $(BUILD)/fair.csv
	"$(abspath $(BIN))" histories examples/serial_majority.ew --depth 12 --stats
	"$(abspath $(BIN))" verify examples/serial_majority.ew --cover --stats > $(BUILD)/stream.csv
	"$(abspath $(BIN))" run examples/serial_majority.ew --vectors $(BUILD)/stream.csv --until 95 --vcd $(BUILD)/stream.vcd --quiet --stats
	"$(abspath $(BIN))" verify examples/debounce.ew --stats
	@echo "Expect the same assertion to fail at 315 ns in both the search and replay."
	"$(abspath $(BIN))" verify examples/debounce.ew --image freeze=examples/wrap.hex --stats > $(BUILD)/button.csv || test "$$?" = 1
	"$(abspath $(BIN))" run examples/debounce.ew --image freeze=examples/wrap.hex --vectors $(BUILD)/button.csv --until 315 --vcd $(BUILD)/button.vcd --quiet --stats || test "$$?" = 1
	"$(abspath $(BIN))" run examples/transaction.ew --vcd $(BUILD)/transaction.vcd --stats
	"$(abspath $(BIN))" capture examples/transaction.ew --register word --only-hidden
	"$(abspath $(BIN))" run examples/clock_walk.ew --signals miss,seen --vcd $(BUILD)/clock_walk.vcd --stats
	"$(abspath $(BIN))" capture examples/clock_walk.ew --register seen --signals pulse --phase sample --from 1000
	"$(abspath $(BIN))" run examples/pulse_sampler.ew --delay tick=24:25 --delay tick.first=2:48:2 --case 27 --signals seen --stats
	"$(abspath $(BIN))" run examples/counter.ew --vcd $(BUILD)/counter.vcd --stats
	"$(abspath $(BIN))" cone examples/counter.ew --signals q1 --stats > $(BUILD)/counter.dot
	"$(abspath $(BIN))" run examples/pulse.ew --vcd $(BUILD)/pulse.vcd --stats
	"$(abspath $(BIN))" run examples/shift.ew --vectors examples/hold.csv --vcd $(BUILD)/hold.vcd --stats
	"$(abspath $(BIN))" reach examples/vending.ew --target vend=1 --target credit=000 --stats > $(BUILD)/vending.csv
	"$(abspath $(BIN))" run examples/vending.ew --vectors $(BUILD)/vending.csv --until 25 --vcd $(BUILD)/vending.vcd --stats
	"$(abspath $(BIN))" equiv examples/bcd.ew examples/bcd_rom.ew --clocked --stats
	"$(abspath $(BIN))" run examples/alu.ew --vectors examples/alu.csv --vcd $(BUILD)/alu.vcd --stats
	"$(abspath $(BIN))" run examples/sum_cpu.ew --vcd $(BUILD)/sum_cpu.vcd --stats
	"$(abspath $(BIN))" run examples/cpu.ew --image instruction=examples/skip.hex --vectors examples/skip.csv --vcd $(BUILD)/skip.vcd --stats
	"$(abspath $(BIN))" asm8 examples/triangle.asm > $(BUILD)/triangle.hex
	"$(abspath $(BIN))" disasm8 $(BUILD)/triangle.hex
	"$(abspath $(BIN))" run examples/cpu.ew --image instruction=$(BUILD)/triangle.hex --vectors examples/triangle.csv --until 745 --quiet --vcd $(BUILD)/triangle.vcd --stats
	"$(abspath $(BIN))" xprop examples/unknown_carry.ew --examples --stats
	"$(abspath $(BIN))" faults examples/ripple8.ew --compact --stats > $(BUILD)/four.csv
	"$(abspath $(BIN))" run examples/ripple8.ew --vectors $(BUILD)/four.csv --quiet --stats
	"$(abspath $(BIN))" faults examples/ripple8.ew --vectors $(BUILD)/four.csv --only-undetected --stats
	"$(abspath $(BIN))" faults examples/ripple8.ew --vectors examples/ripple_sparse.csv --compact --stats > $(BUILD)/kept.csv
	"$(abspath $(BIN))" run examples/ripple8.ew --vectors $(BUILD)/kept.csv --quiet --stats
	"$(abspath $(BIN))" faults examples/ripple8.ew --signals 'result[8],result[4]' --minimum --stats > $(BUILD)/nine.csv
	"$(abspath $(BIN))" run examples/ripple8.ew --vectors $(BUILD)/nine.csv --quiet --stats
	"$(abspath $(BIN))" run examples/ripple8.ew --vectors examples/ripple.csv --vcd $(BUILD)/ripple.vcd --stats
	"$(abspath $(BIN))" sweep examples/mux_hazard.ew --delay mux=6:8 --from 30 --signals mux,sampled --stats > $(BUILD)/handoff.csv
	"$(abspath $(BIN))" run examples/mux_hazard.ew --delay old_path=0:12 --delay new_path=0:12 --delay mux=0:12 --delay tick=40:64 --case 11560 --signals mux,sampled,guarded --quiet --vcd $(BUILD)/handoff.vcd --stats
	"$(abspath $(BIN))" run examples/pulse_train.ew --quiet --vcd $(BUILD)/pulse_train.vcd --stats
	"$(abspath $(BIN))" run examples/buffer_order.ew --vectors examples/pulse_train.csv --signals ordered,reversed --vcd $(BUILD)/order.vcd
	"$(abspath $(BIN))" timing examples/edge_path.ew --edges --signals straight,inverted
	"$(abspath $(BIN))" run examples/edge_path.ew --quiet --vcd $(BUILD)/edges.vcd --stats
	"$(abspath $(BIN))" margins examples/margins.ew --setup 3 --hold 4 --until 58 --signals guarded --stats
	"$(abspath $(BIN))" capture examples/hidden.ew --register seen --only-hidden --stats
	"$(abspath $(BIN))" equiv examples/library_adder.ew examples/library_adder.ew --library examples/lib/word.ew --left-library examples/lib/cell_or.ew --right-library examples/lib/cell_xor.ew --stats

study: $(BIN)
	$(PYTHON) tools/diagnosis_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/serial_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/guard_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/spacing_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/scan_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/upset_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/feedback_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/burst_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/isolation_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/qproduct_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/midpoint_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/persistence_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/stream_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/button_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/clock_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/carry_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/hazard_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/pulse_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/edge_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/capture_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/fault_study.py "$(abspath $(BIN))"
	$(PYTHON) tools/fault_count.py
	$(PYTHON) tools/probe_study.py "$(abspath $(BIN))"

probe-study: $(BIN)
	$(PYTHON) tools/probe_study.py "$(abspath $(BIN))" --all

bench: $(BIN)
	$(PYTHON) tools/benchmark.py "$(abspath $(BIN))"

sanitize:
	$(MAKE) BUILD=build/sanitized BIN=build/sanitized/edgeweave CXXFLAGS="-O1 -g -fno-omit-frame-pointer -fno-pie -no-pie -fsanitize=address,undefined -D_GLIBCXX_ASSERTIONS" test

package:
	$(PYTHON) tools/package.py

.PHONY: verify-release verify-all
verify-release: package
	$(PYTHON) tools/verify_release.py

verify-all: package
	$(PYTHON) tools/verify_release.py --all-probes
