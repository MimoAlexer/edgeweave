#include "table.hpp"

#include <algorithm>
#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
using Count = std::uint64_t;

struct Options {
    TableOptions table;
    bool fail = false, examples = false;
};

Options parse_options(int count, char** args) {
    Options opts;
    opts.table.ternary = true;
    bool cases = false, limit = false;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        if (arg == "--inputs" && opts.table.inputs.empty()) opts.table.inputs = parse_names(value(), arg);
        else if (arg == "--signals" && opts.table.outputs.empty()) opts.table.outputs = parse_names(value());
        else if (arg == "--examples" && !opts.examples) opts.examples = true;
        else if (arg == "--replay" && !opts.table.replay) opts.table.replay = true;
        else if (arg == "--quiet" && !opts.table.quiet) opts.table.quiet = true;
        else if (arg == "--stats" && !opts.table.stats) opts.table.stats = true;
        else if (arg == "--fail-on-loss" && !opts.fail) opts.fail = true;
        else if (arg == "--max-cases" && !cases) {
            cases = true;
            opts.table.max_cases = parse_time(value());
            if (!opts.table.max_cases) throw std::invalid_argument("--max-cases must be positive");
        } else if (arg == "--limit" && !limit) {
            limit = true;
            opts.table.report_limit = parse_time(value());
            if (!opts.table.report_limit) throw std::invalid_argument("--limit must be positive");
        } else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if (opts.examples && opts.table.replay) throw std::invalid_argument("choose --examples or --replay");
    if (limit && !opts.examples && !opts.table.replay) {
        throw std::invalid_argument("--limit needs --examples or --replay");
    }
    return opts;
}

struct Totals {
    Count known = 0, zero = 0, one = 0, ambiguous = 0;
    Count exact_known() const { return known + zero + one; }
};

class Audit {
    const Circuit& circuit;
    const Options& opts;
    Pinout pins;
    Table table;
    Assignments ternary;
    std::vector<Id> outputs;
    std::vector<Totals> columns;
    Count cases = 0, binary = 0, loss_patterns = 0, reported = 0;
    Id table_bytes = 0;

    // First build the complete two-level truth table. If any fully
    // specified row still returns x, it cannot serve as a Boolean oracle.
    void binary_table(std::span<Bit> data, Assignments& inputs) {
        Id offset = 0;
        for (Count first = 0; first < binary;) {
            const auto count = static_cast<unsigned>(std::min<Count>(64, binary - first));
            table.evaluate(inputs.batch(first, count));
            for (unsigned lane = 0; lane < count; ++lane) {
                for (Id id : outputs) {
                    const auto bit = table.level(id).bit(lane);
                    if (bit == Bit::x) {
                        throw std::invalid_argument("binary assignment " + std::to_string(first + lane) +
                            " leaves '" + circuit.nodes[id].name + "' unknown: check fixed inputs or constants");
                    }
                    data[offset++] = bit;
                }
            }
            first += count;
        }
    }

    void header() const {
        std::cout << (opts.table.replay ? "time_ns" : "case");
        for (const auto& view : pins.inputs) std::cout << ",drive." << view.name;
        for (const auto& view : pins.outputs) {
            if (opts.table.replay) std::cout << ",expect." << view.name;
            else std::cout << ",sim." << view.name << ",exact." << view.name;
        }
        std::cout.put('\n');
    }

    void example(unsigned lane, const Bit* exact) {
        ++reported;
        std::cout << cases;
        for (const auto& view : pins.inputs) table.print(view, lane);
        for (const auto& view : pins.outputs) {
            if (!opts.table.replay) table.print(view, lane);
            std::cout.put(',');
            for (Id i = 0; i < view.width; ++i) std::cout.put(digit(*exact++));
        }
        std::cout.put('\n');
        if (!std::cout) throw std::runtime_error("could not write xprop example");
    }

