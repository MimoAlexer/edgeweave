#include "plane_ops.hpp"
#include "stepper.hpp"
#include "verification.hpp"
#include "histories.hpp"

#include <algorithm>
#include <bit>
#include <iostream>
#include <stdexcept>
#include <unordered_map>
#include <unordered_set>

namespace ew {
namespace {
enum class Goal { reach, compare, verify, histories };

struct Options {
    Goal goal = Goal::reach;
    TableOptions table;
    std::vector<std::string> patterns;
    std::optional<Time> depth, states, transitions;
    bool fixed = false, cover = false;
};

Options parse_options(int count, char** args, Goal goal = Goal::reach) {
    Options opts;
    opts.goal = goal;
    const bool comparing = goal == Goal::compare;
    bool cases = false, clocked = false;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        auto positive = [&]() {
            const auto number = parse_time(value());
            if (!number) throw std::invalid_argument(arg + " must be positive");
            return number;
        };
        if (comparing && arg == "--clocked" && !clocked) clocked = true;
        else if (goal == Goal::verify && arg == "--cover" && !opts.cover) opts.cover = true;
        else if (comparing && arg == "--replay" && !opts.table.replay) opts.table.replay = true;
        else if (comparing && arg == "--signals" && opts.table.outputs.empty()) {
            opts.table.outputs = parse_names(value());
        } else if (goal == Goal::reach && arg == "--target") {
            const auto spec = value();
            const auto equals = spec.find('=');
            if (equals == spec.npos || !equals || equals + 1 == spec.size()) {
                throw std::invalid_argument("--target needs NAME=PATTERN");
            }
            opts.table.outputs.emplace_back(spec.substr(0, equals));
            opts.patterns.emplace_back(spec.substr(equals + 1));
        } else if (arg == "--inputs" && opts.table.inputs.empty()) {
            opts.table.inputs = parse_names(value(), "--inputs");
        } else if (arg == "--fixed" && !opts.fixed) opts.fixed = true;
        else if (arg == "--depth" && !opts.depth) opts.depth = parse_time(value());
        else if (arg == "--max-states" && !opts.states) opts.states = positive();
        else if (arg == "--max-transitions" && !opts.transitions) opts.transitions = positive();
        else if (arg == "--max-cases" && !cases) {
            opts.table.max_cases = positive();
            cases = true;
        } else if (arg == "--ternary" && !opts.table.ternary) opts.table.ternary = true;
        else if (arg == "--quiet" && !opts.table.quiet) opts.table.quiet = true;
        else if (arg == "--stats" && !opts.table.stats) opts.table.stats = true;
        else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if (opts.fixed && !opts.table.inputs.empty()) throw std::invalid_argument("--fixed excludes --inputs");
    if (goal == Goal::reach && opts.patterns.empty()) throw std::invalid_argument("reach requires --target NAME=PATTERN");
    return opts;
}

Pinout select_pins(const Circuit& c, const Options& opts) {
    Pinout pins(c, opts.table);
    if (opts.fixed) {
        pins.inputs.clear();
        pins.input_bits = 0;
    }
    for (Id i = 0; i < opts.patterns.size(); ++i) {
        const auto& pattern = opts.patterns[i];
        const auto& view = pins.outputs[i];
        if (pattern.size() != view.width || pattern.find_first_not_of("01x?") != pattern.npos) {
            throw std::invalid_argument(view.name + " requires " + std::to_string(view.width) +
                                        " target digits from 0, 1, x, ?");
        }
    }
    return pins;
}

struct State {
    // Node references in an unordered_map survive rehashing. Keep a single
    // copy of each key and retain only its first (shortest) predecessor.
    const std::string* key;
    Id parent;
    Time choice, depth;
};

class Search {
    const Options& opts;
    Pinout pins;
    Stepper machine;
    std::optional<Pinout> other_pins;
    std::optional<Stepper> other;
    std::optional<Assignments> assignments;
    std::optional<Verification> checker;
    Time end;
    const Time state_limit, transition_limit;
    std::unordered_map<std::string, Id> seen;
    std::vector<State> queue;
    Time transitions = 0;
    static constexpr Id key_budget = 64 * 1024 * 1024;

    std::string state_key(unsigned lane, std::string_view history = {}) {
        auto key = machine.key(lane);
        if (other) key += other->key(lane);
        if (opts.cover) checker->append_progress(key, history, lane);
        return key;
    }

    Mask step(std::span<const Plane> inputs, Time depth, unsigned count = 0) {
        const bool high = machine.prepare(inputs, depth);
        // A count of zero means witness formatting. Do not double-count it.
        const auto violations = checker && count ? checker->inspect(machine, high, count) : Mask{0};
        machine.commit(high);
        if (other) {
            const bool right_high = other->prepare(inputs, depth);
            other->commit(right_high);
        }
        return violations;
    }

