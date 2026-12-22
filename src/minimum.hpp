#pragma once

#include "table.hpp"

#include <stdexcept>

namespace ew {
struct CoverBudget {
    std::uint64_t limit, used = 0;
    std::string_view operation = "fault analysis";
    void spend(std::uint64_t n) {
        if (n > limit - used) throw std::invalid_argument(std::string(operation) + " exceeds --max-work " +
                                                         std::to_string(limit));
        used += n;
    }
};

struct MinimumStats {
    Id constraints = 0, lower_bound = 0;
    std::uint64_t branches = 0;
};

// Each matrix row is one target's bitset of detecting observations. The existing
// score storage is scratch space. The incoming incumbent is a valid cover.
std::vector<Id> minimum_cover(std::span<const Mask> matrix, std::span<std::uint32_t> scores,
                              std::vector<Id> incumbent, CoverBudget& budget, MinimumStats& stats);
} // namespace ew
