#include "timing.hpp"

#include <algorithm>
#include <compare>
#include <iostream>
#include <stdexcept>
#include <utility>

namespace ew {
namespace {
// A path sum can exceed uint64 even with only two valid delay literals.
// Two base-10^18 limbs cover every possible sum in the bounded node graph.
struct Delay {
    static constexpr Time base = 1'000'000'000'000'000'000ULL;
    Time high = 0, low = 0;
    auto operator<=>(const Delay&) const = default;

    Delay operator+(Time amount) const {
        const auto sum = low + amount % base;
        return {high + amount / base + sum / base, sum % base};
    }

    std::string text() const {
        const auto tail = std::to_string(low);
        if (!high) return tail;
        return std::to_string(high) + std::string(18 - tail.size(), '0') + tail;
    }
};

struct Options {
    bool captures = false, quiet = false, stats = false, edges = false;
    std::optional<Time> top;
    std::optional<Delay> budget;
    std::vector<std::string> signals;
};

Options parse_flags(int count, char** args) {
    Options opts;
    for (int i = 0; i < count; ++i) {
        const std::string arg = args[i];
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        if (arg == "--signals" && opts.signals.empty()) opts.signals = parse_names(value());
        else if (arg == "--budget" && !opts.budget) opts.budget = Delay{} + parse_time(value());
        else if (arg == "--captures" && !opts.captures) opts.captures = true;
        else if (arg == "--edges" && !opts.edges) opts.edges = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--top" && !opts.top) {
            opts.top = parse_time(value());
            if (!*opts.top) throw std::invalid_argument("--top must be positive");
        } else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    return opts;
}

struct Arrival {
    Delay delay;
    Id source;
    Id previous;
    std::size_t stages;
};

// The ordinary report tracks one arrival per signal. Edge mode gives
// each signal separate rise and fall entries and follows the permitted
// input/output transitions at each primitive pin.
class Paths {
    const Circuit& c;
    const Options& opts;
    Id visible, stride;
    std::vector<Arrival> arrivals;
    std::vector<Id> ends;

    Id slot(Id id, Id edge) const { return id * stride + edge; }
    Id signal(Id entry) const { return entry / stride; }
    Id polarity(Id entry) const { return entry % stride; }
    const char* direction(Id entry) const { return polarity(entry) ? "fall" : "rise"; }

    bool compatible(Kind kind, unsigned pin, Id input, Id output) const {
        if (!opts.edges) return true;
        switch (kind) {
        case Kind::inv:
        case Kind::nand:
        case Kind::nor: return input != output;
        case Kind::lxor:
        case Kind::xnor: return true;
        case Kind::mux: return pin == 0 || input == output;
        default: return input == output;
        }
    }

    void analyze() {
        std::vector<Id> ordered(c.nodes.size());
        std::size_t gates = 0;
        for (Id id = 0; id < c.nodes.size(); ++id) {
            const auto& n = c.nodes[id];
            if (is_gate(n.kind)) {
                ordered[n.rank] = id;
                ++gates;
            } else {
                const Time launch = n.kind == Kind::dff ? n.delay : 0;
                for (Id edge = 0; edge < stride; ++edge) {
                    const auto start = slot(id, edge);
                    arrivals[start] = {Delay{} + launch, start, start, 0};
                }
            }
        }
        for (std::size_t i = 0; i < gates; ++i) {
            const Id id = ordered[i];
            const auto& n = c.nodes[id];
            for (Id output = 0; output < stride; ++output) {
                Id best = no_id;
                for (unsigned pin = 0; pin < n.arity; ++pin) {
                    for (Id input = 0; input < stride; ++input) {
                        if (!compatible(n.kind, pin, input, output)) continue;
                        const auto candidate = slot(n.args[pin], input);
                        if (best == no_id || arrivals[candidate].delay > arrivals[best].delay) best = candidate;
                    }
                }
                const auto& prev = arrivals[best];
                const auto delay = opts.edges ? (output ? n.fall() : n.delay) : n.maximum_delay();
                arrivals[slot(id, output)] = {prev.delay + delay, prev.source, best,
                                              prev.stages + static_cast<Id>(id < visible)};
            }
        }
    }

    Id terminal(Id endpoint) const {
        if (!opts.captures) return endpoint;
        const auto& q = c.nodes[signal(endpoint)];
        Id best = slot(q.args[0], polarity(endpoint));
        for (Id pin : q.capture_inputs()) {
            if (pin == no_id) continue;
            const Id candidate = slot(pin, polarity(endpoint));
            if (arrivals[candidate].delay > arrivals[best].delay) best = candidate;
        }
        return best;
    }

