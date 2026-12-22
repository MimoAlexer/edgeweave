#pragma once

#include "model.hpp"

namespace ew {
int cone(const Circuit& circuit, int count, char** options);
int crossings(const Circuit& circuit, int count, char** options);
int timing(const Circuit& circuit, int count, char** options);
int switching(Circuit circuit, const std::string& path, int count, char** options);
int capture(Circuit circuit, const std::string& path, int count, char** options);
int margins(Circuit circuit, const std::string& path, int count, char** options);
} // namespace ew
