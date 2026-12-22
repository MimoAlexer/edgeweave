#include "table.hpp"

#include <algorithm>
#include <bit>
#include <iostream>
#include <stdexcept>
#include <unordered_map>

namespace ew {
namespace {
using Count = std::uint64_t;

// A canonical view name includes any bus range. Align by identity even
// when the two netlists use different declaration or probe orders.
void align(const std::vector<View>& left, std::vector<View>& right, const std::string& kind) {
    if (left.size() != right.size()) {
        throw std::invalid_argument("different " + kind + " column counts (" +
                                    std::to_string(left.size()) + " and " +
                                    std::to_string(right.size()) + ")");
    }
    std::unordered_map<std::string, View> index;
    for (const auto& view : right) index.emplace(view.name, view);
    for (Id i = 0; i < left.size(); ++i) {
        const auto found = index.find(left[i].name);
        if (found == index.end() || found->second.width != left[i].width) {
            throw std::invalid_argument("right design has no matching " + kind +
                                        " column '" + left[i].name + "'");
        }
        right[i] = found->second;
    }
}

void header(const Pinout& pins, bool replay) {
    std::cout << (replay ? "time_ns" : "case");
    for (const auto& input : pins.inputs) std::cout << ",drive." << input.name;
    for (const auto& output : pins.outputs) {
        if (replay) std::cout << ",expect." << output.name;
        else std::cout << ",left." << output.name << ",right." << output.name;
    }
    std::cout << '\n';
}
} // namespace

void Pinout::align_to(const Pinout& reference) {
    align(reference.inputs, inputs, "input");
    align(reference.outputs, outputs, "output");
}

int equiv(const Circuit& left, const Circuit& right, const TableOptions& opts) {
    Pinout a(left, opts), b(right, opts);
    b.align_to(a);
    Table reference(left, a), candidate(right, b);
    Assignments assignments(a.input_bits, opts);
    if (!opts.quiet) header(a, opts.replay);
    Count differing = 0, reported = 0;
    for (Count first = 0; first < assignments.size();) {
        const unsigned count = static_cast<unsigned>(std::min<Count>(64, assignments.size() - first));
        const auto input = assignments.batch(first, count);
        reference.evaluate(input);
        candidate.evaluate(input);
        Mask changed = 0;
        for (Id i = 0; i < a.outputs.size(); ++i) {
            changed |= reference.differences(candidate, a.outputs[i], b.outputs[i]);
        }
        // Incomplete batches have spare lanes, including when there are
        // no variables. Suppress differences arising on those lanes.
        if (count < 64) changed &= (Mask{1} << count) - 1;
        differing += static_cast<Count>(std::popcount(changed));
        while (!opts.quiet && changed && reported < opts.report_limit) {
            const auto lane = static_cast<unsigned>(std::countr_zero(changed));
            std::cout << first + lane;
            for (const auto& v : a.inputs) reference.print(v, lane);
            for (Id i = 0; i < a.outputs.size(); ++i) {
                reference.print(a.outputs[i], lane);
                if (!opts.replay) candidate.print(b.outputs[i], lane);
            }
            std::cout << '\n';
            if (!std::cout) throw std::runtime_error("cannot write equivalence report");
            ++reported;
            changed &= changed - 1;
        }
        first += count;
    }
    if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("cannot finish equivalence report");
    if (opts.stats) {
        std::cerr << "input_bits=" << a.input_bits << " output_bits=" << a.output_bits
                  << " cases=" << assignments.size() << " differing_cases=" << differing
                  << " reported=" << reported << '\n';
    }
    if (differing) {
        std::cerr << differing << " of " << assignments.size() << " assignments differ\n";
        return 1;
    }
    return 0;
}
} // namespace ew
