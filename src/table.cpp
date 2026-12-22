#include "plane_ops.hpp"

#include <algorithm>
#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
using Count = std::uint64_t;

std::vector<View> select(const Circuit& c, const std::vector<std::string>& names, bool inputs) {
    std::vector<View> columns;
    if (names.empty()) {
        if (inputs) {
            for (const auto& signal : c.signals) {
                if (c.nodes[signal.first].kind == Kind::input) {
                    columns.push_back(c.resolve(Selector{signal.name}));
                }
            }
        } else {
            for (const auto& view : c.probes) {
                if (c.nodes[view.first].kind != Kind::input) columns.push_back(view);
            }
        }
        return columns;
    }
    std::vector<bool> seen(c.visible_count());
    for (const auto& name : names) {
        auto view = c.resolve(selector(name));
        if (inputs && c.nodes[view.first].kind != Kind::input) {
            throw std::invalid_argument("--inputs needs a primary input, got '" + name + "'");
        }
        for (Id id = view.first; id < view.first + view.width; ++id) {
            if (seen[id]) throw std::invalid_argument("overlapping table columns at '" + name + "'");
            seen[id] = true;
        }
        columns.push_back(std::move(view));
    }
    return columns;
}
} // namespace

TableOptions table_options(int count, char** args, bool comparing) {
    TableOptions opts;
    bool limit = false, rows = false;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() {
            if (++i == count) throw std::invalid_argument("missing value for " + arg);
            return std::string_view(args[i]);
        };
        if (arg == "--inputs" && opts.inputs.empty()) opts.inputs = parse_names(value(), "--inputs");
        else if (arg == "--signals" && opts.outputs.empty()) opts.outputs = parse_names(value());
        else if (arg == "--ternary" && !opts.ternary) opts.ternary = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (comparing && arg == "--replay" && !opts.replay) opts.replay = true;
        else if (comparing && arg == "--limit" && !rows) {
            opts.report_limit = parse_time(value());
            rows = true;
        } else if (arg == "--max-cases" && !limit) {
            opts.max_cases = parse_time(value());
            if (!opts.max_cases) throw std::invalid_argument("--max-cases must be positive");
            limit = true;
        } else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    return opts;
}

Pinout::Pinout(const Circuit& c, const TableOptions& opts)
    : inputs(select(c, opts.inputs, true)), outputs(select(c, opts.outputs, false)) {
    if (outputs.empty()) throw std::invalid_argument("no non-input probes, select outputs with --signals");
    for (const auto& v : inputs) input_bits += v.width;
    for (const auto& v : outputs) output_bits += v.width;
}

Assignments::Assignments(Id bits, const TableOptions& opts) : radix(opts.ternary ? 3 : 2) {
    for (Id i = 0; i < bits; ++i) {
        if (total > opts.max_cases / radix) {
            throw std::invalid_argument("assignment count exceeds --max-cases " +
                                        std::to_string(opts.max_cases) + " for " +
                                        std::to_string(bits) + " input bits");
        }
        total *= radix;
    }
    patterns.resize(bits);
}

std::span<const Plane> Assignments::batch(Count first, unsigned count) {
    // Write runs of identical digits. The rightmost input bit changes
    // fastest, regardless of how variables are grouped into columns.
    Count stride = 1;
    for (Id pos = patterns.size(); pos > 0; --pos, stride *= radix) {
        auto& plane = patterns[pos - 1];
        plane = {};
        auto value = (first / stride) % radix;
        Count remaining = stride - first % stride;
        for (unsigned lane = 0; lane < count;) {
            const unsigned length = static_cast<unsigned>(std::min<Count>(remaining, count - lane));
            const auto mask = low_bits(length) << lane;
            if (value == 0) plane.zero |= mask;
            if (value == 1) plane.one |= mask;
            lane += length;
            remaining = stride;
            if (++value == radix) value = 0;
        }
    }
    return patterns;
}

Table::Table(const Circuit& circuit, const Pinout& pins)
    : c(circuit), values(c.nodes.size()) {
    for (const auto& view : pins.inputs) {
        for (Id i = view.width; i > 0; --i) variables.push_back(view.first + i - 1);
    }
    for (Id i = 0; i < c.nodes.size(); ++i) {
        const auto& n = c.nodes[i];
        if (n.kind == Kind::clock || n.kind == Kind::dff || n.delay) {
            throw std::invalid_argument(c.location(n.line) +
                                        ": requires a zero-delay combinational circuit");
        }
        if (!is_gate(n.kind)) values[i] = constant(n.initial);
        else program.push_back(i);
    }
    // Mark the transitive fan-in of the selected outputs. The compiler
    // already assigned contiguous ranks to all combinational gates.
    std::vector<bool> used(c.nodes.size());
    for (const auto& v : pins.outputs) {
        for (Id i = 0; i < v.width; ++i) used[v.first + i] = true;
    }
    for (Id i = 0; i < c.nodes.size(); ++i) {
        if (is_gate(c.nodes[i].kind)) program[c.nodes[i].rank] = i;
    }
    for (auto it = program.rbegin(); it != program.rend(); ++it) {
        if (!used[*it]) continue;
        const auto& n = c.nodes[*it];
        for (unsigned pin = 0; pin < n.arity; ++pin) used[n.args[pin]] = true;
    }
    std::erase_if(program, [&](Id id) { return !used[id]; });
}

void Table::evaluate(std::span<const Plane> input) {
    for (Id i = 0; i < variables.size(); ++i) values[variables[i]] = input[i];
    for (Id id : program) values[id] = evaluate_gate(c.nodes[id], values);
}

Mask Table::differences(const Table& other, const View& a, const View& b) const {
    Mask changed = 0;
    for (Id bit = 0; bit < a.width; ++bit) {
        const auto u = values[a.first + bit], v = other.values[b.first + bit];
        changed |= (u.zero ^ v.zero) | (u.one ^ v.one);
    }
    return changed;
}

void Table::print(const View& view, unsigned lane) const {
    std::cout.put(',');
    for (Id i = view.width; i > 0; --i) std::cout.put(digit(values[view.first + i - 1].bit(lane)));
}

int truth(const Circuit& c, const TableOptions& opts) {
    Pinout pins(c, opts);
    Table table(c, pins);
    Assignments assignments(pins.input_bits, opts);
    if (!opts.quiet) {
        std::cout << "time_ns";
        for (const auto& v : pins.inputs) std::cout << ",drive." << v.name;
        for (const auto& v : pins.outputs) std::cout << ",expect." << v.name;
        std::cout << '\n';
    }
    Count batches = 0;
    for (Count first = 0; first < assignments.size();) {
        const auto count = static_cast<unsigned>(std::min<Count>(64, assignments.size() - first));
        table.evaluate(assignments.batch(first, count));
        ++batches;
        if (!opts.quiet) {
            for (unsigned lane = 0; lane < count; ++lane) {
                std::cout << first + lane;
                for (const auto& v : pins.inputs) table.print(v, lane);
                for (const auto& v : pins.outputs) table.print(v, lane);
                std::cout << '\n';
            }
            if (!std::cout) throw std::runtime_error("cannot write truth table");
        }
        first += count;
    }
    if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("cannot finish truth table");
    if (opts.stats) {
        std::cerr << "input_bits=" << pins.input_bits << " output_bits=" << pins.output_bits
                  << " cases=" << assignments.size() << " batches=" << batches
                  << " gates=" << table.gate_count() << '\n';
    }
    return 0;
}
} // namespace ew