    void discover(std::string key, Id parent, Time choice, Time depth) {
        if (seen.contains(key)) return;
        if (queue.size() == state_limit) throw std::runtime_error("search incomplete: --max-states reached");
        if (queue.size() >= key_budget / key.size()) {
            throw std::runtime_error("search incomplete: state keys exceed 64 MiB");
        }
        auto pos = seen.emplace(std::move(key), queue.size()).first;
        queue.push_back({&pos->first, parent, choice, depth});
    }

    Mask matching(unsigned count) const {
        if (other) {
            Mask changed = 0;
            for (Id i = 0; i < pins.outputs.size(); ++i) {
                const auto& a = pins.outputs[i];
                const auto& b = other_pins->outputs[i];
                for (Id bit = 0; bit < a.width; ++bit) {
                    const auto left = machine.level(a.first + bit);
                    const auto right = other->level(b.first + bit);
                    changed |= (left.zero ^ right.zero) | (left.one ^ right.one);
                }
            }
            return changed & low_bits(count);
        }
        Mask result = low_bits(count);
        for (Id i = 0; i < pins.outputs.size() && result; ++i) {
            const auto& view = pins.outputs[i];
            for (Id bit = 0; bit < view.width && result; ++bit) {
                const auto plane = machine.level(view.first + view.width - 1 - bit);
                const char expected = opts.patterns[i][bit];
                if (expected == '0') result &= plane.zero;
                else if (expected == '1') result &= plane.one;
                else if (expected == 'x') result &= ~(plane.zero | plane.one);
            }
        }
        return result;
    }

    void row(Time depth) const {
        std::cout << machine.timestamp(depth);
        auto emit = [](const Stepper& source, const View& v) {
            std::cout.put(',');
            for (Id bit = v.width; bit > 0; --bit) {
                std::cout.put(digit(source.level(v.first + bit - 1).bit(0)));
            }
        };
        for (const auto& v : pins.inputs) emit(machine, v);
        for (Id i = 0; i < pins.outputs.size(); ++i) {
            emit(machine, pins.outputs[i]);
            if (other && !opts.table.replay) emit(*other, other_pins->outputs[i]);
        }
        std::cout.put('\n');
    }

    void witness(Id parent, Time choice) {
        std::vector<Time> path;
        if (parent != no_id) {
            path.push_back(choice);
            for (auto id = parent; queue[id].parent != no_id; id = queue[id].parent) {
                path.push_back(queue[id].choice);
            }
        }
        std::cout << "time_ns";
        for (const auto& v : pins.inputs) std::cout << (other || checker ? ",drive." : ",") << v.name;
        for (const auto& v : pins.outputs) {
            if (other && !opts.table.replay) std::cout << ",left." << v.name << ",right." << v.name;
            else std::cout << ",expect." << v.name;
        }
        std::cout.put('\n');
        machine.initial();
        if (other) other->initial(&machine);
        row(0);
        Time depth = 0;
        for (auto it = path.rbegin(); it != path.rend(); ++it) {
            step(assignments->batch(*it, 1), ++depth);
            row(depth);
        }
        if (!std::cout.flush()) throw std::runtime_error("cannot write witness");
    }

    int finish(std::string_view result, Time depth, Id parent = no_id, Time choice = 0) {
        const bool hit = result == "hit";
        if (hit && checker && !opts.cover) pins.outputs[0] = checker->failed_rule().anchor;
        if (hit && !opts.table.quiet) witness(parent, choice);
        if (checker) {
            result = checker->report(hit, result == "bounded", depth, machine.timestamp(depth));
        } else if (other) {
            if (hit) {
                result = "different";
                std::cerr << "outputs first differ at depth " << depth << " (" << machine.timestamp(depth)
                          << " ns)\n";
            } else if (result == "exhausted") {
                result = "equivalent";
                std::cerr << "outputs agree at all reachable active edges: paired state space exhausted\n";
            } else {
                std::cerr << "outputs agree through depth " << depth << " (bounded comparison)\n";
            }
        } else if (!hit && result == "exhausted") {
            std::cerr << "target unreachable at active edges: state space exhausted\n";
        } else if (!hit) {
            std::cerr << "target not reached through depth " << depth << " (bounded search)\n";
        }
        if (opts.table.stats) {
            std::cerr << "result=" << result << " depth=" << depth << " time_ns=" << machine.timestamp(depth)
                      << " states=" << queue.size() << " transitions=" << transitions
                      << " registers=" << (machine.register_bits() + (other ? other->register_bits() : 0))
                      << " input_bits=" << pins.input_bits;
            if (checker) checker->stats();
            std::cerr << '\n';
        }
        if (checker && !opts.cover) return hit || result == "uncovered" ? 1 : 0;
        return other ? static_cast<int>(hit) : static_cast<int>(!hit);
    }

public:
    Search(const Circuit& c, const Options& options, const Circuit* right = nullptr,
           std::string_view source = {})
        : opts(options), pins(select_pins(c, opts)), machine(c, pins.inputs, opts.goal == Goal::verify),
          state_limit(opts.states.value_or(65536)), transition_limit(opts.transitions.value_or(1'000'000)) {
        constexpr auto last = std::numeric_limits<Time>::max();
        auto until = c.until.value_or(last);
        if (opts.goal == Goal::verify) checker.emplace(c, source, opts.cover);
        if (right) {
            other_pins = select_pins(*right, opts);
            other_pins->align_to(pins);
            other.emplace(*right, other_pins->inputs);
            machine.synchronize(*other);
            other->initial(&machine);
            until = std::min(until, right->until.value_or(last));
        }
        end = std::min(opts.depth.value_or(last), machine.last_depth(until));
    }

