#pragma once

#include "model.hpp"

#include <set>
#include <utility>

namespace ew {
// Only window boundaries and activity on subscribed bits require work.
class WindowChecks {
    const std::vector<Window>& checks;
    std::vector<std::pair<Time, Id>> boundaries;
    std::size_t cursor = 0;
    std::unordered_map<Id, std::set<Id>> subscribers;
    std::vector<Id> queued;
    std::vector<bool> active, dirty;

    void mark(Id check);
    void subscribe(Id check);
    void retire(Id check);

public:
    explicit WindowChecks(const std::vector<Window>& specs);
    std::optional<Time> next_time() const {
        if (cursor == boundaries.size()) return {};
        return boundaries[cursor].first;
    }
    void observe(Time now, std::span<const Bit> values, std::span<const Id> touched,
                 Stats& stats, Observer& out);
};
} // namespace ew
