#include "waveform.hpp"

#include <algorithm>
#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
std::istream& open_trace(std::ifstream& f, const std::string& path) {
    if (path == "-") return std::cin;
    f.open(path);
    if (!f) throw std::runtime_error("cannot open trace '" + path + "'");
    return f;
}

} // namespace

WaveOptions wave_options(int count, char** options, WaveCommand command) {
    WaveOptions opts;
    for (int i = 0; i < count; ++i) {
        const std::string arg = options[i];
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::runtime_error("missing value for " + arg);
            return options[i];
        };
        if (arg == "--signals" && opts.signals.empty()) opts.signals = parse_names(value());
        else if (arg == "--from" && !opts.from) opts.from = parse_time(value());
        else if (arg == "--until" && !opts.until) opts.until = parse_time(value());
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (command == WaveCommand::wave && arg == "--width" && !opts.width) {
            const auto size = parse_time(value());
            if (size < 2 || size > 512) throw std::invalid_argument("--width must be in 2..512");
            opts.width = static_cast<Id>(size);
        } else if (command == WaveCommand::sample && arg == "--every" && !opts.every) {
            opts.every = parse_time(value());
            if (!*opts.every) throw std::invalid_argument("--every must be positive");
        } else if (command == WaveCommand::sample && arg == "--max-rows" && !opts.max_rows) {
            opts.max_rows = parse_time(value());
            if (!*opts.max_rows) throw std::invalid_argument("--max-rows must be positive");
        } else if (command == WaveCommand::sample && arg == "--clock" && !opts.clock) {
            opts.clock = value();
        } else if (command == WaveCommand::sample && arg == "--when" && !opts.when) {
            opts.when = value();
        } else if (command == WaveCommand::sample && arg == "--edge" && !opts.edge) {
            const auto edge = value();
            if (edge == "rising") opts.edge = Edge::rising;
            else if (edge == "falling") opts.edge = Edge::falling;
            else if (edge == "change") opts.edge = Edge::change;
            else throw std::invalid_argument("--edge must be rising, falling or change");
        } else if (command == WaveCommand::sample && arg == "--before" && !opts.before) {
            opts.before = true;
        } else if (command == WaveCommand::sample && arg == "--relative" && !opts.relative) {
            opts.relative = true;
        } else if (command == WaveCommand::activity && arg == "--reject-x" && !opts.reject_x) {
            opts.reject_x = true;
        } else if (command == WaveCommand::activity && arg == "--min-pulse" && !opts.min_pulse) {
            opts.min_pulse = parse_time(value());
            if (!*opts.min_pulse) throw std::runtime_error("--min-pulse must be positive");
        } else throw std::runtime_error("unknown or duplicate argument '" + arg + "'");
    }
    if (opts.until && opts.from.value_or(0) > *opts.until) {
        throw std::runtime_error("--from must not exceed --until");
    }
    if (opts.clock && opts.every) throw std::invalid_argument("choose either --clock or --every");
    if (!opts.clock && (opts.before || opts.edge)) {
        throw std::invalid_argument("--before and --edge require --clock");
    }
    return opts;
}

[[noreturn]] void Waveform::fail(const std::string& reason) const {
    if (vcd) vcd->fail(reason);
    csv->fail(reason);
}

Waveform::Waveform(const std::string& path) {
    auto& stream = open_trace(file, path);
    if (stream.peek() == 0xef) {
        stream.get();
        if (stream.get() != 0xbb || stream.get() != 0xbf) {
            throw std::invalid_argument(path + ": malformed trace prefix");
        }
    }
    Id skipped = 0;
    for (;;) {
        const auto ch = stream.peek();
        if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n') break;
        if (stream.get() == '\n') ++skipped;
    }
    std::vector<Selector> columns;
    if (stream.peek() == '$') {
        vcd.emplace(stream, path, skipped);
        columns = vcd->columns();
    } else {
        csv.emplace(stream, path, skipped);
        if (!csv->next()) fail("empty trace");
        const auto& fields = csv->fields();
        if (fields.size() < 2 || fields[0] != "time_ns") {
            fail("expected time_ns followed by signal names");
        }
        for (std::size_t i = 1; i < fields.size(); ++i) {
            try {
                columns.push_back(selector(fields[i]));
            } catch (const std::invalid_argument& error) {
                fail(error.what());
            }
        }
    }
    for (const auto& column : columns) {
        if ((column.width && ids.contains(column.base)) ||
            (!column.width && groups.contains(column.base))) {
            fail("cannot mix scalar and indexed columns for '" + column.base + "'");
        }
        auto width = std::max<std::size_t>(column.width, 1);
        widths.push_back(width);
        for (Id pos = 0; pos < width; ++pos) {
            const Id bit = width - pos - 1;
            const auto lane = column.lane(bit);
            if (!ids.emplace(lane, names.size()).second) {
                fail("duplicate trace lane '" + lane + "'");
            }
            if (column.width) groups[column.base].emplace_back(column.low + bit, names.size());
            names.push_back(lane);
        }
    }
    for (auto& group : groups) {
        std::sort(group.second.begin(), group.second.end(), std::greater<>());
    }
    layout = std::move(columns);
    current.resize(names.size(), Bit::x);
    upcoming.resize(names.size());
    read_row({});
    if (!pending || *pending != 0) fail("trace must start with a row at 0 ns");
    advance(0);
}

