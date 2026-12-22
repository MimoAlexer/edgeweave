#include "separation.hpp"

namespace ew::campaign_detail {
Scope scope_from(std::string_view name) {
    if (name == "all") return Scope::all;
    if (name == "bit") return Scope::bit;
    if (name == "time") return Scope::time;
    if (name == "known-bit") return Scope::known_bit;
    if (name == "known-time") return Scope::known_time;
    throw std::invalid_argument("--pair-scope needs all, bit, time, known-bit or known-time");
}

// Each block of 'sites' trials shares an injection time. The physical
// storage order repeats in every block, independent of filter order.
bool Separation::selected(Id i, Id j) const {
    switch (scope) {
    case Scope::all: return true;
    case Scope::bit: return i % sites != j % sites;
    case Scope::time: return i / sites != j / sites;
    case Scope::known_bit: return i % sites == j % sites;
    case Scope::known_time: return i / sites == j / sites;
    }
    throw std::logic_error("unknown diagnosis scope");
}

Separation::Separation(Budget& work, std::span<const Id> selected, std::span<const Id> index,
                       std::span<const Bit> start, Time count, Time remaining,
                       Id positions, Scope policy)
    : budget(work), bits(selected), lane(index), initial(start), trials(count), limit(remaining),
      sites(positions), scope(policy), possible(count * (count + 1) / 2) {
    // Reserve one work unit per merge. Per-lane generations below
    // let a new pair avoid clearing a potentially very wide probe set.
    budget.charge(possible - trials);
    budget.charge(bits.size());
    a.resize(bits.size());
    b.resize(bits.size());
    seen.assign(bits.size(), no_id);
    runs.reserve(trials);
}

void Separation::begin() {
    runs.emplace_back();
    previous.assign(initial.begin(), initial.end());
}

void Separation::record(Time now, Id i, Bit value) {
    if (previous[i] == value) return;
    if (changes == limit) throw std::runtime_error("pairwise traces exceed --max-changes");
    // Store once, then visit in each of the other trials' pair merges.
    budget.charge(trials);
    ++changes;
    runs.back().push_back({now, i, value});
    previous[i] = value;
}

void Separation::frame(Time t, std::span<const Bit> values, std::span<const Id> touched) {
    if (!t) {
        for (Id i = 0; i < bits.size(); ++i) record(t, i, values[bits[i]]);
    } else {
        for (Id id : touched) {
            if (id < lane.size() && lane[id] != no_id) record(t, lane[id], values[id]);
        }
    }
}

void Separation::compare(std::span<const Change> left, std::span<const Change> right,
                         Time end, WindowLog& log) {
    auto prepare = [&](Id i) {
        if (seen[i] == log.trial) return;
        seen[i] = log.trial;
        a[i] = b[i] = initial[i];
    };
    Differences diff;
    Id i = 0, j = 0;
    while (i < left.size() || j < right.size()) {
        // Avoid reserving a sentinel timestamp. A real change can occur
        // exactly at the final representable nanosecond.
        const bool from_left = j == right.size() || (i < left.size() && left[i].time < right[j].time);
        const Time t = from_left ? left[i].time : right[j].time;
        while (i < left.size() && left[i].time == t) {
            const auto& e = left[i++];
            prepare(e.lane);
            diff.replace(a[e.lane], b[e.lane], e.value);
        }
        while (j < right.size() && right[j].time == t) {
            const auto& e = right[j++];
            prepare(e.lane);
            diff.replace(b[e.lane], a[e.lane], e.value);
        }
        // Both histories are now settled through the same timestamp.
        log.inspect(t, diff.opposites != 0);
    }
    log.close(end);
}

void Separation::separate(Time end, WindowLog& log) {
    // Targets [0, trials) were collected while running the individual
    // trials against the clean reference. Append trial/trial constraints.
    log.deadline = end;
    Id next = runs.size();
    for (Id i = 0; i < runs.size(); ++i) {
        for (Id j = i + 1; j < runs.size(); ++j) {
            if (!selected(i, j)) continue;
            const auto before = log.windows.size();
            log.trial = next++;
            compare(runs[i], runs[j], end, log);
            if (!first_unresolved && before == log.windows.size()) first_unresolved = {i + 1, j + 1};
        }
    }
    pairs = next;
    if (pairs > possible || (scope == Scope::all && pairs != possible)) {
        throw std::logic_error("pair count mismatch");
    }
}
} // namespace ew::campaign_detail
