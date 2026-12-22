#include "stepper.hpp"
#include "plane_ops.hpp"

#include <stdexcept>

namespace ew {
Stepper::Stepper(const Circuit& circuit, std::span<const View> inputs, bool verify_samples)
    : c(circuit), values(c.nodes.size()) {
    if (c.has_timed_stimulus() || (!verify_samples && !c.samples.empty())) {
        throw std::invalid_argument("use a design without timed drives or checks for state search");
    }
    for (const auto& view : inputs) {
        for (Id bit = view.width; bit > 0; --bit) variables.push_back(view.first + bit - 1);
    }
    for (Id id = 0; id < c.nodes.size(); ++id) {
        const auto& n = c.nodes[id];
        if (n.kind == Kind::clock) {
            if (clock != no_id) throw std::invalid_argument("state search requires a single periodic clock");
            clock = id;
        } else if (n.delay) {
            throw std::invalid_argument(c.location(n.line) +
                                        ": state search requires zero-delay gates and storage");
        } else if (n.kind == Kind::dff) {
            registers.push_back(id);
            if (n.falling) falling = true;
            else rising = true;
        } else if (is_gate(n.kind)) gates.push_back(id);
    }
    if (clock == no_id || registers.empty()) {
        throw std::invalid_argument("state search requires a periodic clock and at least one register");
    }
    for (auto id : registers) {
        if (c.nodes[id].args[1] != clock) {
            throw std::invalid_argument("all storage must use the same periodic clock");
        }
    }
    for (Id id = 0; id < c.nodes.size(); ++id) {
        if (is_gate(c.nodes[id].kind)) gates[c.nodes[id].rank] = id;
    }
    captures.resize(registers.size());
    initial();
}

void Stepper::settle() {
    for (auto id : gates) values[id] = evaluate_gate(c.nodes[id], values);
}

void Stepper::synchronize(Stepper& other) {
    if (c.clock_shape(clock) != other.c.clock_shape(other.clock)) {
        throw std::invalid_argument("clocked comparison requires equal clock durations and first edges");
    }
    // Observe the union of active edges. Inactive registers hold while
    // the other design captures, just as in two independent replays.
    rising = other.rising = rising || other.rising;
    falling = other.falling = falling || other.falling;
}

void Stepper::initial(const Stepper* source) {
    for (Id i = 0; i < values.size(); ++i) values[i] = constant(c.nodes[i].initial);
    if (source) {
        for (Id i = 0; i < variables.size(); ++i) {
            values[variables[i]] = source->values[source->variables[i]];
        }
    }
    settle();
}

Time Stepper::last_depth(Time end) const {
    const auto shape = c.clock_shape(clock);
    if (end < shape.first) return 0;
    const auto remaining = end - shape.first;
    Time count = rising ? 1 + shape.periods(remaining) : 0;
    if (falling && remaining >= shape.high) count += 1 + shape.periods(remaining - shape.high);
    return count;
}

Time Stepper::timestamp(Time depth) const {
    if (!depth) return 0;
    if (depth > last_depth(std::numeric_limits<Time>::max())) {
        throw std::overflow_error("state search exceeds the time domain");
    }
    const auto shape = c.clock_shape(clock);
    const auto whole = rising && falling ? (depth - 1) / 2 : depth - 1;
    const bool fall = falling && (!rising || depth % 2 == 0);
    // The depth check above bounds the full result. Multiply separately
    // to avoid forming low + high when even a single period overflows.
    return shape.first + whole * shape.low + whole * shape.high + (fall ? shape.high : 0);
}

std::string Stepper::key(unsigned lane) const {
    std::string state(key_size(), '0');
    for (Id i = 0; i < registers.size(); ++i) state[i] = digit(values[registers[i]].bit(lane));
    // With both edge types, equal register bits can have different futures.
    if (rising && falling) state.back() = digit(values[clock].bit(lane));
    return state;
}

void Stepper::restore(std::string_view state) {
    // Inputs and clock are replaced by the next batch. Combinational
    // outputs are recomputed before any capture reads them.
    for (Id i = 0; i < registers.size(); ++i) values[registers[i]] = constant(static_cast<Bit>(state[i]));
}

void Stepper::seed(std::span<const Id> order, std::span<const Plane> bits) {
    if (order.size() != registers.size() || order.size() != bits.size()) {
        throw std::logic_error("invalid register seed layout");
    }
    for (Id i = 0; i < order.size(); ++i) values[order[i]] = bits[i];
}

bool Stepper::prepare(std::span<const Plane> inputs, Time depth) {
    const bool high = rising && (!falling || depth % 2);
    values[clock] = constant(high ? Bit::high : Bit::low);
    for (Id i = 0; i < variables.size(); ++i) values[variables[i]] = inputs[i];
    settle();
    return high;
}

void Stepper::commit(bool high) {
    for (Id i = 0; i < registers.size(); ++i) {
        const auto id = registers[i];
        const auto& n = c.nodes[id];
        if (n.falling == high) {
            captures[i] = values[id];
            continue;
        }
        auto data = values[n.args[0]];
        if (n.enable != no_id) data = plane_mux(values[n.enable], values[id], data);
        if (n.reset != no_id) data = plane_mux(values[n.reset], data, constant(n.reset_value));
        captures[i] = data;
    }
    for (Id i = 0; i < registers.size(); ++i) values[registers[i]] = captures[i];
    settle();
}
} // namespace ew