    std::string clock(Id id) const {
        const auto& node = c.nodes[id];
        if (node.kind == Kind::dff) return c.nodes[node.args[1]].name;
        return {};
    }

    std::string source(Id id) const {
        const auto& n = c.nodes[id];
        return id < visible || n.kind == Kind::dff ? n.name : std::string(1, digit(n.initial));
    }

    std::string path(Id endpoint) const {
        std::vector<Id> chain;
        Id cursor = terminal(endpoint);
        while (cursor != arrivals[cursor].source) {
            if (signal(cursor) < visible) chain.push_back(signal(cursor));
            cursor = arrivals[cursor].previous;
        }
        std::string result = source(signal(cursor));
        for (auto it = chain.rbegin(); it != chain.rend(); ++it) {
            result += " -> " + c.nodes[*it].name;
        }
        if (opts.captures) {
            const auto& q = c.nodes[signal(endpoint)];
            result += " -> " + q.name;
            result += q.pin_name(signal(terminal(endpoint)));
        }
        return result;
    }

public:
    Paths(const Circuit& circuit, const Options& options)
        : c(circuit), opts(options), visible(c.visible_count()), stride(options.edges ? 2 : 1),
          arrivals(c.nodes.size() * stride) {
        auto selected = c.endpoints(opts.signals, opts.captures);
        if (selected.empty()) throw std::invalid_argument("no matching timing endpoints");
        ends.reserve(selected.size() * stride);
        for (auto id : selected) {
            for (Id edge = 0; edge < stride; ++edge) ends.push_back(slot(id, edge));
        }
        analyze();
    }

    int report() {
        auto delay = [&](Id endpoint) { return arrivals[terminal(endpoint)].delay; };
        const auto limit = static_cast<std::size_t>(std::min<Time>(opts.top.value_or(10), ends.size()));
        std::partial_sort(ends.begin(), ends.begin() + static_cast<std::ptrdiff_t>(limit), ends.end(),
                          [&](Id a, Id b) {
            if (delay(a) != delay(b)) return delay(a) > delay(b);
            if (signal(a) == signal(b)) return polarity(a) < polarity(b);
            return c.nodes[signal(a)].name < c.nodes[signal(b)].name;
        });
        std::size_t violations = 0;
        if (opts.budget) {
            for (Id id : ends) {
                if (delay(id) > *opts.budget) ++violations;
            }
        }
        if (!opts.quiet) {
            std::cout << (opts.edges ? "type,endpoint,edge,source,source_edge," : "type,endpoint,source,")
                      << "launch_clock,capture_clock,delay_ns,stages,path\n";
            for (std::size_t i = 0; i < limit; ++i) {
                const Id endpoint = ends[i], id = signal(endpoint);
                const auto& a = arrivals[terminal(endpoint)];
                std::cout << (opts.captures ? "capture," : "probe,") << c.nodes[id].name << ',';
                if (opts.edges) std::cout << direction(endpoint) << ',';
                std::cout << source(signal(a.source)) << ',';
                if (opts.edges) std::cout << direction(a.source) << ',';
                std::cout << clock(signal(a.source)) << ','
                          << (opts.captures ? clock(id) : "") << ',' << a.delay.text()
                          << ',' << a.stages << ',' << path(endpoint) << '\n';
            }
            if (!std::cout.flush()) throw std::runtime_error("could not write timing report");
        }
        if (opts.stats) {
            std::cerr << "endpoints=" << ends.size() / stride << " reported=" << (opts.quiet ? 0 : limit)
                      << " worst_ns=" << delay(ends.front()).text()
                      << " violations=" << violations;
            if (opts.edges) std::cerr << " edge_paths=" << ends.size();
            std::cerr << '\n';
        }
        if (violations) {
            std::cerr << violations << " paths exceed " << opts.budget->text()
                      << " ns, longest to " << c.nodes[signal(ends.front())].name;
            if (opts.edges) std::cerr << ' ' << direction(ends.front());
            std::cerr << " is " << delay(ends.front()).text() << " ns\n";
        }
        return violations ? 1 : 0;
    }
};
} // namespace

int timing(const Circuit& c, int count, char** args) {
    const auto opts = parse_flags(count, args);
    return Paths(c, opts).report();
}
} // namespace ew
