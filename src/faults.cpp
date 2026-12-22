#include "plane_ops.hpp"
#include "fault_patterns.hpp"
#include "minimum.hpp"

#include <algorithm>
#include <bit>
#include <iostream>
#include <queue>
#include <stdexcept>

namespace ew {
namespace {
using Count = std::uint64_t;

struct Options {
    TableOptions table;
    std::vector<std::string> sites;
    std::optional<std::string> vectors;
    Count max_work = 200'000'000;
    bool compact = false, minimum = false, missed = false, fail = false;
    bool selecting() const { return compact || minimum; }
};

Options parse_options(int count, char** args) {
    Options opts;
    std::vector<char*> rest;
    bool budget = false;
    for (int i = 0; i < count; ++i) {
        const std::string arg = args[i];
        auto value = [&]() -> std::string_view {
            if (++i >= count) throw std::invalid_argument("missing value for " + arg);
            return args[i];
        };
        if (arg == "--sites" && opts.sites.empty()) opts.sites = parse_names(value(), arg);
        else if (arg == "--vectors" && !opts.vectors) opts.vectors = value();
        else if (arg == "--compact" && !opts.compact) opts.compact = true;
        else if (arg == "--minimum" && !opts.minimum) opts.minimum = true;
        else if (arg == "--only-undetected" && !opts.missed) opts.missed = true;
        else if (arg == "--fail-on-undetected" && !opts.fail) opts.fail = true;
        else if (arg == "--max-work" && !budget) {
            budget = true;
            opts.max_work = parse_time(value());
            if (!opts.max_work) throw std::invalid_argument("--max-work must be positive");
        } else rest.push_back(args[i]);
    }
    opts.table = table_options(static_cast<int>(rest.size()), rest.data());
    if ((opts.selecting() && opts.missed) || (opts.compact && opts.minimum)) {
        throw std::invalid_argument("choose --compact, --minimum or --only-undetected");
    }
    return opts;
}

std::vector<Id> select_sites(const Circuit& c, const Options& opts) {
    std::vector<Id> sites;
    std::vector<bool> seen(c.visible_count());
    auto add = [&](const View& v) {
        for (Id bit = v.width; bit; --bit) {
            const Id id = v.first + bit - 1;
            if (seen[id]) throw std::invalid_argument("overlapping --sites at '" + c.nodes[id].name + "'");
            sites.push_back(id);
            seen[id] = true;
        }
    };
    if (!opts.sites.empty()) {
        for (const auto& name : opts.sites) add(c.resolve(selector(name)));
    } else {
        for (const auto& v : c.signals) {
            if (c.nodes[v.first].kind != Kind::constant) add(v);
        }
    }
    if (sites.empty()) throw std::invalid_argument("no nonconstant sites, select bits with --sites");
    return sites;
}

struct Summary {
    Count hits = 0, first = 0;
    void add(Count base, Mask mask) {
        if (!mask) return;
        if (!hits) first = base + static_cast<Count>(std::countr_zero(mask));
        hits += static_cast<Count>(std::popcount(mask));
    }
};

// Read the good table unless a single-site perturbation reached this net.
// The rank heap evaluates reconvergent gates only after all changed parents.
class Injection {
    struct State {
        bool live = false, observed = false, queued = false, changed = false;
    };
    struct Later {
        const Circuit& c;
        bool operator()(Id a, Id b) const { return c.nodes[a].rank > c.nodes[b].rank; }
    };
    const Circuit& c;
    const Table& table;
    const FaultPatterns& cases;
    CoverBudget& work;
    std::vector<State> state;
    std::vector<Plane> shadow;
    std::vector<Id> touched;
    std::priority_queue<Id, std::vector<Id>, Later> queue;
    Mask flipped = 0;

    void change(Id id, Plane next) {
        const auto good = table.level(id);
        if (good.zero == next.zero && good.one == next.one) return;
        shadow[id] = next;
        state[id].changed = true;
        touched.push_back(id);
        if (state[id].observed) {
            flipped |= cases.observations(id) & ((good.zero & next.one) | (good.one & next.zero));
        }
        work.spend(c.fanout[id].size());
        for (const auto load : c.fanout[id]) {
            if (!state[load].live || state[load].queued) continue;
            state[load].queued = true;
            queue.push(load);
        }
    }

public:
    Count injections = 0, evaluations = 0;

