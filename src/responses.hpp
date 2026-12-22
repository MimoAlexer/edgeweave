#pragma once
#include "model.hpp"

#include <deque>
#include <set>
#include <utility>

namespace ew {
class ResponseChecks {
    struct State {
        std::deque<Time> pending;
        std::optional<Time> alarm;
        Bit previous = Bit::x;
        bool seen = false, queued = false;
    };
    const std::vector<Response>& rules;
    const Time end;
    std::vector<State> states;
    std::unordered_map<Id, std::vector<Id>> subscribers;
    std::set<std::pair<Time, Id>> alarms;
    std::vector<Id> ready;

    void mark(Id id);
    void evaluate(Id id, Time now, std::span<const Bit> values, Stats& stats, Observer& out);

public:
    ResponseChecks(const std::vector<Response>& rules, Time horizon);
    std::optional<Time> next_time(Time now) const {
        if (rules.empty() || now == end) return {};
        return alarms.empty() ? end : alarms.begin()->first;
    }
    void observe(Time now, std::span<const Bit> values, std::span<const Id> touched,
                 Stats& stats, Observer& out);
};
} // namespace ew
