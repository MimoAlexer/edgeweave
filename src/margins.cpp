#include "timing.hpp"
#include "measurement.hpp"

#include <algorithm>
#include <deque>
#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
struct Options {
    std::vector<std::string> signals;
    std::optional<std::string> vectors;
    std::optional<Time> until, max_slots;
    Time setup = 0, hold = 0;
    bool reject_x = false, allow_incomplete = false, only_failures = false;
    bool quiet = false, stats = false;
};

Options parse_flags(int count, char** args) {
    Options opts;
    bool setup = false, hold = false;
    for (int i = 0; i < count; ++i) {
        const std::string arg = args[i];
        auto value = [&]() -> std::string_view {
            if (++i == count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        if (arg == "--signals" && opts.signals.empty()) opts.signals = parse_names(value());
        else if (arg == "--vectors" && !opts.vectors) opts.vectors = value();
        else if (arg == "--until" && !opts.until) opts.until = parse_time(value());
        else if (arg == "--setup" && !setup) {
            opts.setup = parse_time(value());
            setup = true;
        } else if (arg == "--hold" && !hold) {
            opts.hold = parse_time(value());
            hold = true;
        } else if (arg == "--max-slots" && !opts.max_slots) {
            opts.max_slots = parse_time(value());
            if (!*opts.max_slots) throw std::invalid_argument("--max-slots must be positive");
        } else if (arg == "--reject-x" && !opts.reject_x) opts.reject_x = true;
        else if (arg == "--allow-incomplete" && !opts.allow_incomplete) opts.allow_incomplete = true;
        else if (arg == "--only-failures" && !opts.only_failures) opts.only_failures = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    return opts;
}

// All pins on one active clock edge share its history. For periodic
// clocks we can count the recent suffix arithmetically. Input clocks
// retain only edges that can still be inside a hold window.
struct Domain {
    ClockShape shape;
    Time count = 0, latest = 0;
    std::unique_ptr<std::deque<Time>> recent;

    explicit Domain(ClockShape source) : shape(source) {}

    Time in_window(Time now, Time hold) {
        if (!count || !hold) return 0;
        if (shape.low) {
            const Time age = now - latest;
            if (age >= hold) return 0;
            return std::min(count, 1 + shape.periods(hold - age - 1));
        }
        while (!recent->empty() && now - recent->front() >= hold) recent->pop_front();
        return recent->size();
    }

    void capture(Time now, Time hold) {
        if (latest == now) return; // register listeners share this edge
        if (!shape.low && hold) {
            if (!recent) recent = std::make_unique<std::deque<Time>>();
            (void)in_window(now, hold);
            recent->push_back(now);
        }
        latest = now;
        ++count;
    }
};

struct Gap {
    std::optional<Time> minimum;
    Time edge = 0, change = 0, failures = 0, incomplete = 0;

    void observe(Time distance, Time clock, Time transition) {
        if (!minimum || distance < *minimum) {
            minimum = distance;
            edge = clock;
            change = transition;
        }
    }

    void report() const {
        if (minimum) std::cout << ',' << *minimum << ',' << edge << ',' << change;
        else std::cout << ",,,";
        std::cout << ',' << failures << ',' << incomplete;
    }
};

struct Pin {
    Id reg, signal, role, domain, next;
    std::optional<Time> last_change;
    Time consumed = 0, unknown = 0;
    Gap setup, hold;

    Pin(Id q, Id input, Id kind, Id group, Id link)
        : reg(q), signal(input), role(kind), domain(group), next(link) {}

    void capture(Time now, Bit value, Time required) {
        if (value == Bit::x) ++unknown;
        if (last_change) {
            const Time gap = now - *last_change;
            setup.observe(gap, now, *last_change);
            if (gap < required) ++setup.failures;
        } else if (now < required) ++setup.incomplete;
    }

    // Captures since the last change and recent captures are both
    // suffixes of the same sequence. Their intersection is the shorter.
    Time unfinished(Domain& group, Time now, Time required) const {
        return std::min(group.count - consumed, group.in_window(now, required));
    }

    void transition(Time now, Domain& group, Time required) {
        if (consumed != group.count) {
            hold.observe(now - group.latest, group.latest, now);
            hold.failures += unfinished(group, now, required);
            consumed = group.count;
        }
        last_change = now;
    }
};

class Audit final : public Measurement {
    const Options& opts;
    std::vector<Id> first_pin, watch;
    std::vector<Bit> previous;
    std::vector<Pin> pins;
    std::vector<Domain> domains;
    Id registers = 0;

    void configure() {
        std::unordered_map<Id, Id> groups;
        auto add = [&](Id id) {
            const auto& n = c.nodes[id];
            if (n.kind != Kind::dff) throw std::invalid_argument("margins requires a DFF output: " + n.name);
            if (first_pin[id] != no_id) throw std::invalid_argument("overlapping register selection at " + n.name);
            ++registers;
            const auto clk = n.args[1];
            const auto [it, fresh] = groups.try_emplace(2 * clk + n.falling, domains.size());
            if (fresh) domains.emplace_back(c.clock_shape(clk));
            first_pin[id] = pins.size();
            const auto inputs = n.capture_inputs();
            for (Id role = 0; role < inputs.size(); ++role) {
                const auto sig = inputs[role];
                if (sig == no_id) continue;
                pins.emplace_back(id, sig, role, it->second, watch[sig]);
                watch[sig] = pins.size() - 1;
            }
        };
        auto append = [&](const View& view) {
            for (Id i = view.width; i > 0; --i) add(view.first + i - 1);
        };
        if (opts.signals.empty()) {
            for (const auto& view : c.signals) {
                if (c.nodes[view.first].kind == Kind::dff) append(view);
            }
        } else {
            for (const auto& name : opts.signals) append(c.resolve(selector(name)));
        }
        if (!registers) throw std::invalid_argument("no DFFs selected for margins");
    }

    void transitions(Time now, std::span<const Bit> values, std::span<const Id> touched) {
        for (Id id : touched) {
            if (id >= watch.size() || watch[id] == no_id || previous[id] == values[id]) continue;
            previous[id] = values[id];
            for (Id i = watch[id]; i != no_id; i = pins[i].next) {
                auto& pin = pins[i];
                pin.transition(now, domains[pin.domain], opts.hold);
            }
        }
    }

    void row(const Pin& pin, bool failed) const {
        static constexpr std::string_view roles[] = {"D", "EN", "RESET"};
        const auto& n = c.nodes[pin.reg];
        std::cout << n.name << ',' << c.nodes[n.args[1]].name << ','
                  << (n.falling ? "falling" : "rising") << ',' << roles[pin.role] << ','
                  << c.nodes[pin.signal].name << ',' << domains[pin.domain].count << ',' << pin.unknown;
        pin.setup.report();
        pin.hold.report();
        std::cout << (failed ? ",fail\n" : ",pass\n");
    }

public:
    Audit(const Circuit& circuit, const Options& options, const std::string& source)
        : Measurement(circuit, source), opts(options),
          first_pin(c.visible_count(), no_id), watch(c.visible_count(), no_id), previous(c.visible_count()) {
        configure();
    }

    void before_capture(Time now, std::span<const Bit> values, std::span<const Id> touched,
                        std::span<const Id> triggered) override {
        // An input drive in this slot can break an earlier hold and have
        // zero setup at this edge. Register outputs have not yet committed.
        transitions(now, values, touched);
        for (Id reg : triggered) {
            if (reg >= first_pin.size() || first_pin[reg] == no_id) continue;
            const auto first = first_pin[reg];
            domains[pins[first].domain].capture(now, opts.hold);
            for (Id i = first; i < pins.size() && pins[i].reg == reg; ++i) {
                auto& pin = pins[i];
                pin.capture(now, values[pin.signal], opts.setup);
            }
        }
    }

    void frame(Time now, std::span<const Bit> values, std::span<const Id> touched) override {
        // Rescan the full touched list. A pre-capture change can be undone
        // by the post-capture settle phase at the very same timestamp.
        if (!now) std::copy_n(values.begin(), previous.size(), previous.begin());
        else transitions(now, values, touched);
    }

    int report(Time end, const Stats& stats) {
        if (!opts.quiet) {
            std::cout << "register,clock,edge,pin,signal,samples,unknown_samples,"
                         "setup_min_ns,setup_edge_ns,setup_change_ns,setup_violations,setup_incomplete,"
                         "hold_min_ns,hold_edge_ns,hold_change_ns,hold_violations,hold_incomplete,status\n";
        }
        Time samples = 0, unknown = 0, missed = 0, setup = 0, hold = 0;
        Time failed_pins = 0, reported = 0, incomplete_setup = 0, incomplete_hold = 0;
        for (auto& pin : pins) {
            auto& group = domains[pin.domain];
            pin.hold.incomplete = pin.unfinished(group, end, opts.hold);
            const bool failed = !group.count || pin.setup.failures || pin.hold.failures ||
                (opts.reject_x && pin.unknown) ||
                (!opts.allow_incomplete && (pin.setup.incomplete || pin.hold.incomplete));
            if (failed) ++failed_pins;
            if (!group.count) ++missed;
            samples += group.count;
            unknown += pin.unknown;
            setup += pin.setup.failures;
            hold += pin.hold.failures;
            incomplete_setup += pin.setup.incomplete;
            incomplete_hold += pin.hold.incomplete;
            if (!opts.quiet && (failed || !opts.only_failures)) {
                row(pin, failed);
                ++reported;
            }
        }
        if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("could not finish margin report");
        if (opts.stats) {
            std::cerr << "registers=" << registers << " pins=" << pins.size() << " samples=" << samples
                      << " setup_violations=" << setup << " hold_violations=" << hold
                      << " setup_incomplete=" << incomplete_setup << " hold_incomplete=" << incomplete_hold
                      << " unknown_samples=" << unknown << " unsampled_pins=" << missed
                      << " failed_pins=" << failed_pins << " reported=" << reported
                      << " checks=" << stats.checks << " failures=" << stats.failures
                      << " until_ns=" << end << " slots=" << stats.slots << '\n';
        }
        if (failed_pins) {
            std::cerr << failed_pins << " of " << pins.size() << " register pins failed margin checks\n";
        }
        if (stats.failures) {
            std::cerr << stats.failures << " of " << stats.checks << " expectations failed\n";
        }
        return failed_pins || stats.failures ? 1 : 0;
    }
};
} // namespace

int margins(Circuit c, const std::string& source, int count, char** args) {
    const auto opts = parse_flags(count, args);
    if (source == "-" && opts.vectors == "-") throw std::invalid_argument("netlist and vectors cannot both use stdin");
    if (opts.vectors) load_vectors(c, c.base, *opts.vectors);
    const auto end = c.horizon(c.base, opts.until);
    Audit audit(c, opts, source);
    const auto stats = simulate(c, c.base, end, audit, opts.max_slots);
    return audit.report(end, stats);
}
} // namespace ew
