#pragma once

#include "table.hpp"

namespace ew {
// An exhaustive assignment index and a timestamp are distinct domains.
// Keep matrix columns dense even when a vector file spans centuries.
class FaultPatterns {
    struct Frame {
        Time time;
        Id drives, checks; // cumulative ends in the sorted event lists
    };
    const Circuit& c;
    std::optional<Assignments> exhaustive;
    Stimulus events;
    std::vector<View> checked;
    std::vector<Frame> frames;
    std::vector<Mask> observed;
    std::vector<Id> marked, variable;
    std::vector<Plane> values;
    Id cursor = 0;

    TableOptions configure(TableOptions options, const std::optional<std::string>& path);
    std::span<const Point> expectations(Id frame) const;

public:
    const Pinout pins;
    FaultPatterns(const Circuit& circuit, const TableOptions& options,
                  const std::optional<std::string>& path);
    Pinout evaluation_pins() const;
    const std::vector<View>& replay_outputs() const {
        return observed.empty() ? pins.outputs : checked;
    }
    bool timed() const { return bool(events.vector_file); }
    Time size() const { return exhaustive ? exhaustive->size() : frames.size(); }
    Time label(Time index) const { return timed() ? frames[static_cast<Id>(index)].time : index; }
    Time event_work() const { return events.drives.size() + events.checks.size(); }
    void rewind();
    std::span<const Plane> batch(Time first, unsigned count);
    bool valid(const Table& table, Time first, unsigned count) const;
    Mask observations(Id id) const { return observed.empty() ? ~Mask{0} : observed[id]; }
};
} // namespace ew
