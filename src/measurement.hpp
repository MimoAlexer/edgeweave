#pragma once
#include "trace.hpp"

#include <iostream>

namespace ew {
// Pin audits and capture snapshots leave the normal per-assertion
// diagnostics intact while supplying their own tabular output.
class Measurement : public Observer {
    Trace diagnostics;

protected:
    const Circuit& c;
    Measurement(const Circuit& circuit, const std::string& source)
        : diagnostics(circuit, circuit.base, source, false, {}, std::cerr), c(circuit) {}

public:
    void mismatch(const Point& p, Bit actual) override { diagnostics.mismatch(p, actual); }
    void failed_window(const Window& w, Time time, std::span<const Bit> values) override {
        diagnostics.failed_window(w, time, values);
    }
    void failed_sample(const SampleRule& rule, Time time, std::span<const Bit> values,
                       SampleFailure reason) override {
        diagnostics.failed_sample(rule, time, values, reason);
    }
    void failed_response(const Response& rule, Time time, std::optional<Time> trigger) override {
        diagnostics.failed_response(rule, time, trigger);
    }
};
} // namespace ew
