#pragma once

#include "model.hpp"

#include <memory>
#include <stdexcept>

namespace ew {
// Keep the numeric location through validation and expansion. The
// parser can then report a library's local line without parsing text.
struct SourceError final : public std::runtime_error {
    const Id line;
    const std::string reason;
    SourceError(Id at, const std::string& why)
        : std::runtime_error("line " + std::to_string(at) + ": " + why), line(at), reason(why) {}
};

[[noreturn]] inline void fail(std::size_t line, const std::string& why) {
    throw SourceError(line, why);
}

// Composite operations expand to scalar primitives before scheduling.
enum class Composite { none, add, sub, mul, mulh, smulh, umul, smul, cat, eq, lt, le, slt, sle, shl, shr, asr, rom, ram };

struct WritePort {
    Selector enable, clock;
};

struct Declaration {
    Selector output;
    std::size_t line{};
    Kind kind{};
    Composite op{};
    std::array<Selector, 3> inputs;
    unsigned arity = 0;
    std::string initial, reset_value;
    std::vector<std::string> words;
    Id repeats = 0; // compact fill, materialized after the module expansion budget check
    std::shared_ptr<const WritePort> write;
    std::optional<Selector> enable, reset;
    bool falling = false, internal = false, transport = false;
    Time delay = 0, fall_delay = 0, shift = 0, first_rise = 0;
};

void apply_images(Circuit& c, std::vector<Declaration>& declarations, std::span<const Image> images);
void elaborate(Circuit& c, const std::vector<Declaration>& declarations);
} // namespace ew
