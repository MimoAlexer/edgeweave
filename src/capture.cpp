#include "timing.hpp"
#include "delays.hpp"
#include "measurement.hpp"

#include <algorithm>
#include <stdexcept>

namespace ew {
namespace {
struct Options {
    std::vector<std::string> signals;
    std::optional<std::string> vectors, reg, phase;
    std::optional<Time> from, until, max_slots;
    bool only_hidden = false, fail_hidden = false, quiet = false, stats = false;
};

Options parse_flags(int count, char** args) {
    Options opts;
    for (int i = 0; i < count; ++i) {
        const std::string arg = args[i];
        auto value = [&]() -> std::string_view {
            if (++i == count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        if (arg == "--signals" && opts.signals.empty()) opts.signals = parse_names(value());
        else if (arg == "--register" && !opts.reg) opts.reg = value();
        else if (arg == "--vectors" && !opts.vectors) opts.vectors = value();
        else if (arg == "--from" && !opts.from) opts.from = parse_time(value());
        else if (arg == "--until" && !opts.until) opts.until = parse_time(value());
        else if (arg == "--phase" && !opts.phase) {
            opts.phase = value();
            if (opts.phase != "all" && opts.phase != "prior" && opts.phase != "sample" && opts.phase != "settled") {
                throw std::invalid_argument("--phase needs all, prior, sample or settled");
            }
        } else if (arg == "--max-slots" && !opts.max_slots) {
            opts.max_slots = parse_time(value());
            if (!*opts.max_slots) throw std::invalid_argument("--max-slots must be positive");
        } else if (arg == "--only-hidden" && !opts.only_hidden) opts.only_hidden = true;
        else if (arg == "--fail-on-hidden" && !opts.fail_hidden) opts.fail_hidden = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if (!opts.reg) throw std::invalid_argument("capture requires --register Q");
    return opts;
}

class Snapshots final : public Measurement {
    const Options& opts;
    const View reg;
    const bool all;
    bool pending = false;
    std::vector<Bit> prior, sample;
    Time edges = 0, hidden_edges = 0, hidden_bits = 0, rows = 0;

    void emit(Time now, std::string_view phase, std::span<const Bit> values) {
        if (!all && phase != *opts.phase) return;
        std::cout << now;
        if (all) std::cout << ',' << phase;
        for (const auto& probe : c.probes) {
            std::cout << ',';
            for (Id i = probe.width; i > 0; --i) std::cout << digit(values[probe.first + i - 1]);
        }
        std::cout << '\n';
        if (!std::cout) throw std::runtime_error("could not write capture CSV");
        ++rows;
    }

public:
    Snapshots(const Circuit& circuit, const std::string& source, const Options& options)
        : Measurement(circuit, source), opts(options), reg(c.resolve(selector(*opts.reg))),
          all(!opts.phase || opts.phase == "all"), prior(c.visible_count()), sample(c.visible_count()) {
        if (c.nodes[reg.first].kind != Kind::dff) throw std::invalid_argument("--register must select a DFF");
        if (!opts.quiet) {
            std::cout << "time_ns";
            // @ is outside the signal identifier grammar.
            if (all) std::cout << ",@phase";
            for (const auto& probe : c.probes) std::cout << ',' << probe.name;
            std::cout << '\n';
        }
    }

    void before_capture(Time now, std::span<const Bit> values, std::span<const Id>,
                        std::span<const Id> triggered) override {
        if (now < opts.from.value_or(0)) return;
        // Every lane in a DFF word shares a clock and edge.
        if (std::find(triggered.begin(), triggered.end(), reg.first) == triggered.end()) return;
        pending = true;
        for (const auto& probe : c.probes) {
            std::copy_n(values.begin() + probe.first, probe.width, sample.begin() + probe.first);
        }
    }

    void frame(Time now, std::span<const Bit> values, std::span<const Id> touched) override {
        if (pending) {
            ++edges;
            pending = false;
            Time count = 0;
            for (const auto& probe : c.probes) {
                for (Id id = probe.first; id < probe.first + probe.width; ++id) {
                    if (prior[id] == values[id] && sample[id] != values[id]) ++count;
                }
            }
            hidden_bits += count;
            if (count) ++hidden_edges;
            if (!opts.quiet && (!opts.only_hidden || count)) {
                emit(now, "prior", prior);
                emit(now, "sample", sample);
                emit(now, "settled", values);
            }
        }
        if (!now) std::copy_n(values.begin(), prior.size(), prior.begin());
        else {
            for (Id id : touched) {
                if (id < prior.size()) prior[id] = values[id];
            }
        }
    }

    int finish(Time end, const Stats& stats) const {
        if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("could not finish capture CSV");
        if (opts.stats) {
            const auto& n = c.nodes[reg.first];
            std::cerr << "register=" << reg.name << " clock=" << c.nodes[n.args[1]].name
                      << " edge=" << (n.falling ? "falling" : "rising")
                      << " edges=" << edges << " hidden_edges=" << hidden_edges << " hidden_bits=" << hidden_bits
                      << " rows=" << rows << " checks=" << stats.checks << " failures=" << stats.failures
                      << " from_ns=" << opts.from.value_or(0) << " until_ns=" << end << '\n';
        }
        if (stats.failures) std::cerr << stats.failures << " of " << stats.checks << " expectations failed\n";
        if (opts.fail_hidden && hidden_edges) {
            std::cerr << hidden_edges << " of " << edges << " captures contained hidden changes\n";
        }
        return stats.failures || (opts.fail_hidden && hidden_edges) ? 1 : 0;
    }
};
} // namespace

int capture(Circuit c, const std::string& source, int count, char** args) {
    const auto opts = parse_flags(count, args);
    if (source == "-" && opts.vectors == "-") throw std::invalid_argument("netlist and vectors cannot both use stdin");
    if (opts.vectors) load_vectors(c, c.base, *opts.vectors);
    const auto end = c.horizon(c.base, opts.until);
    if (opts.from.value_or(0) > end) throw std::invalid_argument("--from exceeds simulation end");
    select_probes(c, opts.signals);
    Snapshots observer(c, source, opts);
    const auto stats = simulate(c, c.base, end, observer, opts.max_slots);
    return observer.finish(end, stats);
}
} // namespace ew
