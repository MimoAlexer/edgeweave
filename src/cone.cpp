#include "timing.hpp"
#include "kind_name.hpp"

#include <algorithm>
#include <iostream>
#include <numeric>
#include <stdexcept>

namespace ew {
namespace {
struct Options {
    bool captures = false, fanout = false, through = false;
    bool quiet = false, stats = false;
    std::optional<bool> json;
    std::optional<Time> depth, limit;
    std::vector<std::string> signals;
};

Options parse_flags(int count, char** args) {
    Options opts;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        if (arg == "--signals" && opts.signals.empty()) opts.signals = parse_names(value());
        else if (arg == "--depth" && !opts.depth) opts.depth = parse_time(value());
        else if (arg == "--captures" && !opts.captures) opts.captures = true;
        else if (arg == "--fanout" && !opts.fanout) opts.fanout = true;
        else if (arg == "--through-registers" && !opts.through) opts.through = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (arg == "--max-nodes" && !opts.limit) {
            opts.limit = parse_time(value());
            if (!*opts.limit) throw std::invalid_argument("--max-nodes must be positive");
        } else if (arg == "--format" && !opts.json) {
            const auto format = value();
            if (format != "dot" && format != "json") throw std::invalid_argument("expected dot or json");
            opts.json = format == "json";
        } else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    return opts;
}

enum Pin : unsigned char { a, b, sel, zero, one, data, clk, en, reset };
constexpr std::string_view pins[] = {"A", "B", "S", "D0", "D1", "D", "CLK", "EN", "RESET"};

// Pin multiplicity matters. A signal on both inputs of an XOR contributes
// two edges even though there is just one source and one destination.
template<class Emit>
void inputs(const Node& node, Emit emit) {
    if (node.kind == Kind::dff) {
        emit(node.args[0], data);
        emit(node.args[1], clk);
        if (node.enable != no_id) emit(node.enable, en);
        if (node.reset != no_id) emit(node.reset, reset);
    } else if (node.kind == Kind::mux) {
        emit(node.args[0], sel);
        emit(node.args[1], zero);
        emit(node.args[2], one);
    } else if (node.arity) {
        emit(node.args[0], a);
        if (node.arity == 2) emit(node.args[1], b);
    }
}

struct EdgeLink {
    Id from, to;
    Pin pin;
};

// The event engine skips storage pins and combines RAM listeners. For
// structural fanout build a compact exact pin index only when requested.
// A two-million-node circuit has at most eight million input pins.
struct Loads {
    struct Load { std::uint32_t target; Pin pin; };
    std::vector<std::uint32_t> begin;
    std::vector<Load> links;

    explicit Loads(const Circuit& c) : begin(c.nodes.size() + 1) {
        for (const auto& node : c.nodes) inputs(node, [&](Id id, Pin) { ++begin[id + 1]; });
        std::partial_sum(begin.begin(), begin.end(), begin.begin());
        links.resize(begin.back());
        auto next = begin;
        for (Id id = 0; id < c.nodes.size(); ++id) {
            inputs(c.nodes[id], [&](Id src, Pin pin) {
                links[next[src]++] = {static_cast<std::uint32_t>(id), pin};
            });
        }
    }
};

class Cone {
    const Circuit& c;
    const Options& opts;
    std::vector<Id> distance, order;
    std::vector<EdgeLink> links;
    Id roots = 0, registers = 0;

    void add(Id id, Id depth) {
        if (distance[id] != no_id) return;
        if (order.size() == opts.limit.value_or(4096)) {
            throw std::runtime_error("cone exceeds --max-nodes " + std::to_string(order.size()) +
                                     ", reduce --depth or raise the limit");
        }
        distance[id] = depth;
        if (c.nodes[id].kind == Kind::dff) ++registers;
        order.push_back(id);
    }

    std::string_view boundary(Id id) const {
        if (opts.depth && distance[id] == *opts.depth) return "depth";
        if (!opts.through && distance[id] && c.nodes[id].kind == Kind::dff) return "register";
        return {};
    }

    void collect() {
        for (auto id : c.endpoints(opts.signals, opts.captures)) add(id, 0);
        if (order.empty()) throw std::invalid_argument("no cone roots selected");
        roots = order.size();
        std::optional<Loads> loads;
        if (opts.fanout && opts.depth != 0) loads.emplace(c);
        for (Id head = 0; head < order.size(); ++head) {
            const auto current = order[head];
            if (!boundary(current).empty()) continue;
            const auto next = distance[current] + 1;
            if (loads) {
                for (Id j = loads->begin[current]; j < loads->begin[current + 1]; ++j) {
                    const auto [target, pin] = loads->links[j];
                    add(target, next);
                    links.push_back({current, target, pin});
                }
            } else {
                inputs(c.nodes[current], [&](Id src, Pin pin) {
                    add(src, next);
                    links.push_back({src, current, pin});
                });
            }
        }
    }