    void visit(const Bit* exact) {
        const auto lane = static_cast<unsigned>(cases % 64);
        if (!lane) {
            const auto count = static_cast<unsigned>(std::min<Count>(64, ternary.size() - cases));
            table.evaluate(ternary.batch(cases, count));
        }
        bool loss = false;
        const auto mask = Mask{1} << lane;
        for (Id i = 0; i < outputs.size(); ++i) {
            const auto value = table.level(outputs[i]);
            auto& totals = columns[i];
            if ((value.zero | value.one) & mask) {
                if (((value.zero & mask) ? Bit::low : Bit::high) != exact[i]) {
                    throw std::logic_error("unsound known value in ternary evaluation");
                }
                ++totals.known;
            } else if (exact[i] == Bit::x) {
                ++totals.ambiguous;
            } else {
                loss = true;
                if (exact[i] == Bit::low) ++totals.zero;
                else ++totals.one;
            }
        }
        if (loss) {
            ++loss_patterns;
            if (!opts.table.quiet && (opts.examples || opts.table.replay) &&
                reported < opts.table.report_limit) example(lane, exact);
        }
        ++cases;
    }

    // The two halves are tables over the same remaining inputs, with
    // the next input fixed at 0 or 1. Their pointwise consensus is the
    // table for x. Recursing in 0,1,x order streams all ternary rows.
    // Scratch holds one half-table per level, at most binary-1 rows.
    void walk(const Bit* data, Id size, Bit* scratch) {
        if (size == outputs.size()) {
            visit(data);
            return;
        }
        const auto half = size / 2;
        walk(data, half, scratch);
        walk(data + half, half, scratch);
        for (Id i = 0; i < half; ++i) {
            scratch[i] = data[i] == data[i + half] ? data[i] : Bit::x;
        }
        walk(scratch, half, scratch + half);
    }

    void report() {
        const bool summary = !opts.table.quiet && !opts.examples && !opts.table.replay;
        if (summary) {
            std::cout << "signal,patterns,exact_known,sim_known,lost_zero,lost_one,ambiguous\n";
        }
        Totals totals;
        for (Id i = 0; i < outputs.size(); ++i) {
            const auto& col = columns[i];
            totals.known += col.known;
            totals.zero += col.zero;
            totals.one += col.one;
            totals.ambiguous += col.ambiguous;
            if (summary) {
                std::cout << circuit.nodes[outputs[i]].name << ',' << cases << ',' << col.exact_known()
                          << ',' << col.known << ',' << col.zero << ',' << col.one << ',' << col.ambiguous << '\n';
                ++reported;
            }
        }
        if (!opts.table.quiet && !std::cout.flush()) throw std::runtime_error("cannot finish xprop report");
        if (opts.table.stats) {
            std::cerr << "input_bits=" << pins.input_bits << " output_bits=" << outputs.size()
                      << " binary=" << binary << " patterns=" << cases << " loss_patterns=" << loss_patterns
                      << " exact_known=" << totals.exact_known() << " sim_known=" << totals.known
                      << " lost_zero=" << totals.zero << " lost_one=" << totals.one
                      << " ambiguous=" << totals.ambiguous << " reported=" << reported
                      << " table_bytes=" << table_bytes << '\n';
        }
    }

public:
    Audit(const Circuit& c, const Options& options)
        : circuit(c), opts(options), pins(c, opts.table), table(c, pins), ternary(pins.input_bits, opts.table) {
        for (const auto& v : pins.outputs) {
            for (Id i = v.width; i > 0; --i) outputs.push_back(v.first + i - 1);
        }
        columns.resize(outputs.size());
    }

    int run() {
        auto settings = opts.table;
        settings.ternary = false;
        Assignments inputs(pins.input_bits, settings);
        binary = inputs.size();
        // The ternary case bound is checked first, so 2 * binary fits.
        if ((2 * binary - 1) > (64 * 1024 * 1024) / outputs.size()) {
            throw std::runtime_error("xprop tables exceed 64 MiB: select fewer input or output bits");
        }
        const Id size = static_cast<Id>(binary) * outputs.size();
        std::vector<Bit> data(size), scratch(size - outputs.size());
        table_bytes = size + scratch.size();
        binary_table(data, inputs);
        if ((opts.examples || opts.table.replay) && !opts.table.quiet) header();
        walk(data.data(), size, scratch.data());
        if (cases != ternary.size()) throw std::logic_error("incomplete xprop traversal");
        report();
        if (opts.fail && loss_patterns) {
            std::cerr << loss_patterns << " patterns lose at least one known bit\n";
            return 1;
        }
        return 0;
    }
};
} // namespace

int xprop(const Circuit& circuit, int count, char** args) {
    const auto opts = parse_options(count, args);
    return Audit(circuit, opts).run();
}
} // namespace ew
