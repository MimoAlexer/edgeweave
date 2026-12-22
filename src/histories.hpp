#pragma once
#include "table.hpp"

namespace ew {
int histories(const Circuit& circuit, int count, char** args);
int count_histories(const Circuit& circuit, const Pinout& pins, const TableOptions& options,
                    Time depth, Time state_limit, Time transition_limit);
} // namespace ew
