#include "widths.hpp"

#include <bit>
#include <deque>
#include <numeric>
#include <utility>

namespace ew {
namespace {
// Each set contains signals whose widths must be equal. A known literal,
// explicit range, slice or scalar control constrains the entire set.
class Widths {
    std::vector<Id> parent;
    std::vector<std::size_t> size, known;

public:
    explicit Widths(std::size_t count) : parent(count), size(count, 1), known(count) {
        std::iota(parent.begin(), parent.end(), Id{0});
    }

    Id root(Id id) {
        while (parent[id] != id) {
            parent[id] = parent[parent[id]];
            id = parent[id];
        }
        return id;
    }

    std::size_t width(Id id) { return known[root(id)]; }

    void bind(Id id, std::size_t width, std::size_t line) {
        if (!width || width > max_word_bits) {
            fail(line, "word width must be 1 to " + std::to_string(max_word_bits) + " bits");
        }
        auto& current = known[root(id)];
        if (current && current != width) {
            fail(line, "width mismatch: " + std::to_string(current) + " and " +
                 std::to_string(width) + " bits");
        }
        current = width;
    }

    void join(Id a, Id b, std::size_t line) {
        a = root(a);
        b = root(b);
        if (a == b) return;
        if (size[a] < size[b]) std::swap(a, b);
        if (known[b]) bind(a, known[b], line);
        parent[b] = a;
        size[a] += size[b];
    }
};

struct WidthRef {
    Id id;                    // base signal
    std::size_t fixed = 0;    // nonzero for an explicit slice
    std::size_t get(Widths& widths) const { return fixed ? fixed : widths.width(id); }

    void constrain(Widths& widths, std::size_t value, std::size_t line) const {
        if (!fixed) widths.bind(id, value, line);
        else if (fixed != value) fail(line, "width mismatch for selected bits");
    }
};

void same(Widths& w, WidthRef a, WidthRef b, std::size_t line) {
    if (a.fixed) b.constrain(w, a.fixed, line);
    else if (b.fixed) a.constrain(w, b.fixed, line);
    else w.join(a.id, b.id, line);
}

struct Concatenation {
    Id output;
    WidthRef a, b;
    std::size_t line;
    bool product = false;

    [[noreturn]] void cyclic() const {
        fail(line, product ? "circular product width dependency" : "circular CAT width dependency");
    }
};

void concatenate(Widths& w, const std::vector<Concatenation>& cats, Id total) {
    if (cats.empty()) {
        for (Id i = 0; i < total; ++i) {
            if (!w.width(i)) w.bind(i, 1, 0);
        }
        return;
    }
    // CAT and wide products both add two operand widths. Subscribe
    // to the three equality classes so a long forward or backward chain is
    // processed in linear work, without recursion.
    std::vector<bool> provided(total);
    std::vector<std::vector<Id>> waiting(total);
    std::deque<Id> ready;
    for (Id i = 0; i < cats.size(); ++i) {
        const auto& cat = cats[i];
        const auto out = w.root(cat.output);
        provided[out] = true;
        waiting[out].push_back(i);
        for (const auto arg : {cat.a, cat.b}) {
            if (arg.fixed) continue;
            if (w.root(arg.id) == out) cat.cyclic();
            waiting[w.root(arg.id)].push_back(i);
        }
        ready.push_back(i);
    }
    auto assign = [&](Id id, std::size_t width, std::size_t line) {
        const bool first = !w.width(id);
        w.bind(id, width, line);
        if (first) {
            for (Id next : waiting[w.root(id)]) ready.push_back(next);
        }
    };
    auto propagate = [&]() {
        while (!ready.empty()) {
            const auto& cat = cats[ready.front()];
            ready.pop_front();
            const auto left = cat.a.get(w), right = cat.b.get(w), out = w.width(cat.output);
            if (left && right) {
                assign(cat.output, left + right, cat.line);
            } else if (out && (left || right)) {
                const auto part = left ? left : right;
                if (part >= out) fail(cat.line, "CAT operands cannot fit the output width");
                assign(left ? cat.b.id : cat.a.id, out - part, cat.line);
            } else if (out && w.root(cat.a.id) == w.root(cat.b.id)) {
                if (out % 2) fail(cat.line, cat.product ? "full product needs an even output width"
                                                        : "equal CAT operands need an even output width");
                assign(cat.a.id, out / 2, cat.line);
            }
        }
    };
    propagate();
    // A remaining unconstrained group is scalar, as in the original
    // netlist syntax. A cycle of widening outputs has no finite width.
    for (Id i = 0; i < total; ++i) {
        if (!w.width(i) && !provided[w.root(i)]) assign(i, 1, 0);
    }
    propagate();
    for (const auto& cat : cats) {
        if (!w.width(cat.output)) cat.cyclic();
    }
}
} // namespace

std::vector<std::size_t> infer_widths(const Circuit& c, const std::vector<Declaration>& defs) {
    Widths w(defs.size());
    std::vector<Concatenation> cats;
    for (Id id = 0; id < defs.size(); ++id) {
        const auto& d = defs[id];
        if (d.output.width) w.bind(id, d.output.width, d.line);
        if (!d.initial.empty()) w.bind(id, d.initial.size(), d.line);
    }
    for (Id id = 0; id < defs.size(); ++id) {
        const auto& d = defs[id];
        const WidthRef output{id};
        std::array<WidthRef, 3> args{};
        const auto lookup = [&](const Selector& ref) {
            const auto found = c.names.find(ref.base);
            if (found == c.names.end()) fail(d.line, "unknown signal '" + ref.base + "'");
            return WidthRef{found->second, ref.width};
        };
        for (unsigned pin = 0; pin < d.arity; ++pin) args[pin] = lookup(d.inputs[pin]);
        for (const auto* control : {&d.enable, &d.reset}) {
            if (*control) lookup(**control).constrain(w, 1, d.line);
        }
        if (d.op == Composite::rom || d.op == Composite::ram) {
            w.bind(id, d.words.front().size(), d.line);
            const auto address_width = std::bit_width(d.words.size()) - 1;
            args[0].constrain(w, address_width, d.line);
            if (d.write) {
                args[1].constrain(w, address_width, d.line);
                same(w, output, args[2], d.line);
                lookup(d.write->enable).constrain(w, 1, d.line);
                lookup(d.write->clock).constrain(w, 1, d.line);
            }
        } else if (d.op == Composite::umul || d.op == Composite::smul) {
            // Two equal operands produce the same width as their concatenation.
            same(w, args[0], args[1], d.line);
            cats.push_back({id, args[0], args[1], d.line, true});
        } else if (d.op == Composite::cat) {
            cats.push_back({id, args[0], args[1], d.line});
        } else if (d.op == Composite::eq || d.op == Composite::lt || d.op == Composite::le ||
                   d.op == Composite::slt || d.op == Composite::sle) {
            w.bind(id, 1, d.line);
            same(w, args[0], args[1], d.line);
        } else {
            for (unsigned pin = 0; pin < d.arity; ++pin) {
                if ((d.kind == Kind::mux && pin == 0) || (d.kind == Kind::dff && pin == 1)) {
                    args[pin].constrain(w, 1, d.line);
                } else {
                    same(w, output, args[pin], d.line);
                }
            }
        }
    }
    concatenate(w, cats, defs.size());
    std::vector<std::size_t> result;
    result.reserve(defs.size());
    for (Id i = 0; i < defs.size(); ++i) result.push_back(w.width(i));
    return result;
}
} // namespace ew
