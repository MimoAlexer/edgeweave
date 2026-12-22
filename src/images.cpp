#include "elaborate.hpp"
#include "images.hpp"

#include <charconv>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <unordered_set>

namespace ew {
namespace {
std::string decode(std::string_view word, Id width) {
    if (word.starts_with("b:")) {
        word.remove_prefix(2);
        if (word.size() != width || word.find_first_not_of("01x") != word.npos) {
            throw std::invalid_argument("expected b: followed by " + std::to_string(width) +
                                        " digits from 0, 1, x");
        }
        return std::string(word);
    }
    const auto digits = (width + 3) / 4;
    if (word.size() != digits) {
        throw std::invalid_argument("expected " + std::to_string(digits) +
                                    " hexadecimal digits for a " + std::to_string(width) + "-bit word");
    }
    std::string bits;
    bits.reserve(width);
    for (Id i = 0; i < digits; ++i) {
        const auto nbits = i == 0 ? width - 4 * (digits - 1) : 4;
        if (word[i] == 'x' || word[i] == 'X') {
            bits.append(nbits, 'x');
            continue;
        }
        unsigned value = 0;
        auto start = word.data() + i;
        if (std::from_chars(start, start + 1, value, 16).ec != std::errc{}) {
            throw std::invalid_argument("invalid hexadecimal digit in '" + std::string(word) + "'");
        }
        if (value >= (1u << nbits)) throw std::invalid_argument("word exceeds memory width");
        for (Id j = nbits; j > 0; --j) bits += (value & (1u << (j - 1))) ? '1' : '0';
    }
    return bits;
}

void overlay(Declaration& d, const std::string& path) {
    std::error_code error;
    if (!std::filesystem::is_regular_file(path, error)) {
        throw std::runtime_error("expected a regular memory image file '" + path + "'");
    }
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open memory image '" + path + "'");
    read_image_words(in, d.words, path, d.output.base);
}
} // namespace

void read_image_words(std::istream& in, std::vector<std::string>& words,
                      const std::string& path, const std::string& target) {
    const auto depth = words.size(), width = words.front().size();
    std::vector<Id> written(depth);
    Id cursor = 0, line = 0, seek_line = 0;
    bool any = false;
    auto invalid = [&](Id where, const std::string& reason) {
        const auto prefix = path.empty() ? "line " : path + ":";
        throw std::runtime_error(prefix + std::to_string(where) + " (" + target + "): " + reason);
    };
    for (std::string raw; std::getline(in, raw);) {
        ++line;
        if (const auto comment = raw.find('#'); comment != raw.npos) raw.resize(comment);
        std::istringstream parts(raw);
        for (std::string token; parts >> token;) {
            if (token[0] == '@') {
                if (seek_line) invalid(seek_line, "address is missing its data");
                const auto end = token.data() + token.size();
                const auto [next, ec] = std::from_chars(token.data() + 1, end, cursor, 16);
                if (ec != std::errc{} || next != end || cursor >= depth) {
                    invalid(line, "invalid or out-of-range hexadecimal address '" + token + "'");
                }
                seek_line = line;
                continue;
            }
            if (cursor == depth) invalid(line, "image exceeds memory depth " + std::to_string(depth));
            if (written[cursor]) {
                invalid(line, "duplicate word at address " + std::to_string(cursor) +
                              " (first written on line " + std::to_string(written[cursor]) + ")");
            }
            try {
                words[cursor] = decode(token, width);
            } catch (const std::invalid_argument& e) {
                invalid(line, e.what());
            }
            written[cursor++] = line;
            seek_line = 0;
            any = true;
        }
    }
    if (in.bad() || !in.eof()) throw std::runtime_error("cannot read memory image '" + path + "'");
    if (seek_line) invalid(seek_line, "address is missing its data");
    if (!any) invalid(1, "empty memory image");
}

void apply_images(Circuit& c, std::vector<Declaration>& declarations, std::span<const Image> images) {
    // Plain netlists bypass the module expander. Keep large fills compact
    // until all instances have been resolved and bound their total size.
    Id remaining = 64 * 1024 * 1024;
    for (auto& d : declarations) {
        if (!d.repeats) continue;
        const auto per_word = d.words.front().size() + sizeof(std::string);
        if (d.repeats > remaining / per_word) fail(d.line, "memory fills exceed 64 MiB");
        remaining -= d.repeats * per_word;
        const auto word = d.words.front();
        d.words.resize(d.repeats, word);
        d.repeats = 0;
    }
    std::unordered_set<std::string> used;
    for (const auto& [name, path] : images) {
        if (!used.insert(name).second) throw std::invalid_argument("duplicate image for '" + name + "'");
        auto it = c.names.find(name);
        if (it == c.names.end() || declarations[it->second].words.empty()) {
            throw std::invalid_argument("image target '" + name + "' must be the output of a ROM or RAM");
        }
        overlay(declarations[it->second], path);
        c.image_files.push_back(path);
    }
}
} // namespace ew