    Injection(const Circuit& circuit, const Table& good, const FaultPatterns& patterns, CoverBudget& budget)
        : c(circuit), table(good), cases(patterns), work(budget), state(c.nodes.size()), shadow(c.nodes.size()),
          queue(Later{c}) {
        for (const auto& view : cases.pins.outputs) {
            for (Id id = view.first; id < view.first + view.width; ++id) {
                state[id].live = state[id].observed = true;
            }
        }
        // The baseline table also evaluates validation-only outputs.
        // Faults propagate only through ancestors of actual observations.
        const auto gates = table.gates();
        for (auto it = gates.rbegin(); it != gates.rend(); ++it) {
            if (!state[*it].live) continue;
            const auto& gate = c.nodes[*it];
            for (unsigned pin = 0; pin < gate.arity; ++pin) state[gate.args[pin]].live = true;
        }
    }

    Plane operator[](Id id) const { return state[id].changed ? shadow[id] : table.level(id); }

    // Invert each known site bit once. A lane high in the good circuit
    // tests stuck-at-0, a low lane tests stuck-at-1. Refining a good x
    // cannot reverse a known output of these monotone three-valued gates.
    std::array<Mask, 2> detect(Id id, Mask valid) {
        const auto site = table.level(id);
        if (!state[id].live || !((site.zero | site.one) & valid)) return {};
        ++injections;
        flipped = 0;
        change(id, inverse(site));
        while (!queue.empty()) {
            const auto gate = queue.top();
            queue.pop();
            state[gate].queued = false;
            ++evaluations;
            change(gate, evaluate_gate(c.nodes[gate], *this));
        }
        for (const auto dirty : touched) state[dirty].changed = false;
        touched.clear();
        return {flipped & valid & site.one, flipped & valid & site.zero};
    }
};

// Suite selection needs the complete detection sets. Each matrix row
// contains a fault's detecting assignments as consecutive 64-bit masks.
class Cover {
    CoverBudget& work;
    Id faults, words;
    std::vector<Mask> matrix;
    std::vector<std::uint32_t> score, multiplicity;

    bool hit(Id fault, Id test) const {
        return (matrix[fault * words + test / 64] >> (test % 64)) & 1;
    }

    template<class F>
    void visit(Id word, Mask bits, F action) {
        work.spend(static_cast<Count>(std::popcount(bits)));
        for (; bits; bits &= bits - 1) {
            action(score[word * 64 + static_cast<Id>(std::countr_zero(bits))]);
        }
    }

public:
    Cover(Count cases, Id n, CoverBudget& budget) : work(budget), faults(n) {
        constexpr Id bytes = 128 * 1024 * 1024;
        constexpr auto message = "compact fault matrix and scores exceed 128 MiB";
        if (cases > bytes / sizeof(std::uint32_t)) throw std::invalid_argument(message);
        words = static_cast<Id>((cases - 1) / 64 + 1);
        const auto total = (cases + faults) * sizeof(std::uint32_t);
        if (total > bytes || words > (bytes - total) / faults / sizeof(Mask)) {
            throw std::invalid_argument(message);
        }
        matrix.resize(faults * words);
        score.resize(static_cast<Id>(cases));
        multiplicity.resize(faults);
    }

    void add(Id fault, Count first, Mask hits) {
        const auto word = static_cast<Id>(first / 64);
        matrix[fault * words + word] = hits;
        visit(word, hits, [](auto& x) { ++x; });
    }

