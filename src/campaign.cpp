#include "campaign.hpp"
#include "delays.hpp"
#include "levels.hpp"
#include "measurement.hpp"
#include "storage.hpp"
#include "separation.hpp"
#include "observe.hpp"

#include <algorithm>
#include <iostream>
#include <stdexcept>
#include <unordered_set>

namespace ew {
namespace {
using campaign_detail::Budget;
using campaign_detail::Change;
using campaign_detail::Differences;
using campaign_detail::Separation;
using campaign_detail::WindowLog;

struct Range {
    Time first, last, stride = 1;
};

Range times(std::string_view spec) {
    const auto colon = spec.find(':');
    const Time first = parse_time(spec.substr(0, colon));
    if (colon == spec.npos) return {first, first};
    spec.remove_prefix(colon+1);
    const auto next = spec.find(':');
    const auto last = parse_time(spec.substr(0, next));
    const Time stride = next == spec.npos ? 1 : parse_time(spec.substr(next+1));
    if (!stride || last < first) throw std::invalid_argument("--times needs START:END[:POSITIVE_STEP]");
    return {first, last, stride};
}

struct Options {
    std::vector<std::string> signals;
    std::optional<std::string> bits, vectors;
    std::optional<Range> range;
    std::optional<Time> until, detect, trials, slots, work, changes, intervals, pairs;
    bool distinguish = false, require_unique = false;
    std::optional<campaign_detail::Scope> scope;
    bool minimum = false, fail_diff = false, fail_check = false, stats = false, quiet = false;
};

Options parse_flags(int count, char** args) {
    Options o;
    for (int i = 0; i < count; ++i) {
        const std::string arg(args[i]);
        auto value = [&]() -> std::string_view {
            if (++i == count || std::string_view(args[i]).starts_with("--")) {
                throw std::invalid_argument("missing value for " + arg);
            }
            return args[i];
        };
        auto positive = [&]() {
            const auto n = parse_time(value());
            if (!n) throw std::invalid_argument(arg + " must be positive");
            return n;
        };
        if (arg == "--times" && !o.range) o.range = times(value());
        else if (arg == "--bits" && !o.bits) o.bits = value();
        else if (arg == "--vectors" && !o.vectors) o.vectors = value();
        else if (arg == "--signals" && o.signals.empty()) o.signals = parse_names(value());
        else if (arg == "--until" && !o.until) o.until = parse_time(value());
        else if (arg == "--detect-within" && !o.detect) o.detect = parse_time(value());
        else if (arg == "--max-trials" && !o.trials) o.trials = positive();
        else if (arg == "--max-slots" && !o.slots) o.slots = positive();
        else if (arg == "--max-work" && !o.work) o.work = positive();
        else if (arg == "--max-changes" && !o.changes) o.changes = positive();
        else if (arg == "--minimum-samples" && !o.minimum) o.minimum = true;
        else if (arg == "--distinguish" && !o.distinguish) o.distinguish = true;
        else if (arg == "--require-unique" && !o.require_unique) o.require_unique = true;
        else if (arg == "--pair-scope" && !o.scope) o.scope = campaign_detail::scope_from(value());
        else if (arg == "--max-pairs" && !o.pairs) o.pairs = positive();
        else if (arg == "--max-intervals" && !o.intervals) o.intervals = positive();
        else if (arg == "--fail-on-difference" && !o.fail_diff) o.fail_diff = true;
        else if (arg == "--fail-on-check" && !o.fail_check) o.fail_check = true;
        else if (arg == "--stats" && !o.stats) o.stats = true;
        else if (arg == "--quiet" && !o.quiet) o.quiet = true;
        else throw std::invalid_argument("unknown or duplicate argument '" + arg + "'");
    }
    if ((o.pairs || o.require_unique || o.scope) && !o.distinguish) {
        throw std::invalid_argument("--max-pairs, --pair-scope and --require-unique require --distinguish");
    }
    if (o.distinguish) {
        if (o.minimum || o.detect) {
            throw std::invalid_argument("--distinguish excludes --minimum-samples and --detect-within");
        }
        if (o.pairs && *o.pairs > 1'000'000) throw std::invalid_argument("--max-pairs exceeds 1000000");
        if (o.changes && *o.changes > 1'000'000) {
            throw std::invalid_argument("--distinguish supports at most 1000000 recorded changes");
        }
        o.minimum = true;
    }
    if (o.intervals && !o.minimum) {
        throw std::invalid_argument("--max-intervals requires --minimum-samples or --distinguish");
    }
    if (o.intervals && *o.intervals > 1'000'000) {
        throw std::invalid_argument("--max-intervals supports at most 1000000 intervals");
    }
    if (!o.range) throw std::invalid_argument("campaign requires --times NS or START:END[:STEP]");
    return o;
}

std::vector<Id> selected_bits(const Circuit& c, const Options& o) {
    auto layout = storage_order(c);
    if (layout.empty()) throw std::invalid_argument("campaign requires storage");
    if (!o.bits) return layout;
    std::unordered_set<std::string_view> names;
    std::string_view list(*o.bits);
    while (true) {
        const auto comma = list.find(',');
        const auto name = list.substr(0, comma);
        if (name.empty() || !names.insert(name).second) {
            throw std::invalid_argument("empty or duplicate storage bit in --bits");
        }
        if (comma == list.npos) break;
        list.remove_prefix(comma+1);
    }
    std::vector<Id> result;
    for (Id id : layout) {
        if (names.erase(c.nodes[id].name)) result.push_back(id);
    }
    if (!names.empty()) throw std::invalid_argument("--bits expects physical labels from check --storage");
    return result;
}

constexpr Time hard_limit = 1'000'000;

Time trial_count(const Options& o, Time sites) {
    const auto& r = *o.range;
    const auto steps = (r.last - r.first) / r.stride;
    // Compare before adding one, even for a grid spanning all uint64 times.
    if (steps >= o.trials.value_or(4096) / sites) {
        throw std::invalid_argument("injection grid exceeds --max-trials");
    }
    if (steps >= hard_limit / sites) throw std::invalid_argument("campaign supports up to 1000000 trials");
    return (steps + 1) * sites;
}

// Keep the reference trace once. Lane IDs are dense even for a sparse
// probe set. The initial snapshot is separate from the change budget.
class Baseline final : public Measurement {
    const Time limit;
    std::vector<Bit> previous;

public:
    std::vector<Id> bits, lane;
    std::vector<Bit> initial;
    std::vector<Change> changes;

