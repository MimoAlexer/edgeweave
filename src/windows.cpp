#include "windows.hpp"

#include <algorithm>

namespace ew {
bool matches(const View& target, std::string_view pattern, std::span<const Bit> values) {
    for (Id bit = 0; bit < target.width; ++bit) {
        auto actual = values[target.first + bit];
        if (pattern.empty()) {
            if (actual == Bit::x) return false;
        } else {
            const auto expected = pattern[target.width - bit - 1];
            if (expected != '?' && expected != digit(actual)) return false;
        }
    }
    return true;
}

WindowChecks::WindowChecks(const std::vector<Window>& specs)
    : checks(specs), active(specs.size()), dirty(specs.size()) {
    for (Id i = 0; i < checks.size(); ++i) {
        const auto& w = checks[i];
        boundaries.emplace_back(w.first, i);
        if (w.first != w.last) boundaries.emplace_back(w.last, i);
    }
    std::sort(boundaries.begin(), boundaries.end());
}

void WindowChecks::mark(Id check) {
    if (!active[check] || dirty[check]) return;
    queued.push_back(check);
    dirty[check] = true;
}

void WindowChecks::subscribe(Id check) {
    active[check] = true;
    const auto& target = checks[check].target;
    for (Id i = 0; i < target.width; ++i) subscribers[target.first + i].insert(check);
}

void WindowChecks::retire(Id check) {
    active[check] = false;
    const auto& target = checks[check].target;
    for (Id i = 0; i < target.width; ++i) {
        auto it = subscribers.find(target.first + i);
        it->second.erase(check);
        if (it->second.empty()) subscribers.erase(it);
    }
}

void WindowChecks::observe(Time now, std::span<const Bit> values, std::span<const Id> touched,
                           Stats& stats, Observer& out) {
    while (cursor < boundaries.size() && boundaries[cursor].first == now) {
        const auto id = boundaries[cursor++].second;
        if (checks[id].first == now) subscribe(id);
        mark(id);
    }
    for (Id bit : touched) {
        auto it = subscribers.find(bit);
        if (it != subscribers.end()) {
            for (Id check : it->second) mark(check);
        }
    }
    std::sort(queued.begin(), queued.end()); // diagnostics in source order
    for (Id id : queued) {
        dirty[id] = false;
        const auto& w = checks[id];
        const bool match = matches(w.target, w.pattern, values);
        const bool eventual = w.condition == Condition::eventually;
        const bool decided = eventual ? match : !match;
        if (!decided && now != w.last) continue;
        ++stats.checks;
        if (!match) {
            ++stats.failures;
            out.failed_window(w, now, values);
        }
        retire(id);
    }
    queued.clear();
}
} // namespace ew
