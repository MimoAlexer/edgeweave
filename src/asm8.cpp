// A source translator for examples/cpu.ew. All actual execution is done
// by the same gate-level simulator as every other design.
#include "asm8.hpp"
#include "images.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <charconv>
#include <stdexcept>
#include <unordered_map>
#include <utility>

namespace ew {
namespace {
constexpr unsigned halt_code = 0xe0;
constexpr Id depth = 8;
using Tokens = std::vector<std::string>;
using Labels = std::unordered_map<std::string, unsigned>;

[[noreturn]] void error(Id line, const std::string& message) {
    throw std::runtime_error("line " + std::to_string(line) + ": " + message);
}

Tokens tokenize(std::string_view line) {
    Tokens tokens;
    const auto text = line.substr(0, line.find('#'));
    for (Id i = 0; i < text.size();) {
        const auto start = i++;
        if (std::isspace(static_cast<unsigned char>(text[start]))) continue;
        if (text[start] != ':' && text[start] != ',') {
            while (i < text.size() && !std::isspace(static_cast<unsigned char>(text[i])) &&
                   text[i] != ':' && text[i] != ',') ++i;
        }
        tokens.emplace_back(text.substr(start, i - start));
    }
    return tokens;
}

bool identifier(const std::string& token) {
    // The simulator reserves time_ns for CSV headers only.
    return valid_name(token) || token == "time_ns";
}

std::string upper(std::string s) {
    for (char& c : s) if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
    return s;
}

unsigned number(std::string_view token, Id line, unsigned maximum) {
    int base = 10;
    const auto literal = token;
    if (token.starts_with("0x") || token.starts_with("0X")) {
        token.remove_prefix(2);
        base = 16;
    }
    unsigned value = 0;
    const auto end = token.data() + token.size();
    const auto [ptr, ec] = std::from_chars(token.data(), end, value, base);
    if (ec != std::errc{} || ptr != end || value > maximum) {
        error(line, "expected an integer in 0.." + std::to_string(maximum) +
                    ", got '" + std::string(literal) + "'");
    }
    return value;
}

std::string hex(unsigned value) {
    constexpr std::string_view digits = "0123456789ABCDEF";
    return {digits[value >> 4], digits[value & 15]};
}

struct Instruction {
    Id line;
    Tokens tokens;

    unsigned encode(const Labels& labels) const {
        const auto& t = tokens;
        const auto op = upper(t[0]);
        if (op == "HALT") {
            if (t.size() != 1) error(line, "HALT takes no arguments");
            return halt_code;
        }
        if (op == ".BYTE") {
            if (t.size() != 2) error(line, "expected .byte NUMBER");
            return number(t[1], line, 255);
        }
        if (op == "DEC") {
            if (t.size() != 2 || upper(t[1]) != "B") error(line, "expected DEC B");
            return 0x60;
        }
        if (op != "LOAD" && op != "ADD" && op != "XOR" && op != "JNZ") {
            error(line, "unknown instruction '" + t[0] + "'");
        }
        if (t.size() != 4 || t[2] != ",") error(line, "expected " + op + " REGISTER, OPERAND");
        const auto reg = upper(t[1]);
        if (op == "LOAD") {
            if (reg != "A" && reg != "B") error(line, "LOAD destination must be A or B");
            return (reg == "A" ? 0x00u : 0x20u) | number(t[3], line, 31);
        }
        if (op == "JNZ") {
            if (reg != "B") error(line, "JNZ tests register B");
            if (identifier(t[3])) {
                auto it = labels.find(t[3]);
                if (it == labels.end()) error(line, "undefined label '" + t[3] + "'");
                return 0x80u | it->second;
            }
            return 0x80u | number(t[3], line, 7);
        }
        if (reg != "A") error(line, op + " destination must be A");
        if (op == "ADD" && upper(t[3]) == "B") return 0x40;
        return (op == "ADD" ? 0xa0u : 0xc0u) | number(t[3], line, 31);
    }
};

std::string mnemonic(unsigned code) {
    const auto n = code & 31;
    const auto arg = std::to_string(n);
    const auto literal = ".byte 0x" + hex(code) + "  # ";
    switch (code >> 5) {
    case 0: return "LOAD A, " + arg;
    case 1: return "LOAD B, " + arg;
    case 2: return n ? literal + "ADD A, B" : "ADD A, B";
    case 3: return n ? literal + "DEC B" : "DEC B";
    case 4: return n > 7 ? literal + "JNZ B, " + std::to_string(n & 7) : "JNZ B, L" + arg;
    case 5: return "ADD A, " + arg;
    case 6: return "XOR A, " + arg;
    default: return n ? literal + "HALT" : "HALT";
    }
}
} // namespace

std::string assemble8(std::istream& in) {
    Labels labels;
    std::vector<Instruction> program;
    Id line = 0, pending = 0;
    for (std::string raw; std::getline(in, raw);) {
        ++line;
        auto tokens = tokenize(raw);
        if (tokens.empty()) continue;
        if (program.size() == depth) error(line, "program exceeds eight instruction addresses");
        if (tokens.size() >= 2 && tokens[1] == ":") {
            const auto& label = tokens[0];
            if (!identifier(label)) error(line, "invalid label '" + label + "'");
            if (!labels.emplace(label, static_cast<unsigned>(program.size())).second) {
                error(line, "duplicate label '" + label + "'");
            }
            pending = line;
            tokens.erase(tokens.begin(), tokens.begin() + 2);
            if (tokens.empty()) continue;
        }
        pending = 0;
        program.push_back({line, std::move(tokens)});
    }
    if (in.bad() || !in.eof()) throw std::runtime_error("cannot read assembly");
    if (pending) error(pending, "label requires a following instruction");
    if (program.empty()) throw std::runtime_error("empty program");
    std::string output;
    for (Id i = 0; i < depth; ++i) {
        output += hex(i < program.size() ? program[i].encode(labels) : halt_code) + '\n';
    }
    return output;
}

std::string disassemble8(std::istream& in) {
    // '?' distinguishes a hole from an explicitly unknown byte.
    std::vector<std::string> words(depth, std::string(8, '?'));
    read_image_words(in, words, "", "program");
    std::array<unsigned, depth> code{};
    std::array<bool, depth> target{};
    for (Id i = 0; i < depth; ++i) {
        const auto& word = words[i];
        if (word.find('?') != word.npos) throw std::runtime_error("missing byte at " + std::to_string(i));
        if (word.find('x') != word.npos) throw std::runtime_error("unknown bit at " + std::to_string(i));
        for (char bit : word) code[i] = 2 * code[i] + (bit == '1' ? 1u : 0u);
        if (code[i] >= 0x80 && code[i] <= 0x87) target[code[i] & 7] = true;
    }
    std::string output;
    for (Id i = 0; i < depth; ++i) {
        output += target[i] ? "L" + std::to_string(i) + ": " : "    ";
        output += mnemonic(code[i]) + '\n';
    }
    return output;
}
} // namespace ew
