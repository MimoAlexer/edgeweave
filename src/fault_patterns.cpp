#include "fault_patterns.hpp"
#include "plane_ops.hpp"

#include <algorithm>
#include <iostream>
#include <stdexcept>

namespace ew {
TableOptions FaultPatterns::configure(TableOptions options, const std::optional<std::string>& path) {
    if (!path) return options;
    if (!options.inputs.empty() || options.ternary) {
        throw std::invalid_argument("--vectors supplies inputs, omit --inputs and --ternary");
    }
    checked = load_vectors(c, events, *path);
    Id drive = 0, check = 0;
    while (drive < events.drives.size() || check < events.checks.size()) {
        const auto t = check == events.checks.size() ||
                       (drive < events.drives.size() && events.drives[drive].time < events.checks[check].time)
                       ? events.drives[drive].time : events.checks[check].time;
        while (drive < events.drives.size() && events.drives[drive].time == t) ++drive;
        while (check < events.checks.size() && events.checks[check].time == t) ++check;
        if (c.until && t > *c.until) throw std::invalid_argument("vector time exceeds design horizon");
        if (frames.size() >= options.max_cases) throw std::invalid_argument("vector times exceed --max-cases");
        frames.push_back({t, drive, check});
    }
    // A check column may be entirely blank. Preserve it in sparse
    // exports without growing either the validation or the fault cone.
    std::vector<bool> active(c.visible_count());
    for (const auto& p : events.checks) active[p.signal] = true;
    if (options.outputs.empty() && !events.checks.empty()) {
        for (const auto& view : checked) {
            if (active[view.first]) options.outputs.push_back(view.name);
        }
        observed.resize(c.visible_count());
    } else {
        std::erase_if(checked, [&](const auto& view) { return !active[view.first]; });
    }
    return options;
}

FaultPatterns::FaultPatterns(const Circuit& circuit, const TableOptions& options,
                             const std::optional<std::string>& path)
    : c(circuit), pins(c, configure(options, path)) {
    if (!timed()) {
        exhaustive.emplace(pins.input_bits, options);
        return;
    }
    variable.resize(c.visible_count(), no_id);
    Id column = 0;
    for (const auto& view : pins.inputs) {
        for (Id bit = view.width; bit; --bit) variable[view.first + bit - 1] = column++;
    }
    values.resize(column);
    rewind();
}

Pinout FaultPatterns::evaluation_pins() const {
    Pinout live = pins;
    // An explicit --signals changes fault observation but cannot bypass
    // independent checks of the good circuit elsewhere in the file.
    if (timed() && observed.empty()) {
        for (const auto& view : checked) {
            live.outputs.push_back(view);
            live.output_bits += view.width;
        }
    }
    return live;
}

std::span<const Point> FaultPatterns::expectations(Id frame) const {
    const auto first = frame ? frames[frame - 1].checks : 0;
    return std::span<const Point>(events.checks).subspan(first, frames[frame].checks - first);
}

void FaultPatterns::rewind() {
    if (!timed()) return;
    cursor = 0;
    for (Id id = 0; id < variable.size(); ++id) {
        if (variable[id] != no_id) values[variable[id]] = constant(c.nodes[id].initial);
    }
}

std::span<const Plane> FaultPatterns::batch(Time first, unsigned count) {
    if (exhaustive) return exhaustive->batch(first, count);
    // Drives write the lane and its entire suffix. Thus lane 63 holds
    // the final value even in a partial batch. Skipping rows during
    // replay still consumes every intervening drive before lane zero.
    for (auto& word : values) word = constant(word.bit(63));
    for (auto id : marked) observed[id] = 0;
    marked.clear();
    for (unsigned lane = 0; lane < count; ++lane) {
        const auto frame = static_cast<Id>(first + lane);
        const auto keep = low_bits(lane);
        while (cursor < frames[frame].drives) {
            const auto& drive = events.drives[cursor++];
            auto& prev = values[variable[drive.signal]];
            const auto next = constant(drive.value);
            prev = {(prev.zero & keep) | (next.zero & ~keep), (prev.one & keep) | (next.one & ~keep)};
        }
        if (!observed.empty()) {
            for (const auto& p : expectations(frame)) {
                if (!observed[p.signal]) marked.push_back(p.signal);
                observed[p.signal] |= Mask{1} << lane;
            }
        }
    }
    return values;
}

bool FaultPatterns::valid(const Table& table, Time first, unsigned count) const {
    if (!timed()) return true;
    for (unsigned lane = 0; lane < count; ++lane) {
        for (const auto& p : expectations(static_cast<Id>(first + lane))) {
            const auto actual = table.level(p.signal).bit(lane);
            if (actual != p.value) {
                std::cerr << *events.vector_file << ":line " << p.line << ": at " << p.time
                          << " ns, expected " << c.nodes[p.signal].name << '=' << digit(p.value)
                          << ", got " << digit(actual) << " on the fault-free circuit\n";
                return false;
            }
        }
    }
    return true;
}
} // namespace ew
