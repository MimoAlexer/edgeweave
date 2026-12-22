#include "timing.hpp"

#include <algorithm>
#include <iostream>
#include <stdexcept>
#include <utility>

namespace ew {
namespace {
struct Options {
    bool fail_all = false, quiet = false, stats = false;
    std::optional<Time> minimum;
    std::optional<Id> from, to;
    std::vector<std::string> signals;
};

Options parse_flags(const Circuit& c, int count, char** args) {
    Options opts;
    auto clock = [&](std::string_view name) {
        const auto view = c.resolve(selector(name));
        if (view.width != 1 || (c.nodes[view.first].kind != Kind::clock &&
                                c.triggered[view.first].empty())) {
            throw std::invalid_argument("expected one clock source, got '" + view.name + "'");
        }
        return view.first;
    };
    for (int i = 0; i < count; ++i) {
        const std::string arg = args[i];
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        if (arg == "--signals" && opts.signals.empty()) opts.signals = parse_names(value());
        else if (arg == "--from" && !opts.from) opts.from = clock(value());
        else if (arg == "--to" && !opts.to) opts.to = clock(value());
        else if (arg == "--fail-on-crossing" && !opts.fail_all) opts.fail_all = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--min-stages" && !opts.minimum) {
            opts.minimum = parse_time(value());
            if (!*opts.minimum) throw std::invalid_argument("--min-stages must be positive");
        } else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    return opts;
}

class Crossings {
    const Circuit& c;
    const Options& opts;
    const Id none, mixed;
    std::vector<Id> domain, follower, seen, toward_capture;
    std::vector<Id> queue, sources;
    std::uint64_t pairs = 0, failed = 0;
    std::size_t receivers = 0;

    Id clock(Id q) const { return c.nodes[q].args[1]; }

    // A cone with no register launch, or just the receiver's own domain,
    // needs no graph search. A second launch clock marks the cone mixed.
    void summarize() {
        std::vector<Id> order(c.nodes.size());
        Id gates = 0;
        for (Id i = 0; i < c.nodes.size(); ++i) {
            const auto& n = c.nodes[i];
            if (n.kind == Kind::dff) {
                domain[i] = clock(i);
                auto& user = follower[n.args[0]];
                user = user == none ? i : mixed;
                if (n.enable != no_id) follower[n.enable] = mixed;
                if (n.reset != no_id) follower[n.reset] = mixed;
            } else if (is_gate(n.kind)) {
                order[n.rank] = i;
                ++gates;
            }
        }
        for (Id i = 0; i < gates; ++i) {
            const auto id = order[i];
            auto& summary = domain[id];
            const auto& gate = c.nodes[id];
            for (unsigned pin = 0; pin < gate.arity; ++pin) {
                const auto tag = domain[gate.args[pin]];
                if (tag == none) continue;
                if (summary == none) summary = tag;
                else if (summary != tag) summary = mixed;
            }
        }
    }

    std::size_t sample_stages(Id capture) const {
        // A capture entered from a different clock cannot be part of a
        // same-clock direct-D chain cycle: every DFF has just one D input.
        std::size_t stages = 1;
        auto q = capture;
        while (c.fanout[q].empty() && follower[q] < none &&
               clock(follower[q]) == clock(capture) &&
               c.nodes[follower[q]].falling == c.nodes[capture].falling &&
               c.nodes[follower[q]].enable == no_id && c.nodes[follower[q]].reset == no_id) {
            q = follower[q];
            ++stages;
        }
        return stages;
    }

    void find_sources(Id capture) {
        queue.clear();
        sources.clear();
        const auto receive_clock = clock(capture);
        auto enqueue = [&](Id id, Id next) {
            if (seen[id] == capture || domain[id] == none || domain[id] == receive_clock) return;
            if (opts.from && domain[id] != mixed && domain[id] != *opts.from) return;
            seen[id] = capture;
            toward_capture[id] = next;
            queue.push_back(id);
        };
        for (Id pin : c.nodes[capture].capture_inputs()) {
            if (pin != no_id) enqueue(pin, capture);
        }
        // Breadth-first traversal gives one shortest primitive path per
        // launch bit. Generation stamps avoid a graph-sized clear each time.
        for (Id front = 0; front < queue.size(); ++front) {
            const auto id = queue[front];
            const auto& n = c.nodes[id];
            if (n.kind == Kind::dff) sources.push_back(id);
            else for (unsigned pin = 0; pin < n.arity; ++pin) enqueue(n.args[pin], id);
        }
    }

    void row(Id source, Id capture, std::size_t stages) const {
        const auto& start = c.nodes[source].name;
        const auto& end = c.nodes[capture].name;
        std::string path = start;
        std::size_t logic = 0;
        Id terminal = source;
        for (auto id = toward_capture[source]; id != capture; id = toward_capture[id]) {
            terminal = id;
            if (id < c.visible_count()) {
                path += " -> " + c.nodes[id].name;
                ++logic;
            }
        }
        std::cout << c.nodes[clock(source)].name << ',' << c.nodes[clock(capture)].name
                  << ',' << start << ',' << end << ',' << logic << ',' << stages << ','
                  << path << " -> " << end << c.nodes[capture].pin_name(terminal) << '\n';
        if (!std::cout) throw std::runtime_error("could not write crossings report");
    }

public:
    Crossings(const Circuit& circuit, const Options& options)
        : c(circuit), opts(options), none(c.nodes.size()), mixed(none + 1), domain(none, none),
          follower(none, none), seen(none, none), toward_capture(none, none) {
        summarize();
    }

    int report() {
        auto captures = c.endpoints(opts.signals, true);
        auto by_name = [&](Id a, Id b) { return c.nodes[a].name < c.nodes[b].name; };
        if (!opts.quiet) {
            std::sort(captures.begin(), captures.end(), by_name);
            std::cout << "launch_clock,capture_clock,source,capture,logic_stages,sample_stages,path\n";
        }
        for (const auto capture : captures) {
            if (opts.to && *opts.to != clock(capture)) continue;
            find_sources(capture);
            if (sources.empty()) continue;
            ++receivers;
            const auto stages = sample_stages(capture);
            pairs += sources.size();
            if (opts.fail_all || (opts.minimum && stages < *opts.minimum)) failed += sources.size();
            if (!opts.quiet) {
                std::sort(sources.begin(), sources.end(), by_name);
                for (Id launch : sources) row(launch, capture, stages);
            }
        }
        if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("cannot finish crossings CSV");
        if (opts.stats) {
            std::cerr << "receivers=" << receivers << " crossings=" << pairs
                      << " violations=" << failed << '\n';
        }
        if (failed) std::cerr << failed << " of " << pairs << " register crossings failed checks\n";
        return failed ? 1 : 0;
    }
};
} // namespace

int crossings(const Circuit& c, int count, char** args) {
    const auto opts = parse_flags(c, count, args);
    return Crossings(c, opts).report();
}
} // namespace ew
