#include "waveform.hpp"
#include "levels.hpp"

#include <stdexcept>
#include <iostream>
#include <limits>
#include <string>

namespace ew {
int activity(const std::string& source, const WaveOptions& opts) {
    Waveform trace(source);
    const auto names = trace.select(opts.signals);
    std::vector<Id> columns;
    for (const auto& name : names) columns.push_back(trace.column(name));
    std::vector<Levels> states(names.size());
    std::uint64_t violations = 0, short_pulses = 0;
    std::size_t unknown_signals = 0;
    const auto end = walk(trace, nullptr, opts, [&](Time first, Time last) {
        for (Id i = 0; i < names.size(); ++i) {
            auto& state = states[i];
            const auto value = trace.value(columns[i]);
            if (value == Bit::x && state.x.empty()) {
                ++unknown_signals;
                if (opts.reject_x && ++violations <= 20) {
                    std::cerr << names[i] << ": unknown level at " << first << " ns\n";
                }
            }
            const auto width = state.update(first, last, value, opts.min_pulse.value_or(0));
            if (width) {
                ++short_pulses;
                if (++violations <= 20) {
                    std::cerr << names[i] << ": " << width << " ns "
                              << (state.predecessor == Bit::low ? "low" : "high")
                              << " pulse at " << first - width << " ns, minimum "
                              << *opts.min_pulse << " ns\n";
                }
            }
        }
    });
    if (!opts.quiet) {
        std::cout << activity_columns << '\n';
        for (Id i = 0; i < names.size(); ++i) states[i].report(names[i]);
        if (!std::cout.flush()) throw std::runtime_error("could not write activity CSV");
    }
    if (opts.stats) {
        std::cerr << "signals=" << names.size() << " from_ns=" << opts.from.value_or(0)
                  << " until_ns=" << end << " unknown_signals=" << unknown_signals
                  << " short_pulses=" << short_pulses << " violations=" << violations << '\n';
    }
    if (violations > 20) std::cerr << violations << " violations, showing the first 20\n";
    return violations ? 1 : 0;
}
} // namespace ew
