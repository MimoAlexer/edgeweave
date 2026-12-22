#include "histories.hpp"
#include "plane_ops.hpp"
#include "verification.hpp"

#include <algorithm>
#include <bit>
#include <iostream>
#include <stdexcept>
#include <unordered_map>

namespace ew {
namespace {
constexpr Id memory_limit = 64 * 1024 * 1024;
constexpr Time depth_limit = 65536;

// A history count is nonnegative. Updates need only addition and
// multiplication by the number of input choices in one step.
// Nine decimal digits per limb keep each multiply-add within uint64_t.
class Count {
    static constexpr std::uint32_t base = 1'000'000'000;
    std::vector<std::uint32_t> digits;

    void accumulate(const Count& input, std::uint32_t multiplier, Id offset) {
        if (!multiplier || input.digits.empty()) return;
        std::uint64_t carry = 0;
        for (Id i = 0; i < input.digits.size() || carry; ++i) {
            const Id pos = offset + i;
            if (digits.size() <= pos) digits.resize(pos + 1);
            std::uint64_t n = digits[pos] + carry;
            if (i < input.digits.size()) n += std::uint64_t{input.digits[i]} * multiplier;
            digits[pos] = static_cast<std::uint32_t>(n % base);
            carry = n / base;
        }
    }

public:
    Count() = default;
    static Count one() {
        Count value;
        value.digits.push_back(1);
        return value;
    }
    bool operator==(const Count&) const = default;
    void add(const Count& value, unsigned scale = 1) { accumulate(value, scale, 0); }
    Count scaled(Time factor) const {
        Count result;
        for (Id i = 0; factor; ++i, factor /= base) {
            result.accumulate(*this, static_cast<std::uint32_t>(factor % base), i);
        }
        return result;
    }
    Id bytes() const { return digits.size() * sizeof(std::uint32_t); }
    std::string str() const {
        if (digits.empty()) return "0";
        auto result = std::to_string(digits.back());
        for (Id i = digits.size()-1; i > 0; --i) {
            auto part = std::to_string(digits[i-1]);
            result.append(9 - part.size(), '0');
            result += part;
        }
        return result;
    }
};

struct Totals {
    Count total, passing, uncovered, failed, fresh;

    void check() const {
        Count sum;
        sum.add(passing);
        sum.add(uncovered);
        sum.add(failed);
        if (sum != total) throw std::logic_error("history totals do not balance");
    }
};

class Report {
    std::string csv;
    const TableOptions& options;

public:
    explicit Report(const TableOptions& opts) : options(opts) {
        if (!options.quiet) csv = "depth,time_ns,total,passing,uncovered,failed,new_failures\n";
    }
    void record(Time depth, Time now, const Totals& row) {
        row.check();
        if (options.quiet) return;
        csv += std::to_string(depth) + ',' + std::to_string(now) + ',' + row.total.str() + ',' +
               row.passing.str() + ',' + row.uncovered.str() + ',' + row.failed.str() + ',' +
               row.fresh.str() + '\n';
        if (csv.size() > memory_limit) throw std::runtime_error("history report exceeds 64 MiB, use --quiet");
    }
    void finish(Time depth, Time now, const Totals& row, Id peak, Time transitions) const {
        if (!options.quiet && !(std::cout << csv).flush()) throw std::runtime_error("could not write histories CSV");
        if (options.stats) {
            std::cerr << "depth=" << depth << " time_ns=" << now << " peak_states=" << peak
                      << " transitions=" << transitions << " total=" << row.total.str()
                      << " passing=" << row.passing.str() << " uncovered=" << row.uncovered.str()
                      << " failed=" << row.failed.str() << " new_failures=" << row.fresh.str() << '\n';
        }
    }
};

using Layer = std::unordered_map<std::string, Count>;

// Layers contain only prefixes that have not yet violated a rule. Future
// inputs cannot undo a violation, so failed prefixes need only one count.
void merge(Layer& layer, std::string key, const Count& amount, Id& bytes, Time state_limit) {
    auto [pos, inserted] = layer.try_emplace(std::move(key));
    if (inserted) {
        if (layer.size() > state_limit) throw std::runtime_error("history count exceeds --max-states");
        bytes += pos->first.size();
    }
    auto& total = pos->second;
    const auto before = total.bytes();
    total.add(amount);
    bytes += total.bytes() - before;
    if (bytes > memory_limit) throw std::runtime_error("history state keys and counts exceed 64 MiB in one layer");
}
} // namespace

int count_histories(const Circuit& c, const Pinout& pins, const TableOptions& opts,
                    Time depth, Time state_limit, Time transition_limit) {
    Stepper machine(c, pins.inputs, true);
    if (depth > depth_limit) throw std::invalid_argument("histories depth exceeds 65536");
    if (depth > machine.last_depth(c.until.value_or(std::numeric_limits<Time>::max()))) {
        throw std::invalid_argument("requested depth exceeds the circuit horizon or time domain");
    }
    Verification checker(c, {}, true);
    Report out(opts);
    Totals totals{Count::one(), {}, Count::one(), {}, {}};
    out.record(0, 0, totals);
    if (!depth) {
        out.finish(0, 0, totals, 1, 0);
        return 0;
    }

    Assignments assignments(pins.input_bits, opts);
    const auto choices = assignments.size();
    // The final count has at most depth * ceil(log2(choices)) + 1 bits.
    if (std::bit_width(choices - 1) * depth > 262144) {
        throw std::invalid_argument("history count exceeds the 262144-bit growth budget");
    }
    auto initial = machine.key(0);
    checker.append_progress(initial, {}, 0);
    Layer current;
    Id peak = 1, bytes = 0;
    merge(current, std::move(initial), Count::one(), bytes, state_limit);
    Time transitions = 0;

    for (Time step = 1; step <= depth; ++step) {
        if (current.size() > (transition_limit - transitions) / choices) {
            throw std::runtime_error("history count exceeds --max-transitions");
        }
        transitions += current.size() * choices;
        Totals row;
        row.total = totals.total.scaled(choices);
        row.failed = totals.failed.scaled(choices);
        Layer next;
        bytes = 0;
        for (const auto& [key, multiplicity] : current) {
            const auto history = std::string_view(key).substr(machine.key_size());
            for (Time first = 0; first < choices;) {
                const auto count = static_cast<unsigned>(std::min<Time>(64, choices-first));
                machine.restore(key);
                const bool high = machine.prepare(assignments.batch(first, count), step);
                const auto bad = checker.inspect(machine, high, count);
                const auto good = low_bits(count) & ~bad;
                const auto complete = checker.complete(history, good);
                machine.commit(high);
                row.fresh.add(multiplicity, static_cast<unsigned>(std::popcount(bad)));
                row.passing.add(multiplicity, static_cast<unsigned>(std::popcount(complete)));
                row.uncovered.add(multiplicity, static_cast<unsigned>(std::popcount(good & ~complete)));
                for (Mask lanes = good; lanes; lanes &= lanes - 1) {
                    const auto lane = static_cast<unsigned>(std::countr_zero(lanes));
                    auto destination = machine.key(lane);
                    checker.append_progress(destination, history, lane);
                    merge(next, std::move(destination), multiplicity, bytes, state_limit);
                }
                first += count;
            }
        }
        row.failed.add(row.fresh);
        out.record(step, machine.timestamp(step), row);
        peak = std::max(peak, next.size());
        current = std::move(next);
        totals = std::move(row);
    }
    out.finish(depth, machine.timestamp(depth), totals, peak, transitions);
    return 0;
}
} // namespace ew
