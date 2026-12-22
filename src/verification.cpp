#include "verification.hpp"
#include "plane_ops.hpp"
#include "sample_checks.hpp"

#include <bit>
#include <iostream>

namespace ew {
namespace {
bool marked(std::string_view bytes, Id i) {
    return (static_cast<unsigned char>(bytes[i / 8]) & (1U << (i % 8))) != 0;
}

Mask matching(const Stepper& machine, const SampleRule& rule, Mask candidates) {
    for (Id bit = 0; bit < rule.target.width && candidates; ++bit) {
        const auto plane = machine.level(rule.target.first + bit);
        if (rule.pattern.empty()) {
            candidates &= plane.zero | plane.one;
            continue;
        }
        const auto expected = rule.pattern[rule.target.width - bit - 1];
        if (expected == '0') candidates &= plane.zero;
        else if (expected == '1') candidates &= plane.one;
        else if (expected == 'x') candidates &= ~(plane.zero | plane.one);
    }
    return candidates;
}
} // namespace

Verification::Verification(const Circuit& circuit, std::string_view path, bool one_run)
    : c(circuit), source(path), single_run(one_run), enabled(c.samples.size()),
      covered(one_run ? 0 : c.samples.size()) {}

void Verification::append_progress(std::string& key, std::string_view previous, unsigned lane) {
    if (previous.empty()) {
        key.append((enabled.size() + 7) / 8, '\0');
        return;
    }
    const auto offset = key.size();
    key.append(previous);
    Id achieved = 0;
    for (Id i = 0; i < enabled.size(); ++i) {
        if (enabled[i] & (Mask{1} << lane)) {
            auto& byte = key[offset + i / 8];
            byte = static_cast<char>(static_cast<unsigned char>(byte) | (1U << (i % 8)));
            ++achieved;
        } else if (marked(previous, i)) {
            ++achieved;
        }
    }
    if (achieved > coverage) coverage = achieved;
}

Mask Verification::complete(std::string_view previous, Mask eligible) {
    // Every still missing rule must be enabled by this same input lane.
    for (Id i = 0; i < enabled.size() && eligible; ++i) {
        if (!marked(previous, i)) eligible &= enabled[i];
    }
    if (eligible) coverage = enabled.size();
    return eligible;
}

Mask Verification::inspect(const Stepper& machine, bool high, unsigned count) {
    const auto valid = low_bits(count);
    Mask failures = 0;
    unsigned first_lane = count;
    SampleFailure reason = SampleFailure::mismatch;
    for (Id i = 0; i < c.samples.size(); ++i) {
        const auto& rule = c.samples[i];
        enabled[i] = 0;
        if (c.nodes[rule.anchor.first].falling == high) continue;
        const auto guard = rule.guard == no_id ? constant(Bit::high) : machine.level(rule.guard);
        const Mask unknown = valid & ~(guard.zero | guard.one);
        enabled[i] = valid & guard.one;
        const Mask bad = unknown | (enabled[i] & ~matching(machine, rule, enabled[i]));
        if (!bad) continue;
        failures |= bad;
        if (single_run) continue;
        // Input order takes precedence over rule order. Equal lanes keep
        // the earlier source line. Never report a padded lane as a failure.
        const auto lane = static_cast<unsigned>(std::countr_zero(bad));
        if (lane < first_lane) {
            failure = i;
            first_lane = lane;
            reason = (unknown >> lane) & 1 ? SampleFailure::unknown_guard : SampleFailure::mismatch;
        }
    }

    if (single_run) return failures;

    // Only the prefix through the first failing transition was explored.
    const auto visited = failures ? low_bits(first_lane + 1) : valid;
    for (Id i = 0; i < enabled.size(); ++i) {
        if (!covered[i] && (enabled[i] & visited)) {
            covered[i] = true;
            ++coverage;
        }
    }
    if (failures) {
        const auto& r = failed_rule();
        std::string actual;
        if (reason == SampleFailure::mismatch) {
            actual.reserve(r.target.width);
            for (Id i = r.target.width; i > 0; --i) {
                actual.push_back(digit(machine.level(r.target.first + i - 1).bit(first_lane)));
            }
        }
        message = sample_message(c, r, reason, actual);
    }
    return failures;
}

std::string_view Verification::report(bool hit, bool bounded, Time depth, Time time) const {
    if (single_run) {
        if (hit) {
            std::cerr << "shortest passing sequence covers all " << enabled.size()
                      << " rules at depth " << depth << " (" << time << " ns)\n";
            return "covered";
        }
        std::cerr << "no single passing sequence covers all rules through depth " << depth
                  << (bounded ? " (bounded search)\n" : " (state space exhausted)\n");
        return bounded ? "bounded" : "impossible";
    }
    if (hit) {
        std::cerr << source << ":line " << failed_rule().line << ": at " << time << " ns, "
                  << message << " (shortest violation at depth " << depth << ")\n";
        return "violation";
    }
    std::cerr << "no sampled violations through depth " << depth
              << (bounded ? " (bounded search)\n" : " (state space exhausted)\n");
    if (coverage == covered.size()) return bounded ? "bounded" : "verified";
    Id reported = 0;
    for (Id i = 0; i < covered.size() && reported < 20; ++i) {
        if (covered[i]) continue;
        ++reported;
        const auto& rule = c.samples[i];
        std::cerr << source << ":line " << rule.line << ": "
                  << sample_message(c, rule, SampleFailure::no_sample, {}) << '\n';
    }
    std::cerr << covered.size() - coverage << " of " << covered.size() << " rules uncovered\n";
    return "uncovered";
}

void Verification::stats() const {
    std::cerr << " rules=" << enabled.size() << (single_run ? " best_covered=" : " covered=") << coverage;
}
} // namespace ew
