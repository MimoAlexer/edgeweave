#include "basins.hpp"
#include "stepper.hpp"
#include "measurement.hpp"
#include "storage.hpp"
#include <bit>
#include <utility>

#include <algorithm>
#include <iostream>
#include <stdexcept>

namespace ew {
namespace {
using State = std::uint32_t;
constexpr State unseen = std::numeric_limits<State>::max();
constexpr Time hard_limit = 1ULL << 22; // Keep packed state tables bounded.

struct Options {
    std::vector<std::string> fixed;
    std::optional<std::string> orbit, converge, upsets, replay;
    std::optional<Time> max_states, max_work, weight, max_trials, recover;
    bool details = false;
    bool states = false, cycles = false, quiet = false, stats = false;
};

Options parse_flags(int count, char** args) {
    Options opts;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() -> std::string_view {
            if (++i == count || std::string_view(args[i]).starts_with("--")) {
                throw std::invalid_argument("missing value for " + arg);
            }
            return args[i];
        };
        if (arg == "--set") opts.fixed.emplace_back(value());
        else if (arg == "--states" && !opts.states) opts.states = true;
        else if (arg == "--cycles" && !opts.cycles) opts.cycles = true;
        else if (arg == "--orbit" && !opts.orbit) opts.orbit = value();
        else if (arg == "--upsets" && !opts.upsets) opts.upsets = value();
        else if (arg == "--replay-upset" && !opts.replay) opts.replay = value();
        else if (arg == "--details" && !opts.details) opts.details = true;
        else if (arg == "--recover-within" && !opts.recover) opts.recover = parse_time(value());
        else if (arg == "--weight" && !opts.weight) opts.weight = parse_time(value());
        else if (arg == "--max-trials" && !opts.max_trials) {
            opts.max_trials = parse_time(value());
            if (!*opts.max_trials) throw std::invalid_argument("--max-trials must be positive");
        } else if (arg == "--converge" && !opts.converge) opts.converge = value();
        else if (arg == "--max-states" && !opts.max_states) {
            opts.max_states = parse_time(value());
            if (!*opts.max_states) throw std::invalid_argument("--max-states must be positive");
        } else if (arg == "--max-work" && !opts.max_work) {
            opts.max_work = parse_time(value());
            if (!*opts.max_work) throw std::invalid_argument("--max-work must be positive");
        } else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if (static_cast<unsigned>(opts.states) + opts.cycles + opts.orbit.has_value() +
            opts.upsets.has_value() + opts.replay.has_value() > 1) {
        throw std::invalid_argument("use at most one of --states, --cycles, --orbit, --upsets and --replay-upset");
    }
    if (opts.recover && !opts.upsets && !opts.replay) {
        throw std::invalid_argument("--recover-within requires --upsets or --replay-upset");
    }
    if (!opts.upsets && (opts.details || opts.weight || opts.max_trials)) {
        throw std::invalid_argument("--details, --weight and --max-trials require --upsets");
    }
    return opts;
}

using Layout = std::span<const Id>;

State decode(std::string_view bits, Id width) {
    if (bits.size() != width || bits.find_first_not_of("01") != bits.npos) {
        throw std::invalid_argument("expected a binary state of width " + std::to_string(width));
    }
    State x = 0;
    for (char bit : bits) x = (x << 1) | static_cast<State>(bit == '1');
    return x;
}

std::string encode(State state, Id width) {
    std::string bits(width, '0');
    for (Id i = width; i; --i, state >>= 1) {
        if (state & 1) bits[i - 1] = '1';
    }
    return bits;
}

struct Vertex {
    State next = 0, degree = 0, cycle = unseen, entry = 0, distance = 0, phase = 0;
};

struct Cycle {
    State anchor, period = 0, size = 0, longest = 0;
    Time total = 0;
};

// Each mask is a distinct simultaneous flip. Counts over a given mask
// fit in State. Accumulated recovery times and campaign totals need Time.
struct Outcomes {
    Time exact = 0, shifted = 0, different = 0, total = 0;
    State longest = 0;

