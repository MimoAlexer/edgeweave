#include "storage.hpp"

#include <algorithm>
#include <stdexcept>

namespace ew {
void set_inputs(Circuit& c, std::span<const std::string> specs) {
    if (specs.empty()) return;
    std::vector<bool> seen(c.visible_count());
    for (const auto& spec : specs) {
        const auto split = spec.find('=');
        if (split == spec.npos) throw std::invalid_argument("--set requires INPUT=BITS");
        const auto v = c.resolve(selector(spec.substr(0, split)));
        const auto bits = std::string_view(spec).substr(split + 1);
        if (bits.size() != v.width) throw std::invalid_argument("--set width mismatch for " + v.name);
        for (Id i = 0; i < v.width; ++i) {
            const Id id = v.first + i;
            auto& n = c.nodes[id];
            if (n.kind != Kind::input) throw std::invalid_argument("--set requires a primary input");
            if (seen[id]) throw std::invalid_argument("overlapping --set at " + n.name);
            seen[id] = true;
            n.initial = parse_bit(bits.substr(v.width - 1 - i, 1));
        }
    }
}

// Keep declaration order, including a RAM at its visible read-port
// position. Within memory, visit increasing addresses then MSB first.
std::vector<Id> storage_order(const Circuit& c) {
    std::vector<Id> result;
    for (const auto& view : c.signals) {
        const auto memory = c.banks.find(view.first);
        if (memory != c.banks.end()) {
            const auto& bank = memory->second;
            for (Id row = 0; row < bank.depth; ++row) {
                for (Id i = bank.width; i; --i) result.push_back(bank.first_cell + row * bank.width + i - 1);
            }
        } else if (c.nodes[view.first].kind == Kind::dff) {
            for (Id i = view.width; i; --i) result.push_back(view.first + i - 1);
        }
    }
    return result;
}

void set_state(Circuit& c, std::span<const Id> layout, std::string_view bits) {
    if (layout.empty()) throw std::invalid_argument("--state requires storage");
    if (bits.size() != layout.size()) {
        throw std::invalid_argument("--state expected " + std::to_string(layout.size()) + " storage bits");
    }
    for (Id i = 0; i < layout.size(); ++i) {
        c.nodes[layout[i]].initial = parse_bit(bits.substr(i, 1));
    }
}

void schedule_flips(Circuit& c, std::span<const std::string> specs) {
    if (specs.empty()) return;
    const auto layout = storage_order(c);
    if (layout.empty()) throw std::invalid_argument("--flip requires storage");
    std::unordered_map<std::string_view, Id> names;
    for (const auto& spec : specs) {
        const auto split = spec.find(':');
        if (split == spec.npos || !split || split+1 == spec.size()) {
            throw std::invalid_argument("--flip expects NS:MASK or NS:BIT[+BIT...]");
        }
        const auto time = parse_time(std::string_view(spec).substr(0, split));
        auto targets = std::string_view(spec).substr(split+1);
        if (targets.find_first_not_of("01") == targets.npos) {
            if (targets.size() != layout.size()) {
                throw std::invalid_argument("--flip expected " + std::to_string(layout.size()) + " mask bits");
            }
            if (targets.find('1') == targets.npos) throw std::invalid_argument("empty --flip mask");
            for (Id i = 0; i < layout.size(); ++i) {
                if (targets[i] == '1') c.flips.push_back({time, layout[i]});
            }
        } else {
            // Names are the physical labels printed by check --storage.
            // A RAM read port cannot be targeted accidentally.
            if (names.empty()) {
                for (Id id : layout) names.emplace(c.nodes[id].name, id);
            }
            while (true) {
                const auto plus = targets.find('+');
                const auto term = targets.substr(0, plus);
                const auto found = names.find(term);
                if (found == names.end()) {
                    throw std::invalid_argument("expected storage bit from check --storage, got '" +
                                                std::string(term) + "'");
                }
                c.flips.push_back({time, found->second});
                if (plus == targets.npos) break;
                targets.remove_prefix(plus+1);
            }
        }
    }

    std::sort(c.flips.begin(), c.flips.end(), [](const Flip& a, const Flip& b) {
        return a.time < b.time || (a.time == b.time && a.signal < b.signal);
    });
    for (Id i = 1; i < c.flips.size(); ++i) {
        const auto& f = c.flips[i];
        if (f.time == c.flips[i-1].time && f.signal == c.flips[i-1].signal) {
            throw std::invalid_argument("duplicate --flip of " + c.nodes[f.signal].name + " at " +
                                        std::to_string(f.time) + " ns");
        }
    }
}
} // namespace ew
