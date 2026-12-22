#pragma once

#include "model.hpp"

#include <iostream>

namespace ew {
inline constexpr auto activity_columns = "signal,first,last,changes,rises,falls,unknown_changes,low_samples,"
                                         "high_samples,x_samples,shortest_low_ns,shortest_high_ns,short_pulses";
// An inclusive uint64 time domain has one more sample than its largest
// representable timestamp. Store the sole extra value with a flag.
struct SampleCount {
    Time value = 0;
    bool full = false;

    void add(Time first, Time last) {
        const auto span = last - first;
        if (span == std::numeric_limits<Time>::max() - value) full = true;
        else value += span + 1;
    }
    bool empty() const { return !full && !value; }
    std::string text() const { return full ? "18446744073709551616" : std::to_string(value); }
};

struct Levels {
    bool started = false;
    Bit first = Bit::x, last = Bit::x, predecessor = Bit::x;
    Time run_start = 0;
    Time rises = 0, falls = 0, unknown = 0, short_pulses = 0;
    SampleCount low, high, x;
    std::optional<Time> min_low, min_high;

    // Return the width of a newly completed, too-short pulse, or zero.
    Time update(Time start, Time end, Bit value, Time threshold) {
        auto& samples = value == Bit::low ? low : (value == Bit::high ? high : x);
        samples.add(start, end);
        if (!started) {
            started = true;
            first = last = value;
            run_start = start;
            return 0;
        }
        if (value == last) return 0;

        Time violation = 0;
        // Both edges must be inside the window and join known opposite
        // levels. A run at a boundary or next to x has no proven width.
        if (last != Bit::x && predecessor == invert(last) && value == predecessor) {
            const auto width = start - run_start;
            auto& shortest = last == Bit::low ? min_low : min_high;
            if (!shortest || width < *shortest) shortest = width;
            if (width < threshold) {
                ++short_pulses;
                violation = width;
            }
        }
        if (last == Bit::x || value == Bit::x) ++unknown;
        else if (value == Bit::high) ++rises;
        else ++falls;
        predecessor = last;
        last = value;
        run_start = start;
        return violation;
    }

    void report(const std::string& name) const {
        std::cout << name << ',' << digit(first) << ',' << digit(last) << ','
                  << rises + falls + unknown << ',' << rises << ',' << falls << ',' << unknown
                  << ',' << low.text() << ',' << high.text() << ',' << x.text() << ',';
        if (min_low) std::cout << *min_low;
        std::cout << ',';
        if (min_high) std::cout << *min_high;
        std::cout << ',' << short_pulses << '\n';
    }
};
} // namespace ew
