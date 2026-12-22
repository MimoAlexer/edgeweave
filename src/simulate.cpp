#include "model.hpp"
#include "windows.hpp"
#include "responses.hpp"
#include "sample_checks.hpp"

#include <algorithm>
#include <deque>
#include <functional>
#include <map>
#include <queue>
#include <stdexcept>
#include <unordered_map>
#include <utility>

namespace ew {
namespace {
constexpr Bit both(Bit a, Bit b) {
    if (a == Bit::low || b == Bit::low) return Bit::low;
    if (a == Bit::high && b == Bit::high) return Bit::high;
    return Bit::x;
}

constexpr Bit parity(Bit a, Bit b) {
    if (a == Bit::x || b == Bit::x) return Bit::x;
    return a == b ? Bit::low : Bit::high;
}

constexpr Bit choose(Bit select, Bit low, Bit high) {
    if (select == Bit::low) return low;
    if (select == Bit::high) return high;
    return low == high ? low : Bit::x;
}

Bit evaluate(const Node& n, const std::vector<Bit>& values) {
    const Bit a = values[n.args[0]];
    const Bit b = values[n.args[1]];
    switch (n.kind) {
    case Kind::buf: return a;
    case Kind::inv: return invert(a);
    case Kind::land: return both(a, b);
    case Kind::lor: return invert(both(invert(a), invert(b)));
    case Kind::lxor: return parity(a, b);
    case Kind::nand: return invert(both(a, b));
    case Kind::nor: return both(invert(a), invert(b));
    case Kind::xnor: return invert(parity(a, b));
    case Kind::mux: return choose(a, b, values[n.args[2]]);
    default: throw std::logic_error("evaluating a non-gate");
    }
}

class Simulation {
    const Circuit& c;
    const Stimulus& events;
    const Time end;
    Observer& out;
    WindowChecks windows;
    ResponseChecks responses;
    SampleChecks samples;
    Time now = 0;
    std::size_t drive = 0, check = 0, flip = 0;
    std::vector<bool> flip_pending;
    Stats stats;
    std::optional<Time> remaining_work;
    void charge(Time amount) {
        if (!remaining_work) return;
        if (amount > *remaining_work) throw std::runtime_error("simulation exceeds --max-work");
        *remaining_work -= amount;
    }
    std::vector<Bit> values, last_sampled;
    std::vector<bool> dirty, changed;
    std::vector<Id> touched, delayed, triggered;
    std::vector<std::pair<Id, Bit>> captured;

    // Ordered by (topological rank, output net). Once a rank is visited,
    // fanout can only enqueue higher ranks in this settle phase.
    using Job = std::pair<std::size_t, Id>;
    std::priority_queue<Job, std::vector<Job>, std::greater<>> ready;

    // Each driver commits at most one value per time. Ordered keys allow
    // canceled inertial events and overtaken transport writes to be erased.
    using Key = std::pair<Time, Id>;
    std::map<Key, Bit> future;
    struct Pending {
        std::optional<Time> due;
        Bit value = Bit::x;
    };
    std::vector<Pending> pending;

    // Only gates with unequal transport delays can overtake an older
    // transition. Keep the remaining projected writes in arrival order.
    using Projection = std::deque<std::pair<Time, Bit>>;
    std::unordered_map<Id, Projection> projections;

    void mark(Id id) {
        if (dirty[id]) return;
        dirty[id] = true;
        const auto& n = c.nodes[id];
        if (n.delay) delayed.push_back(id);
        else ready.emplace(n.rank, id);
    }

    void write(Id id, Bit value) {
        const Bit old = values[id];
        if (old == value) return;
        values[id] = value;
        if (!changed[id]) {
            changed[id] = true;
            touched.push_back(id);
        }
        if (now && old != Bit::x && value != Bit::x) {
            for (Id reg : c.triggered[id]) {
                if (c.nodes[reg].falling == (value == Bit::low)) triggered.push_back(reg);
            }
        }
        for (Id gate : c.fanout[id]) mark(gate);
    }

    void schedule(Id id, Time delay, Bit value) {
        if (delay > end - now) return;
        if (!future.emplace(Key{now + delay, id}, value).second) {
            throw std::logic_error("conflicting timed writes");
        }
        stats.peak_pending = std::max(stats.peak_pending, future.size());
    }

