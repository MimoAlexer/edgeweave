#include "waveform.hpp"

#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
class Sampler {
    Waveform& trace;
    const WaveOptions& opts;
    Projection projection;
    std::vector<Bit> current, prior;
    const Time start, limit;
    Id clock = no_id, condition = no_id;
    Bit previous_clock = Bit::x;
    bool prior_enabled = false;
    Time rows = 0;

    Id scalar(const std::string& name, const std::string& option) const {
        const auto selected = trace.select({name});
        if (selected.size() != 1) throw std::invalid_argument(option + " needs a single bit");
        return trace.column(selected.front());
    }

    void read(std::vector<Bit>& values) const {
        for (Id i = 0; i < values.size(); ++i) values[i] = trace.value(projection.lanes[i]);
    }

    [[noreturn]] void exceeded() const {
        throw std::runtime_error("sample exceeds --max-rows " + std::to_string(limit));
    }

    void emit(Time time, const std::vector<Bit>& sample) {
        if (rows == limit) exceeded();
        ++rows;
        if (opts.quiet) return;
        std::cout << (opts.relative ? time - start : time);
        for (const auto& field : projection.fields) {
            std::cout.put(',');
            for (Id bit = 0; bit < field.width; ++bit) {
                std::cout.put(digit(sample[field.first + bit]));
            }
        }
        std::cout.put('\n');
        if (!std::cout) throw std::runtime_error("cannot write sampled CSV");
    }

    void grid(Time first, Time last) {
        const auto period = *opts.every;
        const auto remainder = (first - start) % period;
        const auto offset = remainder ? period - remainder : 0;
        if (offset > last - first) return;
        const auto first_sample = first + offset;
        // Check before adding one since a full time domain has 2^64 samples.
        const auto extra = (last - first_sample) / period;
        if (extra >= limit - rows) exceeded();
        if (opts.quiet) {
            rows += extra + 1;
            return;
        }
        read(current);
        for (Time i = 0; i <= extra; ++i) emit(first_sample + period * i, current);
    }

    void edge(Time time, bool enabled) {
        const auto level = trace.value(clock);
        const bool match = triggered(opts.edge.value_or(Edge::rising), previous_clock, level);
        if (time && time >= start && match) {
            if (opts.before) {
                if (prior_enabled) emit(time, prior);
            } else if (enabled) {
                read(current);
                emit(time, current);
            }
        }
        previous_clock = level;
        if (opts.before) {
            prior_enabled = enabled;
            if (enabled) read(prior);
        }
    }

public:
    Sampler(Waveform& input, const WaveOptions& options)
        : trace(input), opts(options), projection(input.project(opts.signals)),
          current(projection.lanes.size()), prior(current.size()),
          start(opts.from.value_or(0)), limit(opts.max_rows.value_or(1'000'000)) {
        if (opts.clock) clock = scalar(*opts.clock, "--clock");
        if (opts.when) condition = scalar(*opts.when, "--when");
    }

    void interval(Time first, Time last) {
        const bool enabled = condition == no_id || trace.value(condition) == Bit::high;
        if (clock != no_id) {
            edge(first, enabled);
        } else if (opts.every) {
            if (enabled) grid(first, last);
        } else {
            if (enabled) {
                read(current);
                if (!prior_enabled || current != prior) emit(first, current);
                prior.swap(current);
            }
            prior_enabled = enabled;
        }
    }

    void run() {
        if (!opts.quiet) {
            std::cout << "time_ns";
            for (const auto& field : projection.fields) std::cout << ',' << field.name;
            std::cout.put('\n');
        }
        // A clock edge on the left boundary must use the last level
        // before the boundary. The sparse walk skips all idle time.
        auto window = opts;
        if (clock != no_id) window.from.reset();
        const auto end = walk(trace, nullptr, window, [&](Time a, Time b) { interval(a, b); });
        if (start > end) throw std::runtime_error("--from exceeds the last trace timestamp");
        if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("cannot finish sampled CSV");
        if (opts.stats) {
            std::cerr << "fields=" << projection.fields.size() << " bits=" << projection.lanes.size()
                      << " from_ns=" << start << " until_ns=" << end << " rows=" << rows << '\n';
        }
    }
};
} // namespace

int sample(const std::string& path, const WaveOptions& opts) {
    Waveform trace(path);
    Sampler(trace, opts).run();
    return 0;
}
} // namespace ew
