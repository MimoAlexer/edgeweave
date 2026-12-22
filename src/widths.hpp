#pragma once
#include "elaborate.hpp"

namespace ew {
// The returned vector is in source declaration order.
std::vector<std::size_t> infer_widths(const Circuit& c, const std::vector<Declaration>& defs);
} // namespace ew
