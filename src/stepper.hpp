#pragma once
#include "table.hpp"

namespace ew {
// A single-clock, zero-delay circuit evaluated on up to 64 independent
// assignments. The ordinary event engine is used to replay witnesses.
class Stepper {
    const Circuit& c;
    std::vector<Plane> values, captures;
    std::vector<Id> gates, registers, variables;
    Id clock = no_id;
    bool rising = false, falling = false;
    void settle();

public:
    Stepper(const Circuit& circuit, std::span<const View> inputs, bool verify_samples = false);
    void initial(const Stepper* source = nullptr);
    void synchronize(Stepper& other);
    void restore(std::string_view state);
    // Seed independent binary register states across the active lanes.
    void seed(std::span<const Id> order, std::span<const Plane> bits);
    unsigned edges_per_period() const { return rising && falling ? 2 : 1; }
    // Inspect the state between prepare and commit to check sampled rules.
    bool prepare(std::span<const Plane> inputs, Time depth);
    void commit(bool high);
    std::string key(unsigned lane) const;
    Time last_depth(Time end) const;
    Time timestamp(Time depth) const;
    Plane level(Id bit) const { return values[bit]; }
    Id register_bits() const { return registers.size(); }
    Id key_size() const { return registers.size() + (rising && falling ? 1 : 0); }
};
} // namespace ew
