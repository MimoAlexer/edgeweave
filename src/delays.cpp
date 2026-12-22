#include "delays.hpp"

#include <iostream>
#include <stdexcept>
#include <utility>

namespace ew {
namespace {
DelayAxis parse_axis(const Circuit& c, std::string_view spec) {
    const auto equal = spec.find('=');
    if (equal == spec.npos) throw std::invalid_argument("--delay needs SIGNAL=START:STOP[:STEP]");
    auto name = spec.substr(0, equal);
    unsigned mask = DelayAxis::both;
    if (const auto dot = name.find('.'); dot != name.npos) {
        const auto axis = name.substr(dot + 1);
        if (axis == "rise") mask = DelayAxis::rise;
        else if (axis == "fall") mask = DelayAxis::fall;
        else if (axis == "low") mask = DelayAxis::low;
        else if (axis == "high") mask = DelayAxis::high;
        else if (axis == "first") mask = DelayAxis::first;
        else throw std::invalid_argument("unknown --delay property '" + std::string(axis) + "'");
        name = name.substr(0, dot);
    }
    DelayAxis dim{c.resolve(selector(name))};
    dim.mask = mask;
    spec.remove_prefix(equal + 1);
    const auto split = spec.find(':');
    dim.start = dim.end = parse_time(spec.substr(0, split));
    if (split != spec.npos) {
        spec.remove_prefix(split + 1);
        const auto stride = spec.find(':');
        dim.end = parse_time(spec.substr(0, stride));
        if (stride != spec.npos) dim.step = parse_time(spec.substr(stride + 1));
    }
    if (dim.start > dim.end || !dim.step) throw std::invalid_argument("delay ranges must ascend with a positive step");
    return dim;
}
} // namespace

DelayGrid::DelayGrid(const Circuit& c, const std::vector<std::string>& specs, std::optional<Time> bound) {
    const auto limit = bound.value_or(std::numeric_limits<Time>::max());
    for (const auto& spec : specs) axes.push_back(parse_axis(c, spec));
    std::vector<unsigned char> touched(c.visible_count());
    for (auto& dim : axes) {
        // Test the quotient before adding one. A range may span all 2^64 times.
        const auto intervals = (dim.end - dim.start) / dim.step;
        if (intervals >= limit / cases) {
            if (bound) throw std::invalid_argument("sweep exceeds --max-cases");
            throw std::invalid_argument("delay grid exceeds 64-bit case count");
        }
        dim.count = intervals + 1;
        cases *= dim.count;
        for (Id id = dim.view.first; id < dim.view.first + dim.view.width; ++id) {
            const auto kind = c.nodes[id].kind;
            if (kind == Kind::input || kind == Kind::constant) {
                throw std::invalid_argument("cannot set delay on '" + c.nodes[id].name + "'");
            }
            auto mask = dim.mask;
            if (kind == Kind::clock) {
                if (!dim.start) throw std::invalid_argument("clock durations and first edge must be positive");
                if (mask == DelayAxis::both) mask = DelayAxis::low | DelayAxis::high;
                if (mask & DelayAxis::both) throw std::invalid_argument("clocks use .low, .high or .first");
            } else if (mask > DelayAxis::both) {
                throw std::invalid_argument("only periodic clocks accept .low, .high or .first");
            } else if (mask != DelayAxis::both && (!is_gate(kind) || !dim.start)) {
                throw std::invalid_argument("individual rise and fall delays require positive gate or read delays");
            }
            if (touched[id] & mask) {
                throw std::invalid_argument("overlapping --delay at '" + c.nodes[id].name + "'");
            }
            touched[id] |= static_cast<unsigned char>(mask);
        }
    }
    for (Id id = 0; id < touched.size(); ++id) {
        if ((touched[id] & DelayAxis::both) && touched[id] != DelayAxis::both && !c.nodes[id].delay) {
            throw std::invalid_argument("set both rise and fall delays on zero-delay '" + c.nodes[id].name + "'");
        }
    }
}

void DelayGrid::configure(Circuit& c, Time index) {
    if (index >= cases) throw std::invalid_argument("--case is outside the delay grid");
    for (auto it = axes.rbegin(); it != axes.rend(); ++it) {
        it->value = it->start + (index % it->count) * it->step;
        index /= it->count;
        for (Id i = 0; i < it->view.width; ++i) {
            auto& n = c.nodes[it->view.first + i];
            if (it->mask == DelayAxis::first) {
                c.clock_starts[it->view.first + i] = it->value;
            } else if (it->mask == DelayAxis::rise || it->mask == DelayAxis::low) {
                n.fall_delay = n.fall();
                n.delay = it->value;
            } else if (it->mask == DelayAxis::fall || it->mask == DelayAxis::high) {
                n.fall_delay = it->value;
            } else {
                n.delay = it->value;
                n.fall_delay = 0;
            }
        }
    }
}

void Replay::apply(Circuit& c, bool stats) const {
    if (specs.empty()) {
        if (index) throw std::invalid_argument("--case requires at least one --delay");
        return;
    }
    DelayGrid grid(c, specs);
    if (grid.cases > 1 && !index) throw std::invalid_argument("use --case INDEX to select one delay combination");
    grid.configure(c, index.value_or(0));
    if (stats) {
        std::cerr << "case=" << index.value_or(0) << " cases=" << grid.cases;
        for (const auto& dim : grid.axes) std::cerr << " delay." << dim.label() << '=' << dim.value;
        std::cerr << '\n';
    }
}

void select_probes(Circuit& c, const std::vector<std::string>& names) {
    if (names.empty()) return;
    std::vector<View> selected;
    std::vector<bool> seen(c.visible_count());
    for (const auto& name : names) {
        auto view = c.resolve(selector(name));
        for (Id id = view.first; id < view.first + view.width; ++id) {
            if (seen[id]) throw std::invalid_argument("overlapping --signals at '" + c.nodes[id].name + "'");
            seen[id] = true;
        }
        selected.push_back(std::move(view));
    }
    c.probes = std::move(selected);
}
} // namespace ew
