#pragma once

#include "minimum.hpp"

namespace ew {
// Closed intervals of definite visibility, grouped by trial and then time.
struct DetectionWindow {
    Id trial;
    Time first, last;
};

struct SamplePlan {
    std::vector<Time> times;
    Id targets = 0, candidates = 0;
    bool single = true;
    MinimumStats search;
};

SamplePlan minimum_samples(std::vector<DetectionWindow>& windows, CoverBudget& work);
} // namespace ew
