#pragma once
#include "model.hpp"

namespace ew {
// Streaming binary VCD reader. One unit of observation is the final value
// at an integer nanosecond, including timestamps with no value changes.
class VcdReader {
    struct Variable {
        Id width;
        std::vector<Id> destinations;
    };
    std::istream& input;
    std::string source, raw;
    Id number, cursor = 0, lanes = 0;
    std::vector<std::string> scopes;
    std::vector<Selector> names;
    std::unordered_map<std::string, Variable> variables;
    Time multiplier = 0, divisor = 1;
    std::optional<Time> pending{0};
    bool assigned = false, dumped = false, root_seen = false;

    bool take(std::string& text);
    std::string require();
    void end();
    void skip();
    void timescale();
    Time timestamp(std::string_view text) const;
    void declare();
    void definitions();
    void change(const std::string& token, std::span<Bit> levels);

public:
    VcdReader(std::istream& stream, const std::string& path, Id skipped);
    [[noreturn]] void fail(const std::string& why) const;
    const std::vector<Selector>& columns() const { return names; }
    std::optional<Time> next(std::span<Bit> levels);
};
} // namespace ew
