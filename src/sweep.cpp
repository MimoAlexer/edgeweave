#include "delays.hpp"
#include "levels.hpp"
#include "suite.hpp"

#include <algorithm>
#include <stdexcept>

namespace ew {
namespace {
struct Options {
    DelayGrid grid;
    std::vector<std::string> signals;
    std::optional<std::string> vectors;
    std::optional<Time> from, until, limit, slots, min_pulse;
    bool quiet = false, stats = false, only_failures = false, reject_x = false;
};

Options parse_flags(const Circuit& c, int count, char** args) {
    Options opts;
    std::vector<std::string> delays;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        auto positive = [&]() {
            const auto n = parse_time(value());
            if (!n) throw std::invalid_argument(arg + " must be positive");
            return n;
        };
        if (arg == "--delay") delays.emplace_back(value());
        else if (arg == "--signals" && opts.signals.empty()) opts.signals = parse_names(value());
        else if (arg == "--vectors" && !opts.vectors) opts.vectors = value();
        else if (arg == "--from" && !opts.from) opts.from = parse_time(value());
        else if (arg == "--until" && !opts.until) opts.until = parse_time(value());
        else if (arg == "--max-cases" && !opts.limit) opts.limit = positive();
        else if (arg == "--max-slots" && !opts.slots) opts.slots = positive();
        else if (arg == "--min-pulse" && !opts.min_pulse) opts.min_pulse = positive();
        else if (arg == "--reject-x" && !opts.reject_x) opts.reject_x = true;
        else if (arg == "--only-failures" && !opts.only_failures) opts.only_failures = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if (delays.empty()) throw std::invalid_argument("sweep needs at least one --delay");
    opts.grid = DelayGrid(c, delays, opts.limit.value_or(65536));
    return opts;
}

std::vector<Id> select_bits(const Circuit& c) {
    std::vector<Id> bits;
    for (const auto& view : c.probes) {
        for (Id i = view.width; i > 0; --i) bits.push_back(view.first + i - 1);
    }
    return bits;
}

// Feed completed constant intervals into the same aggregator as activity.
// Idle nanoseconds are never visited. Only touched bits need inspection.
class Monitor final : public Observer {
    struct Lane {
        Levels levels;
        Time start = 0;
        Bit value = Bit::x;
    };
    const Options& opts;
    const std::vector<Id> bits;
    std::vector<Id> index;
    std::vector<Lane> lanes;
    Time from;

    void close(Lane& lane, Time last) const {
        const auto first = std::max(lane.start, from);
        if (first <= last) lane.levels.update(first, last, lane.value, opts.min_pulse.value_or(0));
    }

public:
    Monitor(const Circuit& c, const Options& options)
        : opts(options), bits(select_bits(c)), index(c.visible_count(), no_id),
          lanes(bits.size()), from(opts.from.value_or(0)) {
        for (Id i = 0; i < bits.size(); ++i) index[bits[i]] = i;
    }

    void frame(Time now, std::span<const Bit> values, std::span<const Id> touched) override {
        if (now == 0) {
            for (Id i = 0; i < bits.size(); ++i) lanes[i] = {{}, 0, values[bits[i]]};
            return;
        }
        for (Id id : touched) {
            if (id >= index.size() || index[id] == no_id) continue;
            auto& lane = lanes[index[id]];
            if (values[id] == lane.value) continue;
            close(lane, now - 1);
            lane.value = values[id];
            lane.start = now;
        }
    }

    // The CSV aggregates checker failures. A single design run can display
    // the individual assertion diagnostics for any failing configuration.
    void mismatch(const Point&, Bit) override {}
    void failed_window(const Window&, Time, std::span<const Bit>) override {}
    void failed_sample(const SampleRule&, Time, std::span<const Bit>, SampleFailure) override {}
    void failed_response(const Response&, Time, std::optional<Time>) override {}

    bool finish(Time end) {
        bool failed = false;
        for (auto& lane : lanes) {
            close(lane, end);
            if (lane.levels.short_pulses || (opts.reject_x && !lane.levels.x.empty())) failed = true;
        }
        return failed;
    }

    Id size() const { return bits.size(); }

    void report(const Circuit& c, Time number, const Stats& stats, bool failed) const {
        for (Id i = 0; i < bits.size(); ++i) {
            std::cout << number;
            for (const auto& dim : opts.grid.axes) std::cout << ',' << dim.value;
            std::cout << (failed ? ",fail," : ",pass,") << stats.checks << ',' << stats.failures << ',';
            lanes[i].levels.report(c.nodes[bits[i]].name);
        }
        if (!std::cout) throw std::runtime_error("cannot write sweep CSV");
    }
};

} // namespace

int sweep(Circuit c, const std::string& source, int count, char** args) {
    auto opts = parse_flags(c, count, args);
    if (opts.vectors == "-" && source == "-") throw std::invalid_argument("netlist and vectors cannot both use stdin");
    if (opts.vectors) load_vectors(c, c.base, *opts.vectors);
    const auto end = c.horizon(c.base, opts.until);
    if (opts.from.value_or(0) > end) throw std::invalid_argument("--from exceeds simulation end");
    select_probes(c, opts.signals);
    Monitor monitor(c, opts);
    Time failures = 0, reported = 0;
    if (!opts.quiet) {
        std::cout << "case";
        for (const auto& dim : opts.grid.axes) std::cout << ",delay." << dim.label();
        std::cout << ",status,checks,failures," << activity_columns << '\n';
    }
    for (Time i = 0; i < opts.grid.cases; ++i) {
        opts.grid.configure(c, i);
        try {
            const auto stats = simulate(c, c.base, end, monitor, opts.slots);
            const bool failed = monitor.finish(end) || stats.failures;
            if (failed) ++failures;
            if (!opts.quiet && (failed || !opts.only_failures)) {
                monitor.report(c, i, stats, failed);
                ++reported;
            }
        } catch (const std::exception& e) {
            throw std::runtime_error("sweep case " + std::to_string(i) + ": " + e.what());
        }
    }
    if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("could not finish sweep CSV");
    if (opts.stats) std::cerr << "cases=" << opts.grid.cases << " failed_cases=" << failures
                             << " reported_cases=" << reported << " signals=" << monitor.size()
                             << " from_ns=" << opts.from.value_or(0) << " until_ns=" << end << '\n';
    if (failures) std::cerr << failures << " of " << opts.grid.cases << " sweep cases failed\n";
    return failures ? 1 : 0;
}
} // namespace ew