    void record(bool same_cycle, State offset, State delay) {
        if (!same_cycle) ++different;
        else if (offset) ++shifted;
        else {
            ++exact;
            longest = std::max(longest, delay);
            total += delay;
        }
    }
};

struct Disturbance {
    State mask;
    Outcomes results;
};

Time combinations(Id width, Id weight) {
    // width <= 22, including the intermediate product.
    Time result = 1;
    for (Id i = 1; i <= weight; ++i) result = result * (width - i + 1) / i;
    return result;
}

// Recursive depth is at most 22. Visit the most significant physical
// bits first, matching the order printed in state_order.
void enumerate_masks(std::vector<Disturbance>& masks, Id remaining, Id weight, State mask = 0) {
    if (!weight) {
        masks.push_back({mask, {}});
        return;
    }
    for (Id i = remaining; i >= weight; --i) {
        enumerate_masks(masks, i-1, weight-1, mask | (State{1} << (i-1)));
    }
}

// Capture the event engine's state at whole-step boundaries, including
// stationary slots omitted by ordinary change-only waveform writers.
class SampledStorage final : public Measurement {
    const Stepper& clock;
    const Layout layout;
    const Time stride;
    Time sample_at = 0;
    const State steps;

public:
    std::vector<State> values;

    SampledStorage(const Circuit& circuit, const Stepper& machine, Layout order, State count)
        : Measurement(circuit, "upset replay"), clock(machine), layout(order),
          stride(machine.edges_per_period()), steps(count) {
        values.reserve(static_cast<Id>(steps) + 1);
    }

    void frame(Time now, std::span<const Bit> signals, std::span<const Id>) override {
        if (now < sample_at) return;
        if (now != sample_at) throw std::logic_error("missing clock boundary in event replay");
        State word = 0;
        for (Id id : layout) {
            if (signals[id] == Bit::x) throw std::logic_error("unknown event replay state");
            word = (word << 1) | static_cast<State>(signals[id] == Bit::high);
        }
        values.push_back(word);
        if (values.size() <= steps) sample_at = clock.timestamp(values.size() * stride);
    }
};

struct Effect {
    bool same;
    State offset;

    const char* name() const { return !same ? "different" : offset ? "shifted" : "exact"; }
    bool recovered(State distance, Time limit) const { return same && !offset && distance <= limit; }
};

class Graph {
    const Circuit& c;
    const Layout layout;
    const Id width;
    const unsigned edges;
    std::vector<Vertex> nodes;
    std::vector<Cycle> cycles;
    Time work = 0;
    State initial = unseen;

    std::string bits(State value) const { return encode(value, width); }

    void transitions(Stepper& machine) {
        TableOptions spec;
        spec.max_cases = nodes.size();
        Assignments states(width, spec);
        for (State base = 0; base < nodes.size(); base += 64) {
            const auto count = static_cast<unsigned>(std::min<Id>(nodes.size() - base, 64));
            machine.seed(layout, states.batch(base, count));
            for (unsigned phase = 1; phase <= edges; ++phase) {
                const bool high = machine.prepare({}, phase);
                machine.commit(high);
            }
            for (unsigned lane = 0; lane < count; ++lane) {
                auto& vertex = nodes[base + lane];
                for (Id id : layout) {
                    const auto level = machine.level(id).bit(lane);
                    if (level == Bit::x) {
                        throw std::invalid_argument("state " + bits(base + lane) + " has unknown successor bit " +
                                                    c.nodes[id].name);
                    }
                    vertex.next = (vertex.next << 1) | static_cast<State>(level == Bit::high);
                }
                ++nodes[vertex.next].degree;
            }
        }
    }

    void classify() {
        // Peel every transient vertex. In a finite functional graph the
        // remaining vertices form disjoint directed cycles.
        std::vector<State> order;
        for (State i = 0; i < nodes.size(); ++i) {
            if (!nodes[i].degree) order.push_back(i);
        }
        for (Id i = 0; i < order.size(); ++i) {
            const auto parent = nodes[order[i]].next;
            if (!--nodes[parent].degree) order.push_back(parent);
        }
        for (State i = 0; i < nodes.size(); ++i) {
            if (!nodes[i].degree || nodes[i].cycle != unseen) continue;
            // Increasing order discovers each cycle at its minimum word.
            const auto index = static_cast<State>(cycles.size());
            auto& cycle = cycles.emplace_back(Cycle{i});
            State current = i;
            do {
                auto& node = nodes[current];
                node.cycle = index;
                node.entry = current;
                node.phase = cycle.period++;
                current = node.next;
            } while (current != i);
        }
        for (auto iter = order.rbegin(); iter != order.rend(); ++iter) {
            auto& node = nodes[*iter];
            const auto& parent = nodes[node.next];
            node.cycle = parent.cycle;
            node.entry = parent.entry;
            node.distance = parent.distance + 1;
        }
        for (const auto& node : nodes) {
            auto& cycle = cycles[node.cycle];
            ++cycle.size;
            cycle.total += node.distance;
            cycle.longest = std::max(cycle.longest, node.distance);
        }
    }

