#include "csv.hpp"

#include <stdexcept>

namespace ew {
namespace {
std::string_view trim(std::string_view s) {
    constexpr auto whitespace = " \t\r";
    auto start = s.find_first_not_of(whitespace);
    if (start == s.npos) return {};
    return s.substr(start, s.find_last_not_of(whitespace) - start + 1);
}
} // namespace

[[noreturn]] void CsvReader::fail(const std::string& why) const {
    throw std::runtime_error(source + ":line " + std::to_string(number) + ": " + why);
}

bool CsvReader::next() {
    row.clear();
    while (std::getline(input, raw)) {
        ++number;
        std::string_view text(raw);
        if (number == 1 && text.starts_with("\xef\xbb\xbf")) text.remove_prefix(3);
        text = trim(text);
        if (text.empty() || text.starts_with("#")) continue;
        // No legal field contains a literal comma, quote or newline.
        // A pair of quotes surrounding the entire field is permitted.
        while (true) {
            auto comma = text.find(',');
            auto field = trim(text.substr(0, comma));
            if (field.size() >= 2 && field.front() == '"' && field.back() == '"') {
                field = trim(field.substr(1, field.size() - 2));
            }
            if (field.find('"') != field.npos) {
                fail("invalid quotes in column " + std::to_string(row.size() + 1));
            }
            row.push_back(field);
            if (comma == text.npos) break;
            text.remove_prefix(comma + 1);
        }
        return true;
    }
    if (input.bad() || !input.eof()) throw std::runtime_error(source + ": could not read CSV");
    return false;
}
} // namespace ew
