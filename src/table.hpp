#pragma once

#include "model.hpp"

namespace ew {
struct TableOptions {
    std::vector<std::string> inputs, outputs;
    std::uint64_t max_cases = 65536, report_limit = 10;
    bool replay = false;
    bool ternary = false, quiet = false, stats = false;
};

TableOptions table_options(int count, char** args, bool comparing = false);
int equiv(const Circuit& left, const Circuit& right, const TableOptions& options);
int truth(const Circuit& circuit, const TableOptions& options);
int faults(const Circuit& circuit, std::string_view source, int count, char** args);
int xprop(const Circuit& circuit, int count, char** args);
int reach(const Circuit& circuit, int count, char** args);
int verify(const Circuit& circuit, std::string_view source, int count, char** args);
int clocked_equiv(const Circuit& left, const Circuit& right, int count, char** args);

// Each bit position describes a separate assignment. An x is represented
// by absence from both masks. Definite zero and one never overlap.
using Mask = std::uint64_t;
struct Plane {
    Mask zero = 0, one = 0;
    Bit bit(unsigned lane) const {
        const Mask mask = Mask{1} << lane;
        return zero & mask ? Bit::low : one & mask ? Bit::high : Bit::x;
    }
};

struct Pinout {
    std::vector<View> inputs, outputs;
    Id input_bits = 0, output_bits = 0;
    Pinout(const Circuit& c, const TableOptions& opts);
    void align_to(const Pinout& reference);
};

class Assignments {
    unsigned radix;
    std::uint64_t total = 1;
    std::vector<Plane> patterns;
public:
    Assignments(Id bits, const TableOptions& opts);
    std::uint64_t size() const { return total; }
    std::span<const Plane> batch(std::uint64_t first, unsigned count);
};

class Table {
    const Circuit& c;
    std::vector<Plane> values;
    std::vector<Id> variables, program;
public:
    Table(const Circuit& circuit, const Pinout& pins);
    void evaluate(std::span<const Plane> input);
    Plane level(Id id) const { return values[id]; }
    void print(const View& view, unsigned lane) const;
    Mask differences(const Table& other, const View& a, const View& b) const;
    Id gate_count() const { return program.size(); }
    std::span<const Id> gates() const { return program; }
};
} // namespace ew
