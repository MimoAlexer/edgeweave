#include "timing.hpp"
#include "delays.hpp"
#include "kind_name.hpp"
#include "measurement.hpp"

#include <algorithm>
#include <deque>
#include <map>
#include <numeric>
#include <stdexcept>

namespace ew {
namespace {
struct Options {
    std::optional<std::string> group, vectors;
    std::vector<std::string> signals;
    std::optional<Time> from, until, budget, top, max_slots;
    std::optional<Time> window, peak_budget, max_entries;
    bool gates = false, both = false, reject_x = false, quiet = false, stats = false;
};

Options parse_flags(int count, char** args) {
    Options options;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() -> std::string_view {
            if (++i == count || std::string_view(args[i]).starts_with("--")) {
                throw std::invalid_argument("missing value for " + arg);
            }
            return args[i];
        };
        if (arg == "--signals" && options.signals.empty()) options.signals = parse_names(value());
        else if (arg == "--vectors" && !options.vectors) options.vectors = value();
        else if (arg == "--group" && !options.group) {
            options.group = value();
            if (options.group != "kind" && options.group != "node" && options.group != "total") {
                throw std::invalid_argument("--group needs kind, node or total");
            }
        } else if (arg == "--window" && !options.window) {
            options.window = parse_time(value());
            if (!*options.window) throw std::invalid_argument("--window must be positive");
        } else if (arg == "--peak-budget" && !options.peak_budget) {
            options.peak_budget = parse_time(value());
        } else if (arg == "--max-window-entries" && !options.max_entries) {
            options.max_entries = parse_time(value());
            if (!*options.max_entries) throw std::invalid_argument("--max-window-entries must be positive");
        } else if (arg == "--top" && !options.top) {
            options.top = parse_time(value());
            if (!*options.top) throw std::invalid_argument("--top must be positive");
        } else if (arg == "--max-slots" && !options.max_slots) {
            options.max_slots = parse_time(value());
            if (!*options.max_slots) throw std::invalid_argument("--max-slots must be positive");
        } else if (arg == "--from" && !options.from) options.from = parse_time(value());
        else if (arg == "--until" && !options.until) options.until = parse_time(value());
        else if (arg == "--budget" && !options.budget) options.budget = parse_time(value());
        else if (arg == "--reject-x" && !options.reject_x) options.reject_x = true;
        else if (arg == "--both-phases" && !options.both) options.both = true;
        else if (arg == "--gates" && !options.gates) options.gates = true;
        else if (arg == "--quiet" && !options.quiet) options.quiet = true;
        else if (arg == "--stats" && !options.stats) options.stats = true;
        else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if (options.gates && !options.signals.empty()) {
        throw std::invalid_argument("use either --gates or --signals");
    }
    if ((options.peak_budget || options.max_entries) && !options.window) {
        throw std::invalid_argument("--peak-budget and --max-window-entries require --window");
    }
    return options;
}

void add(Time& count, Time increment = 1) {
    if (increment > std::numeric_limits<Time>::max() - count) {
        throw std::overflow_error("switching count exceeds 64 bits");
    }
    count += increment;
}

struct Group {
    std::string_view name;
    Time bits = 0, pins = 0, rises = 0, falls = 0, to_x = 0, from_x = 0;
    Time toggles = 0, pin_toggles = 0, unknown_bits = 0;

    void include(const Group& other) {
        add(bits, other.bits);
        add(pins, other.pins);
        add(rises, other.rises);
        add(falls, other.falls);
        add(to_x, other.to_x);
        add(from_x, other.from_x);
        add(toggles, other.toggles);
        add(pin_toggles, other.pin_toggles);
        add(unknown_bits, other.unknown_bits);
    }
};

struct Peak {
    Time current = 0, pending = 0, maximum = 0, end = 0;

    void commit(Time now, bool single_slot) {
        if (single_slot) current = 0;
        add(current, pending);
        if (current > maximum) {
            maximum = current;
            end = now;
        }
        pending = 0;
    }
};

// For a nonnegative event count the earliest maximum of (t-width, t]
// occurs at an event or the initial baseline. Skip empty intervals.
class Peaks {
    struct Entry { Time time; Id group; Time count; };
    const Time width, from, limit;
    const bool keep_history;
    std::deque<Entry> history;
    std::vector<Id> changed;
    std::vector<Peak> groups;

public:
    Peak total;
    Peaks(Id size, const Options& opts, Time end)
        : width(*opts.window), from(opts.from.value_or(0)),
          limit(opts.max_entries.value_or(4'000'000)),
          keep_history(width != 1 && width < end - from), groups(size) {
        for (auto& group : groups) group.end = from;
        total.end = from;
    }