    void orbit(const Stepper& machine, State state, bool quiet) const {
        const State count = nodes[state].distance + cycles[nodes[state].cycle].period;
        // Validate the closing timestamp before emitting any CSV.
        (void)machine.timestamp(static_cast<Time>(count) * edges);
        if (quiet) return;
        std::cout << "step,time_ns,state,distance,entry\n";
        for (State step = 0; step <= count; ++step) {
            const auto& node = nodes[state];
            std::cout << step << ',' << machine.timestamp(static_cast<Time>(step) * edges) << ','
                      << bits(state) << ',' << node.distance << ',' << bits(node.entry) << '\n';
            state = node.next;
        }
    }

    void list_states() const {
        std::cout << "state,next,cycle,distance,entry\n";
        for (State i = 0; i < nodes.size(); ++i) {
            const auto& node = nodes[i];
            std::cout << bits(i) << ',' << bits(node.next) << ',' << bits(cycles[node.cycle].anchor)
                      << ',' << node.distance << ',' << bits(node.entry) << '\n';
        }
    }

    void list_cycles() const {
        std::cout << "cycle,offset,state,next\n";
        for (const auto& cycle : cycles) {
            State v = cycle.anchor;
            for (State i = 0; i < cycle.period; ++i) {
                std::cout << bits(cycle.anchor) << ',' << i << ',' << bits(v) << ',' << bits(nodes[v].next) << '\n';
                v = nodes[v].next;
            }
        }
    }

    void summary() const {
        std::cout << "cycle,period,basin,max_distance,total_distance,initial_distance\n";
        for (State i = 0; i < cycles.size(); ++i) {
            const auto& cycle = cycles[i];
            std::cout << bits(cycle.anchor) << ',' << cycle.period << ',' << cycle.size << ','
                      << cycle.longest << ',' << cycle.total << ',';
            if (initial != unseen && nodes[initial].cycle == i) std::cout << nodes[initial].distance;
            std::cout << '\n';
        }
    }

    void stats() const {
        State period = 0, distance = 0, fixed = 0;
        for (const auto& cycle : cycles) {
            period = std::max(period, cycle.period);
            distance = std::max(distance, cycle.longest);
            if (cycle.period == 1) ++fixed;
        }
        std::cerr << "registers=" << width << " edges_per_step=" << edges
                  << " states=" << nodes.size() << " batches=" << (nodes.size()+63)/64
                  << " work=" << work << " cycles=" << cycles.size() << " fixed_points=" << fixed
                  << " max_period=" << period << " max_distance=" << distance << " initial=";
        for (Id id : layout) std::cerr << digit(c.nodes[id].initial);
        std::cerr << " state_order=";
        for (Id i = 0; i < layout.size(); ++i) {
            if (i) std::cerr << ',';
            std::cerr << c.nodes[layout[i]].name;
        }
        std::cerr << '\n';
    }

    std::string labels(State mask) const {
        std::string name;
        for (Id i = 0; i < width; ++i) {
            if (mask & (State{1} << (width-1-i))) {
                if (!name.empty()) name += '+';
                name += c.nodes[layout[i]].name;
            }
        }
        return name;
    }

    Effect effect(State source, State flipped) const {
        const auto& initial_word = nodes[source];
        const auto& v = nodes[flipped];
        if (v.cycle != initial_word.cycle) return {false, 0};
        const State period = cycles[v.cycle].period;
        // At first entry the undamaged copy has advanced too. Any
        // remaining lead is invariant under further fixed-input steps.
        const State clean = (initial_word.phase + v.distance) % period;
        return {true, (nodes[v.entry].phase + period - clean) % period};
    }

    std::vector<State> play(Circuit& circuit, const Stepper& machine, State start,
                            State steps, Time end) const {
        set_state(circuit, layout, bits(start));
        SampledStorage replay(circuit, machine, layout, steps);
        simulate(circuit, circuit.base, end, replay);
        if (replay.values.size() != steps + 1) throw std::logic_error("short event replay");
        State wanted = start;
        for (const auto observed : replay.values) {
            if (observed != wanted) throw std::logic_error("event replay disagrees with successor graph");
            wanted = nodes[wanted].next;
        }
        return std::move(replay.values);
    }

