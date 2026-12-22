#pragma once

#include "model.hpp"

namespace ew {
struct DelayAxis {
    View view;
    Time start = 0, end = 0, step = 1;
    Time count = 0, value = 0;
    static constexpr unsigned rise = 1, fall = 2, both = 3;
    static constexpr unsigned low = 4, high = 8, first = 16;
    unsigned mask = both;
    std::string label() const {
        if (mask == rise) return view.name + ".rise";
        if (mask == fall) return view.name + ".fall";
        if (mask == low) return view.name + ".low";
        if (mask == high) return view.name + ".high";
        if (mask == first) return view.name + ".first";
        return view.name;
    }
};

struct DelayGrid {
    std::vector<DelayAxis> axes;
    Time cases = 1;
    DelayGrid() = default;
    DelayGrid(const Circuit& c, const std::vector<std::string>& specs, std::optional<Time> bound = {});
    void configure(Circuit& c, Time index);
};

// Replay one mixed-radix index without simulating earlier cases.
struct Replay {
    std::vector<std::string> specs;
    std::optional<Time> index;
    void apply(Circuit& c, bool stats = false) const;
};

void select_probes(Circuit& c, const std::vector<std::string>& names);
} // namespace ew