    const Peak& operator[](Id id) const { return groups[id]; }
    Time begin(const Peak& peak) const { return peak.end - std::min(width, peak.end - from); }

    void toggle(Id group) {
        // At most two transitions per selected bit in a single slot.
        auto& pending = groups[group].pending;
        if (!pending) changed.push_back(group);
        ++pending;
    }

    void settle(Time now) {
        if (changed.empty()) return;
        while (!history.empty() && now - history.front().time >= width) {
            const auto& entry = history.front();
            groups[entry.group].current -= entry.count;
            total.current -= entry.count;
            history.pop_front();
        }
        for (Id id : changed) {
            auto& group = groups[id];
            if (keep_history) {
                if (history.size() >= limit) {
                    throw std::runtime_error("switching history exceeds --max-window-entries");
                }
                history.push_back({now, id, group.pending});
            }
            total.pending += group.pending;
            group.commit(now, width == 1);
        }
        total.commit(now, width == 1);
        changed.clear();
    }
};

class Switching final : public Measurement {
    const Options& opts;
    const Time from;
    std::vector<Id> groups;
    std::vector<Group> rows;
    std::vector<std::uint32_t> loads;
    std::vector<Bit> prior;
    std::vector<bool> unknown;
    bool started = false;
    std::optional<Peaks> peaks;

    void select() {
        // Count pin uses, including duplicated data, clock, enable and
        // reset connections. Observation and testbench logic add no pins.
        for (const Node& node : c.nodes) {
            for (unsigned pin = 0; pin < node.arity; ++pin) ++loads[node.args[pin]];
            if (node.enable != no_id) ++loads[node.enable];
            if (node.reset != no_id) ++loads[node.reset];
        }
        // A quiet node report needs only totals, even on very large graphs.
        const bool total_only = opts.group == "total" || (opts.quiet && opts.group == "node");
        if (total_only) rows.push_back({"TOTAL"});
        std::map<std::string_view, Id> kinds;
        auto assign = [&](Id id) {
            Id index = 0;
            const auto& node = c.nodes[id];
            if (!total_only && opts.group == "node") {
                index = rows.size();
                rows.push_back({node.name});
            } else if (!total_only) {
                const auto name = kind_name(node.kind);
                const auto [it, fresh] = kinds.emplace(name, rows.size());
                if (fresh) rows.push_back({name});
                index = it->second;
            }
            groups[id] = index;
            ++rows[index].bits;
            rows[index].pins += loads[id];
        };
        if (!opts.signals.empty()) {
            for (const View& view : c.probes) {
                for (Id lane = 0; lane < view.width; ++lane) assign(view.first + lane);
            }
        } else {
            for (Id id = 0; id < c.nodes.size(); ++id) {
                if (!opts.gates || is_gate(c.nodes[id].kind)) assign(id);
            }
        }
    }

    void mark_unknown(Id id) {
        if (unknown[id]) return;
        unknown[id] = true;
        ++rows[groups[id]].unknown_bits;
    }

    // A window starts with the settled value at 'from', even when no
    // simulator event occurs there or the window contains no changes.
    void start() {
        if (started) return;
        started = true;
        for (Id id = 0; id < groups.size(); ++id) {
            if (groups[id] != no_id && prior[id] == Bit::x) mark_unknown(id);
        }
    }

    void update(std::span<const Bit> values, std::span<const Id> touched) {
        start();
        for (Id id : touched) {
            if (groups[id] == no_id || prior[id] == values[id]) continue;
            auto& row = rows[groups[id]];
            if (values[id] == Bit::x) {
                add(row.to_x);
                mark_unknown(id);
            } else if (prior[id] == Bit::x) {
                add(row.from_x);
            } else {
                add(values[id] == Bit::high ? row.rises : row.falls);
                add(row.toggles);
                if (peaks) peaks->toggle(groups[id]);
                add(row.pin_toggles, loads[id]);
            }
            prior[id] = values[id];
        }
    }

public:
    Switching(const Circuit& circuit, const std::string& path, const Options& options, Time end)
        : Measurement(circuit, path), opts(options), from(opts.from.value_or(0)),
          groups(c.nodes.size(), no_id), loads(c.nodes.size()), prior(c.nodes.size()),
          unknown(c.nodes.size()) {
        select();
        if (opts.window) peaks.emplace(rows.size(), opts, end);
    }

    void before_capture(Time now, std::span<const Bit> values, std::span<const Id> touched,
                        std::span<const Id>) override {
        if (opts.both && now > from) update(values, touched);
    }