std::vector<std::string> Waveform::select(const std::vector<std::string>& requested) const {
    if (requested.empty()) return names;
    const auto picked = project(requested);
    std::vector<std::string> result;
    result.reserve(picked.lanes.size());
    for (const auto id : picked.lanes) result.push_back(names[id]);
    return result;
}

Projection Waveform::project(const std::vector<std::string>& requested) const {
    Projection result;
    std::vector<bool> seen(names.size());
    auto add = [&](const Selector& s) {
        const Id width = s.width ? s.width : 1;
        result.fields.push_back({s.label(), result.lanes.size(), width});
        for (Id i = width; i > 0; --i) {
            const auto id = column(s.lane(i - 1));
            if (seen[id]) throw std::invalid_argument("overlapping --signals selection '" + names[id] + "'");
            result.lanes.push_back(id);
            seen[id] = true;
        }
    };
    if (requested.empty()) {
        for (const auto& field : layout) add(field);
    } else {
        for (const auto& field : requested) {
            const auto ref = selector(field);
            const auto group = groups.find(ref.base);
            if (ref.width || group == groups.end()) {
                add(ref);
                continue;
            }
            // Repack adjacent lanes without inventing values for gaps.
            const auto& bits = group->second;
            for (Id i = 0; i < bits.size();) {
                Id j = i + 1;
                while (j < bits.size() && bits[j - 1].first == bits[j].first + 1) ++j;
                add({ref.base, bits[j - 1].first, j - i});
                i = j;
            }
        }
    }
    return result;
}

Id Waveform::column(const std::string& name) const {
    auto it = ids.find(name);
    if (it == ids.end()) throw std::runtime_error("missing trace column '" + name + "'");
    return it->second;
}

void Waveform::read_row(std::optional<Time> previous) {
    if (vcd) {
        upcoming = current;
        pending = vcd->next(upcoming);
        return;
    }
    auto& reader = *csv;
    pending.reset();
    if (!reader.next()) return;
    const auto& fields = reader.fields();
    if (fields.size() != widths.size() + 1) reader.fail("wrong trace row width");
    try {
        pending = parse_time(fields.front());
        if (previous && *pending <= *previous) reader.fail("trace times must strictly increase");
        Id lane = 0;
        for (Id i = 0; i < widths.size(); ++i) {
            const auto value = fields[i + 1];
            if (value.size() != widths[i]) {
                reader.fail("expected " + std::to_string(widths[i]) +
                            " bits in trace column " + std::to_string(i + 2));
            }
            for (Id bit = 0; bit < widths[i]; ++bit) upcoming[lane++] = parse_bit(value.substr(bit, 1));
        }
    } catch (const std::invalid_argument& e) {
        reader.fail(e.what());
    }
}

void Waveform::advance(Time time) {
    if (pending == time) {
        current.swap(upcoming);
        read_row(time);
    }
}

Time walk(Waveform& a, Waveform* b, const WaveOptions& opts, const Visitor& visit) {
    Time t = 0;
    const auto start = opts.from.value_or(0);
    while (true) {
        auto next = a.next_time();
        if (b && b->next_time() && (!next || *b->next_time() < *next)) next = b->next_time();
        // Subtract only from a strictly positive next timestamp. There is no
        // need to add one to a possibly maximal user-supplied end time.
        const auto first = std::max(t, start);
        auto last = next ? *next - 1 : opts.until.value_or(t);
        if (opts.until) last = std::min(last, *opts.until);
        if (first <= last) visit(first, last);
        if (!next) break;
        t = *next;
        a.advance(t);
        if (b) b->advance(t);
    }
    const auto end = opts.until.value_or(t);
    if (start > end) throw std::runtime_error("--from exceeds the last trace timestamp");
    return end;
}
} // namespace ew