    int run() {
        discover(state_key(0), no_id, 0, 0);
        if (!checker && matching(1)) return finish("hit", 0);
        if (!end) return finish("bounded", 0);
        assignments.emplace(pins.input_bits, opts.table);
        for (Id head = 0; head < queue.size(); ++head) {
            const auto state = queue[head]; // discover can reallocate the queue
            if (state.depth == end) return finish("bounded", end);
            const auto depth = state.depth + 1;
            const auto history = opts.cover ? std::string_view(*state.key).substr(machine.key_size())
                                            : std::string_view{};
            for (Time first = 0; first < assignments->size();) {
                if (transitions == transition_limit) {
                    throw std::runtime_error("search incomplete: --max-transitions reached");
                }
                const auto count = static_cast<unsigned>(std::min<Time>({
                    64, assignments->size() - first, transition_limit - transitions}));
                machine.restore(*state.key);
                if (other) other->restore(std::string_view(*state.key).substr(machine.key_size()));
                const auto failures = step(assignments->batch(first, count), depth, count);
                // A combinational target can change while all register bits
                // stay the same. Test every transition before deduplication.
                const auto eligible = low_bits(count) & ~(opts.cover ? failures : Mask{0});
                const auto hits = opts.cover ? checker->complete(history, eligible)
                                             : (checker ? failures : matching(count));
                if (hits) {
                    const auto lane = static_cast<unsigned>(std::countr_zero(hits));
                    transitions += lane + 1;
                    return finish("hit", depth, head, first + lane);
                }
                transitions += count;
                for (unsigned lane = 0; lane < count; ++lane) {
                    if (eligible & (Mask{1} << lane)) {
                        discover(state_key(lane, history), head, first + lane, depth);
                    }
                }
                first += count;
            }
        }
        return finish("exhausted", queue.back().depth + 1);
    }
};
} // namespace

int reach(const Circuit& circuit, int count, char** args) {
    const auto opts = parse_options(count, args);
    return Search(circuit, opts).run();
}

int histories(const Circuit& circuit, int count, char** args) {
    auto opts = parse_options(count, args, Goal::histories);
    if (!opts.depth) throw std::invalid_argument("histories requires --depth N");
    if (circuit.samples.empty()) throw std::invalid_argument("histories requires a sampled or sample_known rule");
    opts.table.outputs.push_back(circuit.samples.front().anchor.name);
    return count_histories(circuit, select_pins(circuit, opts), opts.table, *opts.depth,
                           opts.states.value_or(65536), opts.transitions.value_or(1'000'000));
}

int verify(const Circuit& circuit, std::string_view source, int count, char** args) {
    auto opts = parse_options(count, args, Goal::verify);
    if (circuit.samples.empty()) throw std::invalid_argument("verify requires a sampled or sample_known rule");
    // Replays need an action column even if the inputs are fixed. For a
    // passing sequence include each anchor word once in source order.
    if (opts.cover) {
        std::unordered_set<std::string> anchors;
        for (const auto& rule : circuit.samples) {
            const auto name = selector(rule.anchor.name).base;
            if (anchors.insert(name).second) opts.table.outputs.push_back(name);
        }
    } else {
        // At a violation use the actual failing register instead of the first.
        opts.table.outputs.push_back(circuit.samples.front().anchor.name);
    }
    return Search(circuit, opts, nullptr, source).run();
}

int clocked_equiv(const Circuit& left, const Circuit& right, int count, char** args) {
    const auto opts = parse_options(count, args, Goal::compare);
    return Search(left, opts, &right).run();
}
} // namespace ew
