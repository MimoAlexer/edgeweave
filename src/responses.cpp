#include "responses.hpp"

#include <algorithm>

namespace ew {
ResponseChecks::ResponseChecks(const std::vector<Response>& specs, Time horizon)
    : rules(specs), end(horizon), states(rules.size()) {
    for (Id id = 0; id < rules.size(); ++id) {
        const auto& r = rules[id];
        subscribers[r.trigger].push_back(id);
        for (Id lane = 0; lane < r.target.width; ++lane) {
            if (r.target.first + lane != r.trigger) subscribers[r.target.first + lane].push_back(id);
        }
    }
}

void ResponseChecks::mark(Id id) {
    auto& s = states[id];
    if (!s.queued) ready.push_back(id);
    s.queued = true;
}

void ResponseChecks::evaluate(Id id, Time now, std::span<const Bit> values,
                              Stats& stats, Observer& out) {
    const auto& r = rules[id];
    auto& s = states[id];
    s.queued = false;
    const auto level = values[r.trigger];
    if (now && triggered(r.edge, s.previous, level)) {
        s.pending.push_back(now);
        s.seen = true;
        ++stats.triggers;
    }
    s.previous = level;

    // Trigger times are ordered. All currently eligible requests are a
    // prefix and the same matching sample satisfies every one of them.
    if (!s.pending.empty() && now - s.pending.front() >= r.minimum &&
        matches(r.target, r.pattern, values)) {
        while (!s.pending.empty() && now - s.pending.front() >= r.minimum) {
            s.pending.pop_front();
            ++stats.checks;
        }
    }
    while (!s.pending.empty() && (now == end || now - s.pending.front() >= r.maximum)) {
        ++stats.checks;
        ++stats.failures;
        out.failed_response(r, now, s.pending.front());
        s.pending.pop_front();
    }
    if (now == end && !s.seen) {
        ++stats.checks;
        ++stats.failures;
        out.failed_response(r, now, {});
    }

    // A rule needs only one scheduled wake-up. When its oldest request is
    // eligible but unmatched, a target change wakes us before its deadline.
    // Later requests then share the same match test, if eligible themselves.
    std::optional<Time> next;
    if (!s.pending.empty()) {
        const auto oldest = s.pending.front();
        const auto offset = now - oldest < r.minimum ? r.minimum : r.maximum;
        if (offset <= end - oldest) next = oldest + offset;
    }
    if (next == s.alarm) return;
    if (s.alarm) alarms.erase({*s.alarm, id});
    if (next) alarms.emplace(*next, id);
    s.alarm = next;
}

void ResponseChecks::observe(Time now, std::span<const Bit> values, std::span<const Id> touched,
                             Stats& stats, Observer& out) {
    if (!now || now == end) {
        for (Id i = 0; i < rules.size(); ++i) mark(i);
    } else {
        for (Id bit : touched) {
            if (auto it = subscribers.find(bit); it != subscribers.end()) {
                for (Id id : it->second) mark(id);
            }
        }
        for (auto it = alarms.begin(); it != alarms.end() && it->first == now; ++it) {
            mark(it->second);
        }
    }
    std::sort(ready.begin(), ready.end());
    for (Id id : ready) evaluate(id, now, values, stats, out);
    ready.clear();
}
} // namespace ew
