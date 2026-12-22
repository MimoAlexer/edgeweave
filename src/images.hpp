#pragma once
#include "model.hpp"

namespace ew {
// Overlay a fixed-size table. Unwritten cells retain their previous bytes.
void read_image_words(std::istream& in, std::vector<std::string>& words,
                      const std::string& path, const std::string& target);
} // namespace ew