    // Net names come from the restricted identifier grammar, with optional
    // numeric lane, storage or helper suffixes. No embedded quotes or paths.
    void json() const {
        std::cout << "{\"direction\":\"" << (opts.fanout ? "fanout" : "fanin") << "\",\"nodes\":[";
        for (Id i = 0; i < order.size(); ++i) {
            const auto id = order[i];
            const auto& n = c.nodes[id];
            const auto pos = c.position(n.line);
            if (i) std::cout << ',';
            std::cout << "\n  {\"name\":\"" << n.name << "\",\"kind\":\"" << kind_name(n.kind)
                      << "\",\"line\":" << pos.line << ",\"depth\":" << distance[id]
                      << ",\"root\":" << (distance[id] ? "false" : "true")
                      << ",\"hidden\":" << (id >= c.visible_count() ? "true" : "false");
            if (pos.library) std::cout << ",\"library_index\":" << pos.library;
            if (!boundary(id).empty()) std::cout << ",\"boundary\":\"" << boundary(id) << '"';
            if (n.kind == Kind::clock) {
                const auto shape = c.clock_shape(id);
                if (shape.low == shape.high) std::cout << ",\"half_period_ns\":" << shape.low;
                else std::cout << ",\"low_ns\":" << shape.low << ",\"high_ns\":" << shape.high;
                if (shape.low != shape.high || c.clock_starts.contains(id)) {
                    std::cout << ",\"first_rise_ns\":" << shape.first;
                }
            } else std::cout << ",\"delay_ns\":" << n.maximum_delay();
            if (is_gate(n.kind) && (n.delay || n.transport)) {
                std::cout << ",\"rise_ns\":" << n.delay << ",\"fall_ns\":" << n.fall()
                          << ",\"mode\":\"" << (n.transport ? "transport" : "inertial") << '"';
            }
            if (!is_gate(n.kind)) std::cout << ",\"initial\":\"" << digit(n.initial) << '"';
            if (n.kind == Kind::dff) {
                std::cout << ",\"edge\":\"" << (n.falling ? "falling" : "rising") << '"';
                if (n.reset != no_id) std::cout << ",\"reset_value\":\"" << digit(n.reset_value) << '"';
            }
            std::cout << '}';
        }
        std::cout << "\n],\"edges\":[";
        for (Id i = 0; i < links.size(); ++i) {
            const auto [from, to, pin] = links[i];
            if (i) std::cout << ',';
            std::cout << "\n  {\"from\":\"" << c.nodes[from].name << "\",\"to\":\""
                      << c.nodes[to].name << "\",\"pin\":\"" << pins[pin] << "\"}";
        }
        std::cout << "\n]}\n";
    }

    void dot() const {
        std::cout << "digraph edgeweave {\n"
                     "  graph [rankdir=LR, bgcolor=\"white\", pad=0.25, nodesep=0.28, ranksep=0.65];\n"
                     "  node [shape=box, style=\"rounded,filled\", fontname=\"Helvetica\", "
                     "color=\"#24545c\", fontcolor=\"#142e3a\", fillcolor=\"#e4f3f1\"];\n"
                     "  edge [fontname=\"Helvetica\", fontsize=10, color=\"#4a6873\", fontcolor=\"#34525d\"];\n";
        for (auto id : order) {
            const auto& n = c.nodes[id];
            std::cout << "  n" << id << " [label=\"" << n.name << "\\n" << kind_name(n.kind);
            if (n.kind == Kind::clock) {
                const auto shape = c.clock_shape(id);
                if (shape.low == shape.high) std::cout << "  half " << shape.low << " ns";
                else std::cout << "  low " << shape.low << " ns  high " << shape.high << " ns";
                if (c.clock_starts.contains(id)) std::cout << "  first " << shape.first << " ns";
            } else if (n.kind == Kind::dff) std::cout << (n.falling ? "  fall" : "  rise");
            else if (!is_gate(n.kind)) std::cout << "  " << digit(n.initial);
            if (n.delay && n.kind != Kind::clock) {
                std::cout << "  +" << n.delay;
                if (n.fall() != n.delay) std::cout << '/' << n.fall();
                std::cout << " ns";
            }
            if (n.transport) std::cout << " transport";
            std::cout << "\"";
            if (n.kind == Kind::dff) std::cout << ", shape=component, fillcolor=\"#fff0d3\"";
            else if (!is_gate(n.kind)) std::cout << ", shape=ellipse, fillcolor=\"#edf0f8\"";
            if (!distance[id]) std::cout << ", penwidth=2.8, color=\"#006e71\"";
            if (!boundary(id).empty()) std::cout << ", style=\"dashed,filled\"";
            std::cout << "];\n";
        }
        for (const auto& [from, to, pin] : links) {
            std::cout << "  n" << from << " -> n" << to << " [label=\"" << pins[pin] << "\"";
            if (pin == clk) std::cout << ", style=dashed";
            std::cout << "];\n";
        }
        std::cout << "}\n";
    }

public:
    Cone(const Circuit& circuit, const Options& options)
        : c(circuit), opts(options), distance(c.nodes.size(), no_id) {
        collect();
    }

    void report() const {
        if (!opts.quiet) {
            if (opts.json.value_or(false)) json();
            else dot();
            if (!std::cout.flush()) throw std::runtime_error("could not write cone report");
        }
        if (opts.stats) std::cerr << "roots=" << roots << " nodes=" << order.size()
                                 << " edges=" << links.size() << " registers=" << registers
                                 << " max_depth=" << distance[order.back()] << '\n';
    }
};
} // namespace

int cone(const Circuit& circuit, int count, char** options) {
    const auto opts = parse_flags(count, options);
    Cone(circuit, opts).report();
    return 0;
}
} // namespace ew