    void apply_due() {
        while (drive < events.drives.size() && events.drives[drive].time == now) {
            const auto& d = events.drives[drive++];
            write(d.signal, d.value);
        }
        while (!future.empty() && future.begin()->first.first == now) {
            auto it = future.begin();
            const auto id = it->first.second;
            const auto value = it->second;
            future.erase(it);
            const auto& n = c.nodes[id];
            if (n.kind == Kind::clock) schedule(id, value == Bit::high ? n.fall() : n.delay, invert(value));
            if (is_gate(n.kind)) {
                if (!n.transport) pending[id].due.reset();
                else if (n.delay != n.fall()) {
                    auto itq = projections.find(id);
                    if (itq == projections.end() || itq->second.front().first != now) {
                        throw std::logic_error("transport queue lost a scheduled write");
                    }
                    itq->second.pop_front();
                    if (itq->second.empty()) projections.erase(itq);
                }
            }
            write(id, value);
        }
    }

    void settle() {
        while (!ready.empty()) {
            const Id id = ready.top().second;
            ready.pop();
            dirty[id] = false;
            charge(1);
            ++stats.gate_evals;
            write(id, evaluate(c.nodes[id], values));
        }
    }

    void sample_bit(Id id) {
        const auto& n = c.nodes[id];
        Bit data = values[n.args[0]];
        // A disabled register holds its internal sample, which may
        // already differ from its visible delayed output. Reset wins.
        if (n.enable != no_id) data = choose(values[n.enable], last_sampled[id], data);
        if (n.reset != no_id) data = choose(values[n.reset], data, n.reset_value);
        store_sample(id, data);
    }

    void store_sample(Id id, Bit data) {
        const auto& n = c.nodes[id];
        // XOR the *new* internal sample before projecting a single
        // transport write. Earlier in-flight updates keep their order.
        if (!flip_pending.empty() && flip_pending[id]) {
            flip_pending[id] = false;
            ++stats.flips;
            if (data == Bit::x) ++stats.unknown_flips;
            data = invert(data);
        }
        // Fixed transport delay preserves sample order. Compare to the
        // last *sample*, never current Q: an opposite write may be in flight.
        if (data != last_sampled[id]) {
            if (n.delay) schedule(id, n.delay, data);
            else captured.emplace_back(id, data);
            last_sampled[id] = data;
        }
    }

    void sample_bank(const Bank& bank) {
        // Count logical captures just as in a bank of ordinary enabled
        // registers. Only visit cells whose enable can be nonzero.
        charge(bank.depth * bank.width);
        stats.captures += bank.depth * bank.width;
        if (values[bank.enable] == Bit::low) return;
        Id fixed = 0, unknown = 0;
        Id pin = bank.write_address;
        for (Id mask = 1; mask < bank.depth; mask *= 2, ++pin) {
            if (values[pin] == Bit::high) fixed |= mask;
            if (values[pin] == Bit::x) unknown |= mask;
        }
        // Enumerate submasks of the unknown bits. A known address visits
        // exactly one row. The decoded enable still controls the bit merge.
        for (Id bits = unknown;; bits = (bits - 1) & unknown) {
            const Id start = bank.first_cell + (fixed | bits) * bank.width;
            for (Id i = 0; i < bank.width; ++i) sample_bit(start + i);
            stats.ram_samples += bank.width;
            if (!bits) break;
        }
    }

    void sample() {
        // Mark the whole mask before sampling. A DFF or written RAM
        // cell consumes its bit here. Unclocked and unselected storage
        // still needs the inversion against its previous sample.
        const Id first = flip;
        while (flip < c.flips.size() && c.flips[flip].time == now) {
            flip_pending[c.flips[flip++].signal] = true;
        }
        for (Id id : triggered) {
            if (c.nodes[id].kind == Kind::dff) {
                charge(1);
                ++stats.captures;
                sample_bit(id);
            } else {
                sample_bank(c.banks.at(id));
            }
        }
        for (Id i = first; i < flip; ++i) {
            const Id id = c.flips[i].signal;
            if (flip_pending[id]) store_sample(id, last_sampled[id]);
        }
        for (auto [id, value] : captured) write(id, value);
        captured.clear();
        triggered.clear();
    }

