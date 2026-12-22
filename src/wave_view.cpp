#include "waveform.hpp"

#include <algorithm>
#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
using Cell = std::uint8_t;

Cell level(Bit value) {
    if (value == Bit::low) return 1;
    if (value == Bit::high) return 2;
    return 4;
}

char display(Cell mask) {
    switch (mask) {
    case 1: return '_';
    case 2: return '-';
    case 4: return 'x';
    default: return '*';
    }
}

class Chart {
    const Waveform& trace;
    const std::vector<std::string> names;
    std::vector<Id> indices;
    const Id width;
    const Time start;
    std::vector<Cell> cells;
    Id columns = 0, label = 0;
    Time step = 1;

    // Doubling the duration represented by one column is exact for our
    // three-bit masks. Adjacent columns combine by union. No pulse can
    // disappear merely because both endpoints of its bin were low.
    void compress() {
        const Id reduced = (columns + 1) / 2;
        for (Id i = 0; i < names.size(); ++i) {
            auto* row = cells.data() + i * width;
            for (Id j = 0; j < reduced; ++j) {
                const auto second = 2 * j + 1;
                row[j] = static_cast<Cell>(row[2 * j] | (second < columns ? row[second] : 0));
            }
            std::fill(row + reduced, row + columns, Cell{0});
        }
        columns = reduced;
        step *= 2;
    }

    void ruler() const {
        std::string labels(columns, ' '), ticks(columns, '.');
        Id next = 0;
        for (Id i = 0; i < columns; i += 5) {
            ticks[i] = i % 10 == 0 ? '|' : ':';
            if (i % 10 || i < next) continue;
            const auto position = std::to_string(start + i * step);
            if (position.size() > columns - i) continue;
            labels.replace(i, position.size(), position);
            next = i + position.size() + 1;
        }
        const auto margin = std::string(label + 3, ' ');
        if (next) std::cout << margin << labels.substr(0, next - 1) << '\n';
        std::cout << margin << ticks << '\n';
    }

public:
    Chart(const Waveform& input, const WaveOptions& opts)
        : trace(input), names(input.select(opts.signals)), width(opts.width.value_or(80)),
          start(opts.from.value_or(0)) {
        if (names.size() > 4'194'304 / width) {
            throw std::invalid_argument("wave view exceeds 4194304 cells, choose fewer signals or columns");
        }
        cells.resize(names.size() * width);
        for (const auto& name : names) {
            indices.push_back(input.column(name));
            label = std::max(label, name.size());
        }
    }

    void span(Time first, Time last) {
        // Width is at least two, so 2^63 ns per column suffices for the
        // entire unsigned 64-bit domain. Never form the duration end+1.
        while ((last - start) / step >= width) compress();
        const auto left = static_cast<Id>((first - start) / step);
        columns = static_cast<Id>((last - start) / step) + 1;
        for (Id i = 0; i < names.size(); ++i) {
            auto* row = cells.data() + i * width;
            const Cell value = level(trace.value(indices[i]));
            for (Id col = left; col < columns; ++col) row[col] |= value;
        }
    }

    void report(Time end, const WaveOptions& opts) const {
        if (!opts.quiet) {
            std::cout << start << ".." << end << " ns    " << step << " ns per column\n";
            ruler();
        }
        Id mixed = 0;
        for (Id i = 0; i < names.size(); ++i) {
            if (!opts.quiet) std::cout << names[i] << std::string(label + 2 - names[i].size(), ' ') << '|';
            for (Id j = 0; j < columns; ++j) {
                const char marker = display(cells[i * width + j]);
                if (marker == '*') ++mixed;
                if (!opts.quiet) std::cout.put(marker);
            }
            if (!opts.quiet) std::cout << "|\n";
        }
        if (!opts.quiet) {
            std::cout << "_ low   - high   x unknown   * mixed\n";
            if (!std::cout.flush()) throw std::runtime_error("cannot finish waveform display");
        }
        if (opts.stats) {
            std::cerr << "signals=" << names.size() << " from_ns=" << start << " until_ns=" << end
                      << " columns=" << columns << " step_ns=" << step
                      << " mixed_cells=" << mixed << '\n';
        }
    }
};
} // namespace

int wave(const std::string& path, const WaveOptions& opts) {
    Waveform trace(path);
    Chart chart(trace, opts);
    const auto end = walk(trace, nullptr, opts, [&](Time first, Time last) { chart.span(first, last); });
    chart.report(end, opts);
    return 0;
}
} // namespace ew