    void frame(Time now, std::span<const Bit> values, std::span<const Id> touched) override {
        if (!now) std::copy(values.begin(), values.end(), prior.begin());
        else if (now <= from) {
            for (Id id : touched) prior[id] = values[id];
        } else {
            update(values, touched);
            if (peaks) peaks->settle(now);
        }
    }

    int finish(Time end, const Stats& stats) {
        start();
        Group total{"TOTAL"};
        for (const auto& row : rows) total.include(row);
        const Id count = std::min<Time>(rows.size(), opts.top.value_or(rows.size()));
        if (!opts.quiet) {
            std::vector<Id> order(rows.size());
            std::iota(order.begin(), order.end(), Id{0});
            std::partial_sort(order.begin(), order.begin() + count, order.end(), [&](Id a, Id b) {
                if (peaks && (*peaks)[a].maximum != (*peaks)[b].maximum) {
                    return (*peaks)[a].maximum > (*peaks)[b].maximum;
                }
                if (rows[a].toggles != rows[b].toggles) return rows[a].toggles > rows[b].toggles;
                return rows[a].name < rows[b].name;
            });
            std::cout << "group,bits,pins,rises,falls,to_x,from_x,toggles,pin_toggles,unknown_bits";
            if (peaks) std::cout << ",peak_toggles,peak_start_ns,peak_end_ns";
            std::cout << '\n';
            for (Id i = 0; i < count; ++i) {
                const auto& r = rows[order[i]];
                std::cout << r.name << ',' << r.bits << ',' << r.pins << ',' << r.rises << ',' << r.falls
                          << ',' << r.to_x << ',' << r.from_x << ',' << r.toggles << ',' << r.pin_toggles
                          << ',' << r.unknown_bits;
                if (peaks) {
                    const auto& peak = (*peaks)[order[i]];
                    std::cout << ',' << peak.maximum << ',' << peaks->begin(peak) << ',' << peak.end;
                }
                std::cout << '\n';
            }
            if (!std::cout.flush()) throw std::runtime_error("could not finish switching CSV");
        }
        if (opts.stats) {
            const auto group_count = opts.group == "node" ? total.bits : rows.size();
            std::cerr << "bits=" << total.bits << " pins=" << total.pins << " groups=" << group_count
                      << " toggles=" << total.toggles << " pin_toggles=" << total.pin_toggles
                      << " to_x=" << total.to_x << " from_x=" << total.from_x
                      << " unknown_bits=" << total.unknown_bits << " slots=" << stats.slots
                      << " checks=" << stats.checks << " failures=" << stats.failures
                      << " from_ns=" << from << " until_ns=" << end;
            if (peaks) {
                std::cerr << " peak_toggles=" << peaks->total.maximum
                          << " peak_start_ns=" << peaks->begin(peaks->total)
                          << " peak_end_ns=" << peaks->total.end;
            }
            std::cerr << '\n';
        }
        const bool over = opts.budget && total.toggles > *opts.budget;
        if (over) {
            std::cerr << total.toggles << (total.toggles == 1 ? " toggle exceeds" : " toggles exceed")
                      << " budget " << *opts.budget << '\n';
        }
        const bool peak_over = opts.peak_budget && peaks->total.maximum > *opts.peak_budget;
        if (peak_over) {
            std::cerr << "peak " << peaks->total.maximum << " exceeds budget " << *opts.peak_budget
                      << " in (" << peaks->begin(peaks->total) << ", " << peaks->total.end << "] ns\n";
        }
        const bool uncertain = opts.reject_x && total.unknown_bits;
        if (uncertain) {
            std::cerr << total.unknown_bits << (total.unknown_bits == 1 ? " selected bit" : " selected bits")
                      << " reached x\n";
        }
        if (stats.failures) std::cerr << stats.failures << " of " << stats.checks << " expectations failed\n";
        return stats.failures || over || peak_over || uncertain ? 1 : 0;
    }
};
} // namespace

int switching(Circuit c, const std::string& path, int count, char** args) {
    const auto opts = parse_flags(count, args);
    if (path == "-" && opts.vectors == "-") throw std::invalid_argument("netlist and vectors cannot both use stdin");
    if (opts.vectors) load_vectors(c, c.base, *opts.vectors);
    const auto end = c.horizon(c.base, opts.until);
    if (opts.from.value_or(0) > end) throw std::invalid_argument("--from exceeds simulation end");
    select_probes(c, opts.signals);
    Switching observer(c, path, opts, end);
    const auto stats = simulate(c, c.base, end, observer, opts.max_slots);
    return observer.finish(end, stats);
}
} // namespace ew
