#pragma once
#include "model.hpp"

namespace ew {
std::string sample_message(const Circuit& c, const SampleRule& rule, SampleFailure reason,
                           std::string_view actual);

// Unlike time windows, these assertions read the register sampling
// snapshot. No full signal snapshot or extra event is necessary.
class SampleChecks {
    const std::vector<SampleRule>& rules;
    std::unordered_map<Id, std::vector<Id>> subscribers;
    std::vector<bool> seen;
    std::vector<Id> ready;

public:
    explicit SampleChecks(const std::vector<SampleRule>& specs);
    void observe(Time now, std::span<const Bit> values, std::span<const Id> triggered,
                 Stats& stats, Observer& out);
    void finish(Time end, Stats& stats, Observer& out) const;
};
} // namespace ew