    std::vector<Id> select(Id remaining, MinimumStats* proof) {
        std::vector<Id> selected;
        while (remaining) {
            // A strict greater comparison gives ties to the earliest case.
            work.spend(score.size() + faults);
            const auto best = std::max_element(score.begin(), score.end());
            if (!*best) throw std::logic_error("incomplete fault cover");
            const auto test = static_cast<Id>(best - score.begin());
            selected.push_back(test);
            for (Id f = 0; f < faults; ++f) {
                if (!hit(f, test) || ++multiplicity[f] > 1) continue;
                --remaining;
                work.spend(words);
                for (Id i = 0; i < words; ++i) {
                    visit(i, matrix[f * words + i], [](auto& x) { --x; });
                }
            }
        }
        // Later picks can make an earlier pick redundant. Delete in
        // reverse selection order, keeping a private witness for every row.
        std::vector<Id> result;
        for (auto it = selected.rbegin(); it != selected.rend(); ++it) {
            work.spend(faults);
            bool necessary = false;
            for (Id f = 0; f < faults; ++f) {
                if (multiplicity[f] == 1 && hit(f, *it)) {
                    necessary = true;
                    break;
                }
            }
            if (necessary) result.push_back(*it);
            else {
                work.spend(faults);
                for (Id f = 0; f < faults; ++f) {
                    if (hit(f, *it)) --multiplicity[f];
                }
            }
        }
        std::sort(result.begin(), result.end());
        if (proof) return minimum_cover(matrix, score, std::move(result), work, *proof);
        return result;
    }
};

void report(const Circuit& c, const FaultPatterns& cases, std::span<const Id> sites,
            std::span<const Summary> counts, bool missed) {
    std::cout << (cases.timed() ? "site,stuck_at,detecting_times,first_time_ns\n"
                               : "site,stuck_at,detecting_cases,first_case\n");
    for (Id f = 0; f < counts.size(); ++f) {
        const auto& result = counts[f];
        if (missed && result.hits) continue;
        std::cout << c.nodes[sites[f / 2]].name << ',' << (f % 2) << ',' << result.hits << ',';
        if (result.hits) std::cout << cases.label(result.first);
        std::cout.put('\n');
    }
}

void vectors(FaultPatterns& cases, Table& table, std::span<const Id> rows) {
    const auto& pins = cases.pins;
    cases.rewind();
    std::cout << "time_ns";
    for (const auto& v : pins.inputs) std::cout << ",drive." << v.name;
    for (const auto& v : cases.replay_outputs()) std::cout << ",expect." << v.name;
    std::cout.put('\n');
    for (auto test : rows) {
        table.evaluate(cases.batch(test, 1));
        std::cout << cases.label(test);
        for (const auto& v : pins.inputs) table.print(v, 0);
        for (const auto& v : cases.replay_outputs()) {
            if (cases.observations(v.first) & 1) table.print(v, 0);
            else std::cout.put(',');
        }
        std::cout.put('\n');
    }
}
} // namespace

int faults(const Circuit& c, std::string_view source, int count, char** args) {
    const auto opts = parse_options(count, args);
    if (source == "-" && opts.vectors == "-") throw std::invalid_argument("only one input may use stdin");
    if ((opts.selecting() || opts.vectors) && c.has_stimulus()) {
        throw std::invalid_argument("use a design without timed drives or checks for --compact, --minimum or --vectors");
    }
    FaultPatterns cases(c, opts.table, opts.vectors);
    const auto& pins = cases.pins;
    Table table(c, cases.evaluation_pins());
    const auto sites = select_sites(c, opts);
    std::vector<Summary> counts(2 * sites.size());
    CoverBudget work{opts.max_work};
    work.spend(cases.event_work());
    Injection engine(c, table, cases, work);
    std::optional<Cover> cover;
    if (opts.selecting()) cover.emplace(cases.size(), counts.size(), work);
    for (Count first = 0; first < cases.size();) {
        const auto width = static_cast<unsigned>(std::min<Count>(64, cases.size() - first));
        work.spend(pins.input_bits + table.gate_count() + sites.size());
        table.evaluate(cases.batch(first, width));
        if (!cases.valid(table, first, width)) return 1;
        for (Id i = 0; i < sites.size(); ++i) {
            const auto hits = engine.detect(sites[i], low_bits(width));
            for (Id level = 0; level < 2; ++level) {
                const Id f = i * 2 + level;
                counts[f].add(first, hits[level]);
                if (cover) cover->add(f, first, hits[level]);
            }
        }
        first += width;
    }

    const auto detected = static_cast<Id>(std::count_if(counts.begin(), counts.end(),
                                                       [](const auto& r) { return r.hits != 0; }));
    const auto missed = counts.size() - detected;
    std::vector<Id> rows;
    MinimumStats proof;
    if (cover) {
        rows = cover->select(detected, opts.minimum ? &proof : nullptr);
        work.spend(cases.event_work());
        for (auto test : rows) {
            if (c.until && cases.label(test) > *c.until) {
                throw std::invalid_argument("compact assignment exceeds design horizon, remove until");
            }
            work.spend(pins.input_bits + table.gate_count() + pins.output_bits);
        }
    }
    if (!opts.table.quiet) {
        if (cover) vectors(cases, table, rows);
        else report(c, cases, sites, counts, opts.missed);
        if (!std::cout.flush()) throw std::runtime_error("cannot write fault analysis");
    }
    if (opts.table.stats) {
        std::cerr << "cases=" << cases.size() << " sites=" << sites.size()
                  << " faults=" << counts.size() << " detected=" << detected << " undetected=" << missed
                  << " injections=" << engine.injections << " gate_evals=" << engine.evaluations
                  << " work=" << work.used;
        if (cover) std::cerr << " replay_cases=" << rows.size();
        if (opts.minimum) {
            std::cerr << " constraints=" << proof.constraints << " initial_bound=" << proof.lower_bound
                      << " branches=" << proof.branches << " minimum_tests=" << rows.size();
        }
        std::cerr.put('\n');
    }
    if (cover && !detected) std::cerr << "no detectable faults, compact suite is empty\n";
    if (opts.fail && missed) {
        std::cerr << missed << " of " << counts.size() << " faults undetected\n";
        return 1;
    }
    return 0;
}
} // namespace ew
