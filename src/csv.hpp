#pragma once

#include <istream>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace ew {
// Netlist vectors and scalar traces share a deliberately small CSV dialect.
// Field views are valid only until the next call to next().
using Row = std::vector<std::string_view>;
class CsvReader {
    std::istream& input;
    std::string source, raw;
    std::size_t number = 0;
    Row row;
public:
    CsvReader(std::istream& in, std::string path, std::size_t skipped = 0)
        : input(in), source(std::move(path)), number(skipped) {}
    bool next();
    const Row& fields() const { return row; }
    std::size_t line() const { return number; }
    [[noreturn]] void fail(const std::string& why) const;
};
} // namespace ew