    Baseline(const Circuit& circuit, const std::string& path, Time maximum)
        : Measurement(circuit, path), limit(maximum), lane(circuit.visible_count(), no_id) {
        for (const auto& p : c.probes) {
            for (Id i = p.width; i; --i) {
                const Id id = p.first + i - 1;
                if (lane[id] != no_id) throw std::invalid_argument("overlapping observation bits");
                lane[id] = bits.size();
                bits.push_back(id);
            }
        }
        if (bits.empty()) throw std::invalid_argument("campaign requires observation signals");
    }

    void frame(Time t, std::span<const Bit> values, std::span<const Id> touched) override {
        if (!t) {
            for (Id id : bits) initial.push_back(values[id]);
            previous = initial;
            return;
        }
        for (Id id : touched) {
            if (id >= lane.size()) continue;
            const Id i = lane[id];
            if (i == no_id || previous[i] == values[id]) continue;
            if (changes.size() == limit) throw std::runtime_error("baseline exceeds --max-changes");
            previous[i] = values[id];
            changes.push_back({t, i, values[id]});
        }
    }
};

// Advance this common snapshot only once across the ascending grid.
struct Cursor {
    const Baseline& ref;
    std::vector<Bit> current;
    Id next = 0;

    explicit Cursor(const Baseline& data) : ref(data), current(data.initial) {}

