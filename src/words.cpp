#include "model.hpp"

#include <stdexcept>
#include <unordered_set>

namespace ew {
std::vector<std::string> parse_names(std::string_view text, std::string_view option) {
    std::vector<std::string> result;
    std::unordered_set<std::string> seen;
    while (true) {
        auto comma = text.find(',');
        const std::string name(text.substr(0, comma));
        if (!seen.insert(selector(name).label()).second) {
            throw std::runtime_error("invalid or duplicate " + std::string(option) + " name '" + name + "'");
        }
        result.push_back(name);
        if (comma == text.npos) break;
        text.remove_prefix(comma + 1);
    }
    return result;
}
Selector selector(std::string_view text) {
    const auto bracket = text.find('[');
    const auto base = text.substr(0, bracket);
    if (base == "time_ns") {
        throw std::invalid_argument("'time_ns' is reserved for the CSV time column");
    }
    if (!valid_name(base)) {
        throw std::invalid_argument("invalid signal name '" + std::string(text) + "'");
    }
    Selector result{std::string(base)};
    if (bracket == text.npos) return result;
    const std::string error = "invalid bit range '" + std::string(text) + "'";
    if (!text.ends_with(']')) throw std::invalid_argument(error);
    const auto range = text.substr(bracket + 1, text.size() - bracket - 2);
    const auto colon = range.find(':');
    Time high, low;
    try {
        high = parse_time(range.substr(0, colon));
        low = colon == range.npos ? high : parse_time(range.substr(colon + 1));
    } catch (const std::invalid_argument&) {
        throw std::invalid_argument(error);
    }
    if (high >= max_word_bits || high < low) throw std::invalid_argument(error);
    result.low = static_cast<std::size_t>(low);
    result.width = static_cast<std::size_t>(high - low + 1);
    return result;
}

std::string Selector::lane(std::size_t offset) const {
    if (!width) return base;
    return base + "[" + std::to_string(low + offset) + "]";
}

std::string Selector::label() const {
    if (width <= 1) return lane(0);
    return base + "[" + std::to_string(low + width - 1) + ":" + std::to_string(low) + "]";
}

View Circuit::resolve(const Selector& ref) const {
    auto it = names.find(ref.base);
    if (it == names.end()) throw std::invalid_argument("unknown signal '" + ref.base + "'");
    const auto& sig = signals[it->second];
    if (ref.width && (sig.width == 1 || ref.low + ref.width > sig.width)) {
        throw std::invalid_argument("selector '" + ref.label() + "' exceeds width of " +
                                    std::to_string(sig.width) + " for '" + ref.base + "'");
    }
    const auto width = ref.width ? ref.width : sig.width;
    auto full = ref;
    if (width > 1) full.width = width;
    return {full.label(), sig.first + ref.low, width};
}

void Circuit::add_point(Stimulus& events, bool drive, Time time, const View& view,
                        std::string_view value, std::size_t line, bool external) const {
    if (drive && nodes[view.first].kind != Kind::input) {
        throw std::invalid_argument("only inputs can be driven by 'at': '" + view.name + "'");
    }
    if (value.size() != view.width) {
        throw std::invalid_argument("expected " + std::to_string(view.width) +
                                    " bits for '" + view.name + "'");
    }
    for (std::size_t pos = 0; pos < view.width; ++pos) {
        const auto id = view.first + view.width - pos - 1;
        const auto value_bit = parse_bit(value.substr(pos, 1));
        (drive ? events.drives : events.checks).push_back({time, id, value_bit, line, external});
    }
}

std::vector<Id> Circuit::endpoints(const std::vector<std::string>& selected, bool registers) const {
    std::vector<Id> ends;
    std::vector<bool> seen(nodes.size());
    auto add = [&](const View& view, Id first) {
        for (Id id = first; id < first + view.width; ++id) {
            if (seen[id]) throw std::invalid_argument("overlapping endpoint " + view.name);
            if (registers && nodes[id].kind != Kind::dff) {
                throw std::invalid_argument("capture endpoint must be a DFF: " + view.name);
            }
            seen[id] = true;
            ends.push_back(id);
        }
    };
    auto select = [&](const View& view, const View& whole) {
        // In capture reports a selected RAM lane refers to that bit in
        // every stored word. A normal timing probe uses the read port.
        if (registers) {
            if (auto bank = banks.find(whole.first); bank != banks.end()) {
                const auto first_selected = bank->second.first_cell + (view.first - whole.first);
                for (Id row = 0; row < bank->second.depth; ++row) add(view, first_selected + row * whole.width);
                return;
            }
        }
        add(view, view.first);
    };
    if (!selected.empty()) {
        for (const auto& name : selected) {
            const auto ref = selector(name);
            const auto view = resolve(ref);
            select(view, signals.at(names.at(ref.base)));
        }
    } else if (registers) {
        for (const auto& signal : signals) {
            if (nodes[signal.first].kind == Kind::dff || banks.contains(signal.first)) {
                select(signal, signal);
            }
        }
    } else {
        for (const auto& probe : probes) add(probe, probe.first);
    }
    return ends;
}
} // namespace ew
