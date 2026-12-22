#pragma once

#include "sample_plan.hpp"
#include <algorithm>
#include <stdexcept>

namespace ew::campaign_detail {
struct Budget {
    const Time max_slots, max_work;
    Time slots = 0, work = 0;

    void charge(Time amount) {
        if (amount > max_work - work) throw std::runtime_error("campaign exceeded --max-work");
        work += amount;
    }

    Stats run(const Circuit& c, Time end, Observer& recorder) {
        if (slots == max_slots) throw std::runtime_error("campaign exhausted --max-slots");
        const auto s = simulate(c, c.base, end, recorder, max_slots-slots, max_work-work);
        slots += s.slots;
        charge(s.gate_evals);
        charge(s.captures);
        return s;
    }
};

struct Change {
    Time time;
    Id lane;
    Bit value;
};

// A literal mismatch can outlive a known opposite or bridge two
// separate detection opportunities. Track them independently.
struct WindowLog {
    Budget& budget;
    Time limit;
    std::vector<DetectionWindow> windows;
    Id trial = 0;
    Time deadline = 0;
    std::optional<Time> start;

    WindowLog(Budget& b, Time cap) : budget(b), limit(cap) {}

    void close(Time last) {
        if (!start) return;
        if (windows.size() == limit) throw std::runtime_error("campaign exceeds --max-intervals");
        budget.charge(1);
        windows.push_back({trial, *start, std::min(last, deadline)});
        start.reset();
    }

    void inspect(Time now, bool known) {
        if (now > deadline) close(deadline);
        else if (known) {
            if (!start) start = now;
        } else if (start) close(now-1);
    }
};

struct Differences {
    Id differences = 0, opposites = 0;

    void replace(Bit& current, Bit peer, Bit value) {
        if (current == value) return;
        if (current != peer) --differences;
        if (peer != Bit::x && current == invert(peer)) --opposites;
        current = value;
        if (current != peer) ++differences;
        if (peer != Bit::x && current == invert(peer)) ++opposites;
    }
};

enum class Scope { all, bit, time, known_bit, known_time };
Scope scope_from(std::string_view name);

// All runs start from the same nominal probe levels. The log records
// deviations at t=0 and then changes from each run's own previous frame.
// Recording the complete prefix also handles an earlier injection that
// has already stopped being visible by the time of the second.
class Separation {
    Budget& budget;
    const std::span<const Id> bits, lane;
    const std::span<const Bit> initial;
    const Time trials, limit;
    const Id sites;
    const Scope scope;
    bool selected(Id i, Id j) const;
    std::vector<std::vector<Change>> runs;
    std::vector<Bit> previous, a, b;
    std::vector<Id> seen;

    void record(Time now, Id i, Bit value);
    void compare(std::span<const Change> left, std::span<const Change> right,
                 Time end, WindowLog& log);

public:
    Time changes = 0;
    const Time possible;
    Time pairs = 0;
    // Case zero is the clean run, the others follow campaign CSV order.
    std::optional<std::pair<Id, Id>> first_unresolved;

    Separation(Budget& work, std::span<const Id> selected, std::span<const Id> index,
               std::span<const Bit> start, Time count, Time remaining, Id positions, Scope policy);
    void begin();
    void frame(Time t, std::span<const Bit> values, std::span<const Id> touched);
    void separate(Time end, WindowLog& log);
};
} // namespace ew::campaign_detail
