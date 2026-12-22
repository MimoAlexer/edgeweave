#include "waveform.hpp"

#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
struct Difference {
    Id left, right;
    bool open = false, affected = false;
    Time first = 0, last = 0;
    Bit expected = Bit::x, actual = Bit::x;
};
} // namespace

int compare(const std::string& expected, const std::string& actual, const WaveOptions& opts) {
    if (expected == "-" && actual == "-") {
        throw std::runtime_error("only one trace can be read from stdin");
    }
    Waveform a(expected), b(actual);
    const auto names = a.select(opts.signals);
    if (names.size() != b.select(opts.signals).size()) {
        throw std::runtime_error("different trace signal sets, select shared names with --signals");
    }
    std::vector<Difference> diff;
    for (const auto& name : names) diff.push_back({a.column(name), b.column(name)});

    if (!opts.quiet) std::cout << "signal,start_ns,end_ns,expected,actual\n";
    std::uint64_t intervals = 0;
    std::size_t affected = 0;
    auto close = [&](Id i) {
        auto& d = diff[i];
        if (!d.open) return;
        ++intervals;
        if (!d.affected) ++affected;
        d.affected = true;
        d.open = false;
        if (!opts.quiet) {
            std::cout << names[i] << ',' << d.first << ',' << d.last << ','
                      << digit(d.expected) << ',' << digit(d.actual) << '\n';
            if (!std::cout) throw std::runtime_error("cannot write comparison CSV");
        }
    };
    const auto end = walk(a, &b, opts, [&](Time first, Time last) {
        for (Id i = 0; i < diff.size(); ++i) {
            auto& d = diff[i];
            Bit left = a.value(d.left), right = b.value(d.right);
            if (d.open && (d.expected != left || d.actual != right)) close(i);
            if (left == right) continue;
            if (!d.open) {
                d.first = first;
                d.expected = left;
                d.actual = right;
                d.open = true;
            }
            d.last = last;
        }
    });
    for (Id i = 0; i < diff.size(); ++i) close(i);
    if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("cannot finish comparison CSV");
    if (opts.stats) {
        std::cerr << "signals=" << names.size() << " from_ns=" << opts.from.value_or(0)
                  << " until_ns=" << end << " mismatching_signals=" << affected
                  << " intervals=" << intervals << '\n';
    }
    return intervals ? 1 : 0;
}
} // namespace ew
