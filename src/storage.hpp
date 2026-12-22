#pragma once
#include "model.hpp"

namespace ew {
// Use one physical layout for graph searches and event replay.
std::vector<Id> storage_order(const Circuit& c);
void set_inputs(Circuit& c, std::span<const std::string> specs);
void set_state(Circuit& c, std::span<const Id> layout, std::string_view bits);
void schedule_flips(Circuit& c, std::span<const std::string> specs);
} // namespace ew
