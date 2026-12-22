#pragma once

#include "csv.hpp"
#include "model.hpp"
#include "vcd_reader.hpp"

#include <fstream>
#include <functional>
#include <unordered_map>

namespace ew {
enum class WaveCommand { compare, activity, wave, sample };

struct Projection {
    std::vector<View> fields;   // ranges in the selected lane list
    std::vector<Id> lanes;      // original trace lane IDs, MSB first
};
struct WaveOptions {
    std::vector<std::string> signals;
    std::optional<Time> from, until;
    bool quiet = false, stats = false, reject_x = false;
    std::optional<Time> min_pulse;
    std::optional<Id> width;
    std::optional<std::string> clock, when;
    std::optional<Edge> edge;
    std::optional<Time> every, max_rows;
    bool before = false, relative = false;
};
WaveOptions wave_options(int count, char** options, WaveCommand command);

// Current levels and one lookahead row per file. Even a multi-gigabyte trace
// only requires memory proportional to the number of signals and row length.
class Waveform {
    std::ifstream file;
    std::optional<CsvReader> csv;
    std::optional<VcdReader> vcd;
    [[noreturn]] void fail(const std::string& reason) const;
    std::vector<std::string> names;
    std::vector<Selector> layout;
    std::vector<std::size_t> widths;
    std::unordered_map<std::string, std::vector<std::pair<Id, Id>>> groups;
    std::unordered_map<std::string, Id> ids;
    std::vector<Bit> current, upcoming;
    std::optional<Time> pending;
    void read_row(std::optional<Time> previous);

public:
    explicit Waveform(const std::string& path);
    Id column(const std::string& name) const;
    Projection project(const std::vector<std::string>& requested) const;
    std::vector<std::string> select(const std::vector<std::string>& requested) const;
    std::optional<Time> next_time() const { return pending; }
    Bit value(Id column) const { return current[column]; }
    void advance(Time time);
};

// Call visit for each constant, nonempty time interval within the selected
// window. Bounds are inclusive. Validate all rows, even outside the window.
using Visitor = std::function<void(Time first, Time last)>;
Time walk(Waveform& a, Waveform* b, const WaveOptions& options, const Visitor& visit);
int activity(const std::string& source, const WaveOptions& options);
int wave(const std::string& source, const WaveOptions& options);
int sample(const std::string& source, const WaveOptions& options);
int compare(const std::string& expected, const std::string& actual, const WaveOptions& options);
} // namespace ew
