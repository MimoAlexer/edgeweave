#pragma once
#include "model.hpp"

namespace ew {
struct SuiteOptions {
    std::vector<std::string> paths;
    std::optional<Time> until, max_slots;
    Id jobs = 1;
    bool quiet = false, stats = false;
};

SuiteOptions suite_options(std::string_view design, int count, char** args);
int sweep(Circuit circuit, const std::string& source, int count, char** args);
int suite(const Circuit& circuit, const std::string& source, const SuiteOptions& options);
} // namespace ew