    void transport_gate(Id id, Bit wanted, Time delay) {
        auto& previous = pending[id].value;
        // The desired level, not the delivered output, marks a new edge.
        if (wanted == previous) return;
        previous = wanted;
        if (delay > end - now) return;
        const auto& n = c.nodes[id];
        if (n.delay != n.fall()) {
            // New arrivals supersede any older writes at or beyond the
            // same time. Coalesce against the remaining projected level.
            const Time arrival = now + delay;
            auto& projected = projections[id];
            while (!projected.empty() && projected.back().first >= arrival) {
                future.erase({projected.back().first, id});
                projected.pop_back();
                ++stats.retractions;
            }
            const Bit prior = projected.empty() ? values[id] : projected.back().second;
            if (prior == wanted) {
                if (projected.empty()) projections.erase(id);
                return;
            }
            projected.emplace_back(arrival, wanted);
        }
        schedule(id, delay, wanted);
    }

    void propagate_delays() {
        // Look at the final state only. Intermediate delta changes before
        // a DFF commit cannot cancel an in-flight inertial transition.
        for (Id id : delayed) {
            const auto& n = c.nodes[id];
            dirty[id] = false;
            charge(1);
            ++stats.gate_evals;
            const Bit wanted = evaluate(n, values);
            const Time delay = n.propagation(wanted);
            if (n.transport) {
                transport_gate(id, wanted, delay);
                continue;
            }
            Pending& p = pending[id];
            if (p.due && p.value == wanted) continue;
            if (p.due) {
                future.erase({*p.due, id});
                p.due.reset();
                ++stats.cancellations;
            }
            if (wanted != values[id] && delay <= end - now) {
                p = {now + delay, wanted};
                schedule(id, delay, wanted);
            }
        }
        delayed.clear();
    }

    void observe() {
        while (check < events.checks.size() && events.checks[check].time == now) {
            const auto& p = events.checks[check++];
            ++stats.checks;
            if (values[p.signal] != p.value) {
                ++stats.failures;
                out.mismatch(p, values[p.signal]);
            }
        }
        if (!c.windows.empty()) windows.observe(now, values, touched, stats, out);
        if (!c.responses.empty()) responses.observe(now, values, touched, stats, out);
        out.frame(now, values, touched);
        for (Id id : touched) changed[id] = false;
        touched.clear();
    }

    std::optional<Time> next_time() const {
        std::optional<Time> next;
        auto consider = [&](Time time) {
            if (time <= end && (!next || time < *next)) next = time;
        };
        if (!future.empty()) consider(future.begin()->first.first);
        if (auto time = windows.next_time()) consider(*time);
        if (auto time = responses.next_time(now)) consider(*time);
        if (drive < events.drives.size()) consider(events.drives[drive].time);
        if (flip < c.flips.size()) consider(c.flips[flip].time);
        if (check < events.checks.size()) consider(events.checks[check].time);
        return next;
    }

public:
    Simulation(const Circuit& circuit, const Stimulus& stimulus, Time until, Observer& observer)
        : c(circuit), events(stimulus), end(until), out(observer), windows(c.windows), responses(c.responses, until),
          samples(c.samples), flip_pending(c.flips.empty() ? 0 : c.nodes.size()), values(c.nodes.size()),
          last_sampled(c.nodes.size()), dirty(c.nodes.size()), changed(c.nodes.size()), pending(c.nodes.size()) {
        for (Id id = 0; id < c.nodes.size(); ++id) {
            const auto& n = c.nodes[id];
            values[id] = last_sampled[id] = n.initial;
            if (n.kind == Kind::clock) schedule(id, c.clock_shape(id).first, Bit::high);
            if (is_gate(n.kind)) mark(id);
        }
    }

    Stats run(std::optional<std::uint64_t> limit, std::optional<Time> max_work) {
        remaining_work = max_work;
        while (true) {
            if (limit && stats.slots >= *limit) {
                throw std::runtime_error("slot limit reached before " + std::to_string(now) + " ns");
            }
            ++stats.slots;
            apply_due();
            settle();
            if (!triggered.empty()) {
                if (!c.samples.empty()) samples.observe(now, values, triggered, stats, out);
                out.before_capture(now, values, touched, triggered);
            }
            sample();
            settle();
            propagate_delays();
            observe();
            auto next = next_time();
            if (!next) break;
            now = *next;
        }
        samples.finish(end, stats, out);
        return stats;
    }
};
} // namespace

Stats simulate(const Circuit& circuit, const Stimulus& events, Time until, Observer& out,
               std::optional<std::uint64_t> max_slots, std::optional<std::uint64_t> max_work) {
    return Simulation(circuit, events, until, out).run(max_slots, max_work);
}
} // namespace ew
