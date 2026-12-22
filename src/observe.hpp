#pragma once
#include "model.hpp"

namespace ew {
// A passive, dense series of expected values. It adds no stimulus and
// cannot change the event queue, even at a previously quiet timestamp.
inline constexpr Id max_observation_bits = 16 * 1024 * 1024;

struct ObservationSeries {
    struct Sample { Time time; Id line; };
    std::string path;
    std::vector<View> probes;
    std::vector<Id> bits;   // CSV order, most significant bit first
    std::vector<Sample> samples;
    std::vector<Bit> expected;
};

struct ObservationStats {
    Time checks = 0, failures = 0, opposites = 0;
    std::optional<Time> first_opposite;
};

ObservationSeries read_observations(const Circuit& c, const std::string& path, Time end);
Stats simulate_observed(const Circuit& c, const Stimulus& events, Time end, Observer& trace,
                        std::optional<Time> max_slots, const ObservationSeries& series,
                        ObservationStats& totals);
} // namespace ew
