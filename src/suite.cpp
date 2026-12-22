#include "suite.hpp"
#include "trace.hpp"

#include <algorithm>
#include <atomic>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <thread>

namespace ew {
SuiteOptions suite_options(std::string_view design, int count, char** args) {
    SuiteOptions opts;
    bool jobs = false, paths_only = false, stdin_used = design == "-";
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto number = [&]() {
            if (++i == count) throw std::invalid_argument("missing value for " + arg);
            return parse_time(args[i]);
        };
        if (paths_only || !arg.starts_with('-') || arg == "-") {
            if (arg == "-") {
                if (stdin_used) throw std::invalid_argument("only one input may use stdin");
                stdin_used = true;
            }
            opts.paths.push_back(arg);
        } else if (arg == "--") paths_only = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (arg == "--until" && !opts.until) opts.until = number();
        else if (arg == "--max-slots" && !opts.max_slots) {
            opts.max_slots = number();
            if (!*opts.max_slots) throw std::invalid_argument("--max-slots must be positive");
        } else if (arg == "--jobs" && !jobs) {
            const auto value = number();
            if (value < 1 || value > 32) throw std::invalid_argument("--jobs must be in 1..32");
            opts.jobs = static_cast<Id>(value);
            jobs = true;
        } else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if (opts.paths.empty()) throw std::invalid_argument("suite requires at least one vector file");
    return opts;
}

namespace {
struct Result {
    int status = 2;
    Time end = 0;
    Stats stats;
    std::string diagnostic;
};

Result scenario(const Circuit& circuit, const std::string& source, const SuiteOptions& opts, Id i) {
    Result result;
    std::ostringstream log;
    try {
        // The netlist may contain its own point checks and drives. Append
        // this file's actions to a private copy, even after a parse error.
        auto events = circuit.base;
        load_vectors(circuit, events, opts.paths[i]);
        result.end = circuit.horizon(events, opts.until);
        Trace trace(circuit, events, source, false, {}, log);
        result.stats = simulate(circuit, events, result.end, trace, opts.max_slots);
        result.status = result.stats.failures ? 1 : 0;
        if (result.status) {
            log << result.stats.failures << " of " << result.stats.checks << " expectations failed\n";
        }
    } catch (const std::exception& error) {
        log << error.what() << '\n';
    }
    result.diagnostic = std::move(log).str();
    return result;
}

void path_field(const std::string& text) {
    if (text.find_first_of(",\"\r\n") == text.npos) {
        std::cout << text;
        return;
    }
    std::cout.put('"');
    for (char ch : text) {
        if (ch == '"') std::cout.put('"');
        std::cout.put(ch);
    }
    std::cout.put('"');
}

void row(Id i, const std::string& path, const Result& r) {
    std::cout << i + 1 << ',';
    path_field(path);
    if (r.status == 2) {
        std::cout << ",error,,,,,,,,\n";
        return;
    }
    const auto& s = r.stats;
    std::cout << (r.status ? ",fail," : ",pass,") << r.end << ',' << s.slots << ','
              << s.gate_evals << ',' << s.captures << ',' << s.ram_samples << ','
              << s.triggers << ',' << s.checks << ',' << s.failures << '\n';
}
} // namespace

int suite(const Circuit& circuit, const std::string& source, const SuiteOptions& opts) {
    const Id count = opts.paths.size();
    std::vector<Result> results(count);
    std::atomic<Id> next{0};
    auto worker = [&]() {
        for (;;) {
            const auto index = next.fetch_add(1, std::memory_order_relaxed);
            if (index >= count) break;
            results[index] = scenario(circuit, source, opts, index);
        }
    };
    // Each worker owns a different result slot. The caller participates
    // in the work. Join all background workers before reading any results.
    {
        std::vector<std::jthread> threads;
        for (Id i = 1; i < std::min(count, opts.jobs); ++i) threads.emplace_back(worker);
        worker();
    }

    if (!opts.quiet) {
        std::cout << "index,scenario,status,until_ns,slots,gate_evals,captures,ram_samples,"
                     "triggers,checks,failures\n";
    }
    std::array<Id, 3> outcomes{};
    std::uint64_t checks = 0, failures = 0;
    for (Id i = 0; i < count; ++i) {
        const auto& result = results[i];
        ++outcomes[static_cast<Id>(result.status)];
        checks += result.stats.checks;
        failures += result.stats.failures;
        if (!opts.quiet) row(i, opts.paths[i], result);
        if (!result.diagnostic.empty()) {
            std::cerr << "scenario " << i + 1 << " (" << opts.paths[i] << ")\n" << result.diagnostic;
        }
    }
    if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("cannot write suite report");
    if (opts.stats) {
        std::cerr << "scenarios=" << count << " passed=" << outcomes[0] << " failed=" << outcomes[1]
                  << " errors=" << outcomes[2] << " checks=" << checks << " failures=" << failures << '\n';
    }
    return outcomes[2] ? 2 : outcomes[1] ? 1 : 0;
}
} // namespace ew