    bool replay_upset(State source, State flipped, const Stepper& machine,
                      Time gate_count, const Options& opts) {
        const auto& origin = nodes[source];
        if (origin.distance) throw std::invalid_argument("--replay-upset source must be on a cycle");
        const auto& damaged = nodes[flipped];
        const auto result = effect(source, flipped);
        // Close both cycles independently after the damaged path reaches
        // its entry. No least-common-multiple walk is needed.
        const auto clean_period = cycles[origin.cycle].period;
        const auto other_period = cycles[damaged.cycle].period;
        const State steps = damaged.distance + std::max(clean_period, other_period);
        const Time end = machine.timestamp(static_cast<Time>(steps) * edges);
        // Two simulations. Each period has at most two clock slots after
        // initialization, even if only one polarity captures storage.
        work += 2 * (1 + 2 * static_cast<Time>(steps)) * (2 * gate_count + width + 1);
        if (work > opts.max_work.value_or(100'000'000)) {
            throw std::invalid_argument("state enumeration and event replay exceed --max-work");
        }
        Circuit scratch = c;
        const auto clean = play(scratch, machine, source, steps, end);
        const auto disturbed = play(scratch, machine, flipped, steps, end);
        if (disturbed[damaged.distance] != damaged.entry ||
            disturbed[damaged.distance + other_period] != damaged.entry || clean[clean_period] != source) {
            throw std::logic_error("event replay did not close the expected cycles");
        }

        if (!opts.quiet) {
            std::cout << "step,time_ns,clean,disturbed,differing_bits\n";
            for (State i = 0; i <= steps; ++i) {
                std::cout << i << ',' << machine.timestamp(static_cast<Time>(i) * edges) << ','
                          << bits(clean[i]) << ',' << bits(disturbed[i]) << ','
                          << std::popcount(clean[i] ^ disturbed[i]) << '\n';
            }
        }
        if (opts.stats) {
            std::cerr << "replay_steps=" << steps << " until_ns=" << end
                      << " bits=" << labels(source ^ flipped) << " outcome=" << result.name()
                      << " distance=" << damaged.distance << " phase_offset=";
            if (result.same) std::cerr << result.offset;
            else std::cerr << "none";
            std::cerr << '\n';
        }
        if (opts.recover && !result.recovered(damaged.distance, *opts.recover)) {
            std::cerr << "replay of " << bits(source) << " and " << bits(flipped) << " is "
                      << result.name() << " after " << damaged.distance
                      << " steps, expected exact recovery within " << *opts.recover << '\n';
            return false;
        }
        return true;
    }

    bool upsets(State start, const Options& opts) {
        const auto reference = nodes[start].cycle;
        const auto& loop = cycles[reference];
        const auto weight = static_cast<Id>(opts.weight.value_or(1));
        const auto mask_count = combinations(width, weight);
        const Time trials = mask_count * loop.period;
        if (trials > opts.max_trials.value_or(1'048'576)) {
            throw std::invalid_argument("upset count " + std::to_string(trials) + " exceeds --max-trials");
        }
        work += trials;
        if (work > opts.max_work.value_or(100'000'000)) {
            throw std::invalid_argument("state enumeration and upsets exceed --max-work");
        }

        std::vector<Disturbance> masks;
        masks.reserve(mask_count);
        enumerate_masks(masks, width, weight);
        const bool details = !opts.quiet && opts.details;
        const char* header = weight == 1 ? "bit" : "bits";
        if (details) {
            std::cout << "source,phase," << header << ",flipped,cycle,entry,distance,phase_offset,outcome\n";
        }
        bool passed = true;
        Outcomes totals;
        State source = loop.anchor;
        for (State phase = 0; phase < loop.period; ++phase) {
            for (auto& event : masks) {
                const State flipped = source ^ event.mask;
                const auto& v = nodes[flipped];
                const auto change = effect(source, flipped);
                const auto [same, offset] = change;
                const auto outcome = change.name();
                event.results.record(same, offset, v.distance);
                totals.record(same, offset, v.distance);
                if (details) {
                    std::cout << bits(source) << ',' << phase << ',' << labels(event.mask) << ','
                              << bits(flipped) << ',' << bits(cycles[v.cycle].anchor) << ','
                              << bits(v.entry) << ',' << v.distance << ',';
                    if (same) std::cout << offset;
                    std::cout << ',' << outcome << '\n';
                }
                if (passed && opts.recover && !change.recovered(v.distance, *opts.recover)) {
                    passed = false;
                    std::cerr << "upset at " << bits(source) << " on " << labels(event.mask)
                              << " gives " << bits(flipped) << ": " << outcome << " after "
                              << v.distance << " steps";
                    if (!same) std::cerr << " on cycle " << bits(cycles[v.cycle].anchor);
                    if (offset) std::cerr << " with phase offset " << offset;
                    std::cerr << ", expected exact recovery within " << *opts.recover << '\n';
                }
            }
            source = nodes[source].next;
        }

        if (!opts.quiet && !opts.details) {
            std::cout << header << ",trials,exact,shifted,different,max_recovery,total_recovery\n";
            for (const auto& event : masks) {
                const auto& r = event.results;
                std::cout << labels(event.mask) << ',' << loop.period << ',' << r.exact << ','
                          << r.shifted << ',' << r.different << ',';
                if (r.exact) std::cout << r.longest;
                std::cout << ',' << r.total << '\n';
            }
        }
        if (opts.stats) {
            std::cerr << "source_cycle=" << bits(loop.anchor) << " source_period=" << loop.period
                      << " weight=" << weight << " trials=" << trials << " exact=" << totals.exact
                      << " shifted=" << totals.shifted << " different=" << totals.different
                      << " max_recovery=";
            if (totals.exact) std::cerr << totals.longest;
            else std::cerr << "none";
            std::cerr << " total_recovery=" << totals.total << '\n';
        }
        return passed;
    }

