#pragma once
#include "stepper.hpp"

namespace ew {
// Observe every reachable transition before a step commits its register
// outputs. One mask bit corresponds to one input choice in the batch.
class Verification {
    const Circuit& c;
    const std::string_view source;
    const bool single_run;
    std::vector<Mask> enabled;
    std::vector<bool> covered;
    Id coverage = 0;
    Id failure = no_id;
    std::string message;

public:
    Verification(const Circuit& circuit, std::string_view path, bool single_run);
    // The suffix of a --cover state key records the rules qualified on
    // that exact path. An empty previous suffix denotes initialization.
    void append_progress(std::string& key, std::string_view previous, unsigned lane);
    Mask complete(std::string_view previous, Mask eligible);
    Mask inspect(const Stepper& machine, bool high, unsigned count);
    const SampleRule& failed_rule() const { return c.samples.at(failure); }
    std::string_view report(bool hit, bool bounded, Time depth, Time time) const;
    void stats() const;
};
} // namespace ew