    void advance(Time now) {
        while (next < ref.changes.size() && ref.changes[next].time <= now) {
            const auto& event = ref.changes[next++];
            current[event.lane] = event.value;
        }
    }
};

struct Row {
    Time injection;
    Id bit;
    std::optional<Time> first, known, last;
    Time intervals = 0;
    SampleCount samples;
    bool at_end = false, unknown = false, late = false;
    Time failures = 0;

    Row(Time time, Id signal) : injection(time), bit(signal) {}

    void print(const Circuit& c) const {
        auto field = [](std::optional<Time> value) {
            std::cout << ',';
            if (value) std::cout << *value;
        };
        std::cout << injection << ',' << c.nodes[bit].name;
        field(first);
        field(first ? std::optional<Time>(*first - injection) : std::nullopt);
        field(known);
        std::cout << ',' << intervals << ',' << samples.text();
        field(last);
        std::cout << ',' << at_end << ',' << unknown << ',' << late << ',' << failures << '\n';
    }
};

// Merge the sparse histories at the union of their timestamps. A clean
// event can occur between trial frames, or even after the last trial
// frame. Grouping all changes at a shared instant hides delta glitches.
class Trial final : public Observer, private Differences {
    const Baseline& ref;
    Row& result;
    WindowLog* log;
    Separation* histories;
    std::vector<Bit> clean, disturbed;
    Id next;
    std::optional<Time> opened;
    bool started = false;

    void close(Time last) {
        result.last = last;
        result.samples.add(*opened, last);
        opened.reset();
    }

    void inspect(Time now) {
        if (log) log->inspect(now, opposites != 0);
        if (opposites && !result.known) result.known = now;
        if (differences && !opened) {
            if (!result.first) result.first = now;
            opened = now;
            ++result.intervals;
        } else if (!differences && opened) {
            close(now-1);
        }
    }

    void clean_events(Time end, bool inclusive) {
        while (next < ref.changes.size() && ref.changes[next].time <= end) {
            const auto time = ref.changes[next].time;
            do {
                const auto& event = ref.changes[next++];
                replace(clean[event.lane], disturbed[event.lane], event.value);
            } while (next < ref.changes.size() && ref.changes[next].time == time);
            if (time < end || inclusive) inspect(time);
        }
    }

public:
    Trial(const Cursor& at, Row& row, WindowLog* windows, Separation* store)
        : ref(at.ref), result(row), log(windows), histories(store), clean(at.current),
          disturbed(clean), next(at.next) {
        if (histories) histories->begin();
    }

    // A clean check failure is reported and stops the campaign. For
    // injected runs the report counts failures instead of printing a
    // diagnostic per failing pin for every trial.
    void mismatch(const Point&, Bit) override {}
    void failed_window(const Window&, Time, std::span<const Bit>) override {}
    void failed_sample(const SampleRule&, Time, std::span<const Bit>, SampleFailure) override {}
    void failed_response(const Response&, Time, std::optional<Time>) override {}

    void frame(Time t, std::span<const Bit> values, std::span<const Id> touched) override {
        if (histories) histories->frame(t, values, touched);
        if (t < result.injection) return;
        if (t == result.injection) {
            started = true;
            for (Id i = 0; i < ref.bits.size(); ++i) {
                replace(disturbed[i], clean[i], values[ref.bits[i]]);
            }
        } else {
            clean_events(t, false);
            for (Id id : touched) {
                if (id >= ref.lane.size()) continue;
                const Id i = ref.lane[id];
                if (i != no_id) replace(disturbed[i], clean[i], values[id]);
            }
        }
        inspect(t);
    }

