#include "observe.hpp"
#include "csv.hpp"

#include <fstream>
#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
void read_header(const Circuit& c, const Row& row, ObservationSeries& data) {
    if (row.size() < 2 || row[0] != "time_ns") {
        throw std::invalid_argument("expected time_ns and expect.NAME columns");
    }
    std::vector<bool> selected(c.visible_count());
    for (Id i = 1; i < row.size(); ++i) {
        if (!row[i].starts_with("expect.")) throw std::invalid_argument("expected expect.NAME column");
        const auto view = c.resolve(selector(row[i].substr(7)));
        data.probes.push_back(view);
        for (Id j = view.width; j; --j) {
            const Id bit = view.first + j - 1;
            if (selected[bit]) throw std::invalid_argument("overlapping observation " + view.name);
            selected[bit] = true;
            data.bits.push_back(bit);
        }
    }
}

void read_sample(const Row& row, Id line, Time end, ObservationSeries& data) {
    if (row.size() != data.probes.size() + 1) throw std::invalid_argument("wrong number of observation fields");
    const Time now = parse_time(row[0]);
    if (now > end) throw std::invalid_argument("observation beyond simulation horizon");
    if (!data.samples.empty() && now <= data.samples.back().time) {
        throw std::invalid_argument("observation times must increase strictly");
    }
    if (data.samples.size() == 1'000'000 || data.bits.size() > max_observation_bits - data.expected.size()) {
        throw std::invalid_argument("observation series exceeds 1000000 rows or 16777216 bits");
    }
    data.samples.push_back({now, line});
    for (Id i = 0; i < data.probes.size(); ++i) {
        if (row[i+1].size() != data.probes[i].width) {
            throw std::invalid_argument("wrong observation width for " + data.probes[i].name);
        }
        for (Id bit = 0; bit < data.probes[i].width; ++bit) {
            data.expected.push_back(parse_bit(row[i+1].substr(bit, 1)));
        }
    }
}

class Audit final : public Observer {
    const Circuit& c;
    Observer& out;
    const ObservationSeries& series;
    ObservationStats& totals;
    std::vector<Id> lanes;
    std::vector<Bit> held;
    Id next = 0;

    void drain(Time end, bool inclusive) {
        while (next < series.samples.size()) {
            const auto& sample = series.samples[next];
            if (sample.time > end || (!inclusive && sample.time == end)) break;
            for (Id i = 0; i < held.size(); ++i) {
                const Bit expected = series.expected[next * held.size() + i];
                const Bit actual = held[i];
                ++totals.checks;
                if (expected == actual) continue;
                ++totals.failures;
                if (expected != Bit::x && actual != Bit::x) {
                    ++totals.opposites;
                    if (!totals.first_opposite) totals.first_opposite = sample.time;
                }
                if (totals.failures <= 10) {
                    std::cerr << series.path << ":line " << sample.line << ": observation at "
                              << sample.time << " ns on " << c.nodes[series.bits[i]].name
                              << " expected " << digit(expected) << ", got " << digit(actual) << '\n';
                }
            }
            ++next;
        }
    }

public:
    Audit(const Circuit& circuit, Observer& trace, const ObservationSeries& plan, ObservationStats& stats)
        : c(circuit), out(trace), series(plan), totals(stats), lanes(c.visible_count(), no_id),
          held(plan.bits.size()) {
        for (Id i = 0; i < series.bits.size(); ++i) lanes[series.bits[i]] = i;
    }

    void frame(Time time, std::span<const Bit> values, std::span<const Id> touched) override {
        drain(time, false);
        if (time == 0) {
            for (Id i = 0; i < held.size(); ++i) held[i] = values[series.bits[i]];
        } else {
            for (Id id : touched) {
                if (id < lanes.size() && lanes[id] != no_id) held[lanes[id]] = values[id];
            }
        }
        drain(time, true);
        out.frame(time, values, touched);
    }
    void finish(Time end) { drain(end, true); }
    void before_capture(Time t, std::span<const Bit> values, std::span<const Id> touched,
                        std::span<const Id> captures) override {
        out.before_capture(t, values, touched, captures);
    }
    void mismatch(const Point& p, Bit value) override { out.mismatch(p, value); }
    void failed_window(const Window& w, Time t, std::span<const Bit> values) override {
        out.failed_window(w, t, values);
    }
    void failed_sample(const SampleRule& r, Time t, std::span<const Bit> v, SampleFailure why) override {
        out.failed_sample(r, t, v, why);
    }
    void failed_response(const Response& r, Time t, std::optional<Time> trigger) override {
        out.failed_response(r, t, trigger);
    }
};
} // namespace

ObservationSeries read_observations(const Circuit& c, const std::string& path, Time end) {
    ObservationSeries series;
    series.path = path;
    std::ifstream in;
    if (path != "-") {
        in.open(path);
        if (!in) throw std::runtime_error("cannot open observations '" + path + "'");
    }
    CsvReader reader(path == "-" ? std::cin : in, path);
    while (reader.next()) {
        try {
            if (series.probes.empty()) read_header(c, reader.fields(), series);
            else read_sample(reader.fields(), reader.line(), end, series);
        } catch (const std::invalid_argument& e) {
            reader.fail(e.what());
        }
    }
    if (series.probes.empty()) throw std::invalid_argument(path + ": missing observation header");
    return series;
}

Stats simulate_observed(const Circuit& c, const Stimulus& events, Time end, Observer& trace,
                        std::optional<Time> max_slots, const ObservationSeries& series,
                        ObservationStats& totals) {
    Audit watcher(c, trace, series, totals);
    auto stats = simulate(c, events, end, watcher, max_slots);
    watcher.finish(end);
    stats.checks += totals.checks;
    stats.failures += totals.failures;
    return stats;
}
} // namespace ew
