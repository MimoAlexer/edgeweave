#include "vcd_reader.hpp"

#include <algorithm>
#include <stdexcept>
#include <utility>

namespace ew {
VcdReader::VcdReader(std::istream& stream, const std::string& path, Id skipped)
    : input(stream), source(path), number(skipped) {
    try {
        definitions();
    } catch (const std::invalid_argument& error) {
        fail(error.what());
    }
}

[[noreturn]] void VcdReader::fail(const std::string& why) const {
    throw std::runtime_error(source + ":line " + std::to_string(number) + ": VCD " + why);
}

bool VcdReader::take(std::string& text) {
    constexpr auto spaces = " \t\r\n\f\v";
    for (;;) {
        const auto first = raw.find_first_not_of(spaces, cursor);
        if (first != raw.npos) {
            const auto last = raw.find_first_of(spaces, first);
            text.assign(raw, first, last - first);
            cursor = last == raw.npos ? raw.size() : last;
            return true;
        }
        if (!std::getline(input, raw)) {
            if (input.bad() || !input.eof()) fail("could not read input");
            return false;
        }
        ++number;
        cursor = 0;
    }
}

std::string VcdReader::require() {
    std::string next;
    if (!take(next)) fail("unexpected end of file");
    return next;
}

void VcdReader::end() {
    if (require() != "$end") fail("expected $end");
}

void VcdReader::skip() {
    while (require() != "$end") {}
}

void VcdReader::timescale() {
    if (multiplier) fail("duplicate timescale");
    const auto token = require();
    const auto unit_at = token.find_first_not_of("0123456789");
    const auto magnitude = parse_time(std::string_view(token).substr(0, unit_at));
    const auto unit = unit_at == token.npos ? require() : token.substr(unit_at);
    if (magnitude != 1 && magnitude != 10 && magnitude != 100) {
        fail("timescale magnitude must be 1, 10 or 100");
    }
    multiplier = magnitude;
    if (unit == "s") multiplier *= 1'000'000'000;
    else if (unit == "ms") multiplier *= 1'000'000;
    else if (unit == "us") multiplier *= 1'000;
    else if (unit == "ps" || unit == "fs") {
        divisor = (unit == "ps" ? 1'000 : 1'000'000) / magnitude;
        multiplier = 1;
    } else if (unit != "ns") fail("unsupported timescale unit '" + unit + "'");
    end();
}

Time VcdReader::timestamp(std::string_view text) const {
    const auto ticks = parse_time(text);
    if (ticks % divisor) fail("timestamp is not an integer number of nanoseconds");
    if (ticks / divisor > std::numeric_limits<Time>::max() / multiplier) {
        fail("timestamp overflows nanoseconds");
    }
    return (ticks / divisor) * multiplier;
}

void VcdReader::declare() {
    const auto type = require();
    if (type != "wire" && type != "reg" && type != "logic" && type != "integer" && type != "bit") {
        fail("unsupported variable type '" + type + "'");
    }
    const auto width = parse_time(require());
    if (!width || width > max_word_bits) fail("variable width must be 1 to 65536 bits");
    const auto code = require();
    auto ref = require();
    const auto suffix = require();
    if (suffix != "$end") {
        if (!suffix.starts_with('[')) fail("expected a range or $end");
        ref += suffix;
        end();
    }
    auto name = selector(ref);
    if (name.width && name.width != width) fail("width mismatch for '" + ref + "'");
    if (width > 1 && !name.width) name.width = static_cast<Id>(width);
    // Drop the common root scope. Nested names follow module probe syntax.
    std::string prefix;
    for (Id i = 1; i < scopes.size(); ++i) prefix += scopes[i] + "__";
    name.base = prefix + name.base;
    if (width > 2'000'000 - lanes) fail("more than 2000000 declared lanes");
    auto [it, added] = variables.try_emplace(code, Variable{static_cast<Id>(width), {}});
    if (!added && it->second.width != width) fail("alias width mismatch for '" + code + "'");
    it->second.destinations.push_back(lanes);
    lanes += static_cast<Id>(width);
    names.push_back(std::move(name));
}

void VcdReader::definitions() {
    for (;;) {
        const auto keyword = require();
        if (keyword == "$comment" || keyword == "$date" || keyword == "$version") skip();
        else if (keyword == "$timescale") timescale();
        else if (keyword == "$scope") {
            if (scopes.empty() && root_seen) fail("multiple root scopes");
            root_seen = true;
            const auto type = require(), name = require();
            if (type != "module" && type != "begin" && type != "task" && type != "function") {
                fail("unsupported scope type '" + type + "'");
            }
            if (!valid_name(name)) fail("invalid scope name '" + name + "'");
            if (scopes.size() >= 65) fail("scope nesting exceeds 65 levels");
            scopes.push_back(name);
            end();
        } else if (keyword == "$upscope") {
            if (scopes.empty()) fail("unmatched $upscope");
            scopes.pop_back();
            end();
        } else if (keyword == "$var") declare();
        else if (keyword == "$enddefinitions") {
            end();
            if (!multiplier) fail("missing $timescale");
            if (!scopes.empty()) fail("unclosed scope");
            if (!lanes) fail("no declared variables");
            return;
        } else fail("unsupported declaration '" + keyword + "'");
    }
}

void VcdReader::change(const std::string& token, std::span<Bit> levels) {
    const bool binary = token[0] == 'b' || token[0] == 'B';
    const std::string_view text(token);
    const auto digits = binary ? text.substr(1) : text.substr(0, 1);
    const auto code = binary ? require() : token.substr(1);
    const auto found = variables.find(code);
    if (found == variables.end()) fail("undeclared variable code '" + code + "'");
    const auto& var = found->second;
    if (!binary && var.width != 1) fail("scalar change on a vector");
    if (digits.empty() || digits.size() > var.width) fail("invalid change width for '" + code + "'");
    if (digits.find_first_not_of("01xX") != digits.npos) fail("expected binary digits 0, 1 or x");
    // A shortened binary vector is padded on the left. A leading x
    // extends with unknowns and either known leading digit extends with 0.
    const auto pad = digits.front() == 'x' || digits.front() == 'X' ? Bit::x : Bit::low;
    for (Id first : var.destinations) {
        const auto offset = var.width - digits.size();
        std::fill_n(levels.data() + first, offset, pad);
        for (Id i = 0; i < digits.size(); ++i) {
            levels[first + offset + i] = digits[i] == 'X' ? Bit::x : static_cast<Bit>(digits[i]);
        }
    }
    assigned = true;
}

std::optional<Time> VcdReader::next(std::span<Bit> levels) {
    if (!pending) return {};
    const auto now = *pending;
    bool dumping = false;
    std::string token;
    while (take(token)) {
        if (token[0] == '#') {
            if (dumping) fail("timestamp before $end of dump block");
            Time time;
            try {
                time = timestamp(std::string_view(token).substr(1));
            } catch (const std::invalid_argument& error) {
                fail(error.what());
            }
            if (time < now) fail("timestamps must not decrease");
            if (time == now) continue;
            pending = time;
            return now;
        }
        if (token == "$comment") skip();
        else if (token == "$dumpvars" || token == "$dumpall") {
            if (dumping) fail("nested dump block");
            if (token == "$dumpvars") {
                if (dumped || now) fail("$dumpvars must appear once at initialization");
                dumped = true;
            }
            dumping = true;
        } else if (token == "$end" && dumping) dumping = false;
        else if (token[0] == '$') fail("unsupported change directive '" + token + "'");
        else change(token, levels);
    }
    if (dumping) fail("unclosed dump block");
    if (!assigned) fail("missing value changes");
    pending.reset();
    return now;
}
} // namespace ew