    bool converges(State target) const {
        if (cycles.size() == 1 && cycles[0].period == 1 && cycles[0].anchor == target) return true;
        for (State start = 0; start < nodes.size(); ++start) {
            const auto& node = nodes[start];
            const auto& cycle = cycles[node.cycle];
            if (cycle.period == 1 && cycle.anchor == target) continue;
            std::cerr << "state " << bits(start) << " enters cycle " << bits(cycle.anchor)
                      << " (period " << cycle.period << ") after " << node.distance
                      << " steps and does not converge to " << bits(target) << '\n';
            return false;
        }
        throw std::logic_error("inconsistent basin partition");
    }

public:
    Graph(const Circuit& circuit, Layout order, unsigned phases)
        : c(circuit), layout(order), width(order.size()), edges(phases) {}

    int run(Stepper& machine, const Options& opts) {
        const Time max_states = opts.max_states.value_or(65'536);
        Time count = 1;
        for (Id i = 0; i < width; ++i) {
            count *= 2;
            if (count > max_states) throw std::invalid_argument("state count exceeds --max-states");
            if (count > hard_limit) throw std::invalid_argument("basins supports at most 22 storage bits");
        }
        const auto gate_count = std::count_if(c.nodes.begin(), c.nodes.end(),
                                              [](const Node& n) { return is_gate(n.kind); });
        work = ((count + 63) / 64) * edges * (2 * static_cast<Time>(gate_count) + width);
        if (work > opts.max_work.value_or(100'000'000)) {
            throw std::invalid_argument("state enumeration exceeds --max-work");
        }

        std::string declared;
        for (Id id : layout) declared += digit(c.nodes[id].initial);
        if (declared.find('x') == std::string::npos) initial = decode(declared, width);
        const auto& seed = opts.upsets ? opts.upsets : opts.orbit;
        if (seed == "initial" && initial == unseen) {
            throw std::invalid_argument("unknown initial state, supply an explicit binary word");
        }
        if (opts.weight && (!*opts.weight || *opts.weight > width)) {
            throw std::invalid_argument("--weight must be between 1 and the number of storage bits");
        }
        State start = initial, target = unseen;
        if (seed && *seed != "initial") start = decode(*seed, width);
        if (opts.converge) target = decode(*opts.converge, width);
        State flipped = unseen;
        if (opts.replay) {
            const std::string_view pair(*opts.replay);
            const auto colon = pair.find(':');
            if (colon == pair.npos) throw std::invalid_argument("--replay-upset expects SOURCE:FLIPPED");
            start = decode(pair.substr(0, colon), width);
            flipped = decode(pair.substr(colon + 1), width);
            if (start == flipped) throw std::invalid_argument("--replay-upset requires two distinct words");
        }

        nodes.resize(static_cast<Id>(count));
        transitions(machine);
        classify();
        bool passed = true;
        if (opts.replay) passed = replay_upset(start, flipped, machine, static_cast<Time>(gate_count), opts);
        else if (opts.upsets) passed = upsets(start, opts);
        else if (opts.orbit) orbit(machine, start, opts.quiet);
        else if (!opts.quiet) {
            if (opts.states) list_states();
            else if (opts.cycles) list_cycles();
            else summary();
        }
        if (!opts.quiet && !std::cout.flush()) throw std::runtime_error("could not finish basin CSV");
        if (opts.stats) stats();
        if (target != unseen && !converges(target)) passed = false;
        return passed ? 0 : 1;
    }
};
} // namespace

int basins(Circuit circuit, int count, char** args) {
    const auto opts = parse_flags(count, args);
    set_inputs(circuit, opts.fixed);
    Stepper machine(circuit, {});
    const auto layout = storage_order(circuit);
    if (layout.size() != machine.register_bits()) throw std::logic_error("incomplete register layout");
    Graph graph(circuit, layout, machine.edges_per_period());
    return graph.run(machine, opts);
}
} // namespace ew