    void finish(Time end, const Stats& stats) {
        if (!started || stats.flips != 1) throw std::logic_error("missed campaign injection");
        clean_events(end, true);
        if (opened) {
            result.at_end = true;
            close(end);
        }
        if (log) log->close(end);
        result.unknown = stats.unknown_flips != 0;
        result.failures = stats.failures;
    }
};

SamplePlan plan_samples(WindowLog& log, const Baseline& base) {
    auto& budget = log.budget;
    CoverBudget work{budget.max_work, budget.work, "sample search"};
    auto plan = minimum_samples(log.windows, work);
    work.spend(base.changes.size());
    if (!plan.times.empty() && base.bits.size() > (work.limit - work.used) / plan.times.size()) {
        throw std::runtime_error("sample report exceeds --max-work");
    }
    if (!plan.times.empty() && base.bits.size() > max_observation_bits / plan.times.size()) {
        throw std::runtime_error("observation schedule exceeds 16777216 bits");
    }
    work.spend(plan.times.size() * base.bits.size());
    budget.work = work.used;
    return plan;
}

void write_plan(const Circuit& c, const Baseline& base, const SamplePlan& plan) {
    std::cout << "time_ns";
    for (const auto& probe : c.probes) std::cout << ",expect." << probe.name;
    std::cout << '\n';
    Cursor cursor(base);
    for (Time t : plan.times) {
        cursor.advance(t);
        std::cout << t;
        Id i = 0;
        for (const auto& probe : c.probes) {
            std::cout << ',';
            for (Id j = 0; j < probe.width; ++j) std::cout << digit(cursor.current[i++]);
        }
        std::cout << '\n';
    }
}

int report(const Circuit& c, const Options& o, Time end, const Budget& budget, const Baseline& base,
           const std::vector<Row>& rows, WindowLog& log, const Separation* histories) {
    SamplePlan plan;
    if (o.minimum) plan = plan_samples(log, base);
    Time differing = 0, known = 0, late = 0, unknown = 0, outstanding = 0, failed = 0, misses = 0;
    if (o.minimum && !o.quiet) write_plan(c, base, plan);
    if (!o.minimum && !o.quiet) {
        std::cout << "injection_ns,bit,first_diff_ns,latency_ns,first_known_ns,intervals,diff_samples,"
                     "last_diff_ns,different_at_end,unknown_flip,late,failures\n";
    }
    for (const auto& r : rows) {
        if (!o.minimum && !o.quiet) r.print(c);
        differing += r.first.has_value();
        known += r.known.has_value();
        late += r.late;
        unknown += r.unknown;
        outstanding += r.at_end;
        failed += r.failures != 0;
        if (o.detect && (!r.known || *r.known-r.injection > *o.detect)) ++misses;
    }
    if (!o.quiet && !std::cout.flush()) throw std::runtime_error("cannot finish campaign CSV");
    if (o.stats) {
        std::cerr << "until_ns=" << end << " trials=" << rows.size() << " differing=" << differing
                  << " known_differences=" << known << " different_at_end=" << outstanding
                  << " unknown_flips=" << unknown << " late=" << late << " failed_trials=" << failed
                  << " changes=" << base.changes.size() << " slots=" << budget.slots
                  << " work=" << budget.work;
        if (o.minimum) {
            if (histories) {
                std::cerr << " cases=" << rows.size()+1 << " pairs=" << histories->pairs
                          << " ignored_pairs=" << histories->possible - histories->pairs
                          << " separable_pairs=" << plan.targets
                          << " unresolved_pairs=" << histories->pairs - plan.targets
                          << " trial_changes=" << histories->changes;
            }
            std::cerr << " scheduled_trials=" << (histories ? known : plan.targets)
                      << " samples=" << plan.times.size()
                      << " intervals=" << log.windows.size() << " candidates=" << plan.candidates
                      << " solver=" << (plan.single ? "interval" : "cover")
                      << " lower_bound=" << plan.search.lower_bound << " branches=" << plan.search.branches;
        }
        std::cerr << '\n';
    }
    if (misses) std::cerr << misses << " trials had no known opposite within " << *o.detect << " ns\n";
    if (o.fail_diff && differing) std::cerr << differing << " trials differed from the clean trace\n";
    if (o.fail_check && failed) std::cerr << failed << " trials failed checks\n";
    if (o.require_unique && histories && histories->first_unresolved) {
        auto label = [&](Id i) {
            if (!i) return std::string("clean");
            const auto& trial = rows[i-1];
            return std::to_string(trial.injection) + ":" + c.nodes[trial.bit].name;
        };
        const auto [a, b] = *histories->first_unresolved;
        std::cerr << "could not separate " << histories->pairs - plan.targets << " pairs"
                  << ", first pair " << label(a) << " and " << label(b) << '\n';
        return 1;
    }
    return misses || (o.fail_diff && differing) || (o.fail_check && failed) ? 1 : 0;
}
} // namespace

int campaign(Circuit c, const std::string& path, int count, char** args) {
    const auto o = parse_flags(count, args);
    if (!c.flips.empty()) throw std::invalid_argument("campaign starts without --flip");
    if (o.vectors && *o.vectors == "-" && path == "-") {
        throw std::invalid_argument("netlist and vectors cannot both use stdin");
    }
    select_probes(c, o.signals);
    if (o.vectors) load_vectors(c, c.base, *o.vectors);
    const auto end = c.horizon(c.base, o.until);
    const auto& grid = *o.range;
    if (grid.last > end) throw std::invalid_argument("--times extends beyond the simulation horizon");
    const auto sites = selected_bits(c, o);
    const auto total = trial_count(o, sites.size());
    // The hard trial cap keeps this triangular count in uint64.
    if (o.distinguish && total * (total+1) / 2 > o.pairs.value_or(250'000)) {
        throw std::invalid_argument("case pairs exceed --max-pairs");
    }
    Budget budget{o.slots.value_or(10'000'000), o.work.value_or(100'000'000)};
    if (c.nodes.size() > budget.max_work / (total+1)) {
        throw std::invalid_argument("campaign initialization exceeds --max-work");
    }
    budget.charge(c.nodes.size() * (total+1));

    Baseline base(c, path, o.changes.value_or(1'000'000));
    const auto clean = budget.run(c, end, base);
    if (clean.failures) {
        std::cerr << "clean reference failed " << clean.failures << " checks, campaign skipped\n";
        return 1;
    }
    Cursor cursor(base);
    WindowLog log(budget, o.intervals.value_or(hard_limit));
    std::optional<Separation> histories;
    if (o.distinguish) {
        histories.emplace(budget, base.bits, base.lane, base.initial, total,
                          o.changes.value_or(hard_limit) - base.changes.size(), sites.size(),
                          o.scope.value_or(campaign_detail::Scope::all));
    }
    std::vector<Row> rows;
    rows.reserve(total);
    for (Time t = grid.first; ; t += grid.stride) {
        cursor.advance(t);
        for (Id id : sites) {
            budget.charge(base.changes.size() - cursor.next);
            auto& row = rows.emplace_back(t, id);
            row.late = c.nodes[id].delay > end - t;
            c.flips.assign(1, {t, id});
            log.trial = rows.size()-1;
            log.deadline = t + std::min(end-t, o.detect.value_or(end-t));
            Trial trial(cursor, row, o.minimum ? &log : nullptr, histories ? &*histories : nullptr);
            const auto stats = budget.run(c, end, trial);
            trial.finish(end, stats);
            if (histories && !row.known && !histories->first_unresolved) {
                histories->first_unresolved = {0, rows.size()};
            }
        }
        if (grid.last - t < grid.stride) break;
    }
    if (histories) histories->separate(end, log);
    return report(c, o, end, budget, base, rows, log, histories ? &*histories : nullptr);
}
} // namespace ew
