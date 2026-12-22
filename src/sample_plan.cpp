#include "sample_plan.hpp"

#include <algorithm>
#include <bit>
#include <tuple>

namespace ew {
namespace {
// An interval covers all endpoints between its two bounds. Fill long
// runs a machine word at a time, taking care to never shift by 64.
void mark(std::span<Mask> row, Id first, Id last, CoverBudget& work) {
    const Id low = first / 64, high = last / 64;
    work.spend(high - low + 1);
    const Mask prefix = ~Mask{0} << (first % 64);
    const Mask suffix = ~Mask{0} >> (63 - last % 64);
    if (low == high) {
        row[low] |= prefix & suffix;
    } else {
        row[low] |= prefix;
        row[high] |= suffix;
        for (Id word = low + 1; word < high; ++word) row[word] = ~Mask{0};
    }
}

Id cost(Id size) { return size * std::bit_width(size); }
} // namespace

SamplePlan minimum_samples(std::vector<DetectionWindow>& windows, CoverBudget& work) {
    SamplePlan plan;
    if (windows.empty()) return plan;
    work.spend(windows.size());
    Id prev = no_id;
    for (const auto& span : windows) {
        if (span.trial != prev) ++plan.targets;
        prev = span.trial;
    }
    plan.single = plan.targets == windows.size();
    work.spend(cost(windows.size()));
    if (plan.single) {
        // The earliest closing interval forces a point. Moving that point
        // to the close preserves every other interval it could have hit.
        std::sort(windows.begin(), windows.end(), [](const auto& a, const auto& b) {
            return std::tie(a.last, a.first) < std::tie(b.last, b.first);
        });
        std::optional<Time> previous;
        work.spend(windows.size());
        for (const auto& span : windows) {
            if (previous != span.last) ++plan.candidates;
            previous = span.last;
            if (plan.times.empty() || plan.times.back() < span.first) plan.times.push_back(span.last);
        }
        plan.search.lower_bound = plan.times.size();
        return plan;
    }

    // With recurring windows the same shift still proves that the union
    // of all right endpoints contains an optimum. Choosing the earliest
    // deadline greedily is no longer sound because a trial can recur.
    std::vector<Time> endpoints;
    endpoints.reserve(windows.size());
    for (const auto& span : windows) endpoints.push_back(span.last);
    std::sort(endpoints.begin(), endpoints.end());
    endpoints.erase(std::unique(endpoints.begin(), endpoints.end()), endpoints.end());
    plan.candidates = endpoints.size();
    const Id words = (plan.candidates + 63) / 64;
    if (plan.targets > (8 * 1024 * 1024) / words) {
        throw std::invalid_argument("sample search matrix exceeds 64 MiB");
    }
    work.spend(plan.targets * words);
    work.spend(plan.candidates);
    std::vector<Mask> matrix(plan.targets * words);
    std::vector<std::uint32_t> scores(plan.candidates);
    std::vector<Id> incumbent;
    auto column = [&](Time t) {
        work.spend(std::bit_width(plan.candidates));
        return static_cast<Id>(std::lower_bound(endpoints.begin(), endpoints.end(), t) - endpoints.begin());
    };
    Id row = 0;
    prev = no_id;
    for (const auto& span : windows) {
        const Id first = column(span.first), last = column(span.last);
        if (prev != span.trial) {
            ++row;
            if (!scores[last]++) incumbent.push_back(last);
        }
        prev = span.trial;
        mark(std::span(matrix).subspan((row - 1) * words, words), first, last, work);
    }
    auto tests = minimum_cover(matrix, scores, std::move(incumbent), work, plan.search);
    work.spend(tests.size());
    for (auto test : tests) plan.times.push_back(endpoints[test]);
    return plan;
}
} // namespace ew
