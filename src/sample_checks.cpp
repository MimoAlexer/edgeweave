#include "sample_checks.hpp"

#include <algorithm>
#include <sstream>

namespace ew {
std::string sample_message(const Circuit& c, const SampleRule& r, SampleFailure reason,
                           std::string_view actual) {
    std::ostringstream diagnostic;
    if (reason == SampleFailure::no_sample) {
        diagnostic << "no qualifying sample on " << r.anchor.name;
        if (r.guard != no_id) diagnostic << " when " << c.nodes[r.guard].name << "=1";
    } else if (reason == SampleFailure::unknown_guard) {
        diagnostic << "sampling " << r.anchor.name << ", guard " << c.nodes[r.guard].name << " is x";
    } else {
        diagnostic << "sampling " << r.anchor.name << ", expected " << r.target.name;
        if (r.pattern.empty()) diagnostic << " to be known";
        else diagnostic << '=' << r.pattern;
        diagnostic << ", got " << actual;
    }
    return diagnostic.str();
}

SampleChecks::SampleChecks(const std::vector<SampleRule>& specs)
    : rules(specs), seen(specs.size()) {
    for (Id i = 0; i < rules.size(); ++i) subscribers[rules[i].anchor.first].push_back(i);
}

void SampleChecks::observe(Time now, std::span<const Bit> values, std::span<const Id> triggered,
                           Stats& stats, Observer& out) {
    ready.clear();
    for (Id reg : triggered) {
        if (auto it = subscribers.find(reg); it != subscribers.end()) {
            ready.insert(ready.end(), it->second.begin(), it->second.end());
        }
    }
    // Clock scheduling and declaration order must not affect diagnostics.
    if (!std::is_sorted(ready.begin(), ready.end())) std::sort(ready.begin(), ready.end());
    for (Id id : ready) {
        const auto& rule = rules[id];
        const auto guard = rule.guard == no_id ? Bit::high : values[rule.guard];
        if (guard == Bit::low) continue;
        seen[id] = true;
        ++stats.checks;
        if (guard == Bit::x) {
            ++stats.failures;
            out.failed_sample(rule, now, values, SampleFailure::unknown_guard);
        } else if (!matches(rule.target, rule.pattern, values)) {
            ++stats.failures;
            out.failed_sample(rule, now, values, SampleFailure::mismatch);
        }
    }
}

void SampleChecks::finish(Time end, Stats& stats, Observer& out) const {
    for (Id i = 0; i < rules.size(); ++i) {
        if (seen[i]) continue;
        ++stats.checks;
        ++stats.failures;
        out.failed_sample(rules[i], end, {}, SampleFailure::no_sample);
    }
}
} // namespace ew
