#include "elaborate.hpp"
#include "widths.hpp"

#include <algorithm>
#include <initializer_list>
#include <utility>

namespace ew {
namespace {
// Bound the expanded graph before reserving storage. A single line can
// describe tens of thousands of primitive gates.
constexpr Id max_nodes = 2'000'000;

void check_capacity(Id count, Id adding, std::size_t line) {
    if (adding > max_nodes - count) fail(line, "expanded graph exceeds 2000000 primitive nodes");
}

class Builder {
    Circuit& c;
    std::array<Id, 3> constants{no_id, no_id, no_id};

    Id hidden(const Declaration& d, Kind kind, std::initializer_list<Id> inputs) {
        check_capacity(c.nodes.size(), 1, d.line);
        Id id = c.nodes.size();
        Node n;
        n.name = d.output.base + "$" + std::to_string(id);
        n.kind = kind;
        n.line = d.line;
        n.arity = static_cast<unsigned>(inputs.size());
        std::copy(inputs.begin(), inputs.end(), n.args.begin());
        c.nodes.push_back(std::move(n));
        return id;
    }

    Id constant(const Declaration& d, Bit value) {
        Id& slot = constants[value == Bit::low ? 0 : value == Bit::high ? 1 : 2];
        if (slot == no_id) {
            slot = hidden(d, Kind::constant, {});
            c.nodes[slot].initial = value;
        }
        return slot;
    }

    void gate(Id id, Kind kind, std::initializer_list<Id> inputs) {
        auto& n = c.nodes[id];
        n.kind = kind;
        n.arity = static_cast<unsigned>(inputs.size());
        std::copy(inputs.begin(), inputs.end(), n.args.begin());
    }

    // One binary selection tree for each output bit. A ternary MUX
    // retains the common value of its branches under an unknown select.
    // Only the final visible stage carries the configured read delay.
    void read_tree(const Declaration& d, Id output, const View& address, std::vector<Id>& level) {
        // For sequential scans the low address bits toggle most often.
        // Put those near the root where they drive the fewest MUXes.
        Id bit = address.first + address.width - 1;
        for (Id half = level.size() / 2; half > 1; half /= 2, --bit) {
            for (Id i = 0; i < half; ++i) {
                level[i] = hidden(d, Kind::mux, {bit, level[i], level[half + i]});
            }
        }
        gate(output, Kind::mux, {bit, level[0], level[1]});
    }

    void rom(const Declaration& d, const View& out, const View& address) {
        const Id depth = d.words.size();
        if (depth - 2 > (max_nodes - c.nodes.size()) / out.width) {
            fail(d.line, "expanded graph exceeds 2000000 primitive nodes");
        }
        std::vector<Id> level(depth);
        for (Id lane = 0; lane < out.width; ++lane) {
            for (Id row = 0; row < depth; ++row) {
                level[row] = constant(d, static_cast<Bit>(d.words[row][out.width - lane - 1]));
            }
            read_tree(d, out.first + lane, address, level);
        }
    }

    // Split the write enable by address prefixes. A known 0 suppresses
    // an uncertain address. Possible writes yield x only on matching rows.
    std::vector<Id> decode(const Declaration& d, const View& address, Id enable) {
        std::vector<Id> selected(d.words.size());
        selected[0] = enable;
        Id bit = address.first;
        for (Id n = 1; n < selected.size(); n *= 2, ++bit) {
            const auto complement = hidden(d, Kind::inv, {bit});
            for (Id i = 0; i < n; ++i) {
                const Id prefix = selected[i];
                selected[i] = hidden(d, Kind::land, {prefix, complement});
                selected[n + i] = hidden(d, Kind::land, {prefix, bit});
            }
        }
        return selected;
    }

    void ram(const Declaration& d, const View& out, const std::array<View, 3>& args) {
        Id enable, clock;
        try {
            enable = c.resolve(d.write->enable).first;
            clock = c.resolve(d.write->clock).first;
        } catch (const std::invalid_argument& error) {
            fail(d.line, error.what());
        }
        const Id depth = d.words.size();
        // The visible read-port lanes have already been reserved.
        const Id decoder = 2 * (depth - 1) + args[1].width;
        const Id storage = depth * out.width;
        const Id read = (depth - 2) * out.width;
        check_capacity(c.nodes.size(), decoder + storage + read, d.line);
        const auto selected = decode(d, args[1], enable);
        const Id first = c.nodes.size();
        c.banks.emplace(out.first, Bank{first, depth, out.width, args[1].first, enable, clock});
        for (Id row = 0; row < depth; ++row) {
            Selector cell{out.name + "@" + std::to_string(row), 0, out.width == 1 ? 0 : out.width};
            for (Id lane = 0; lane < out.width; ++lane) {
                const auto id = hidden(d, Kind::dff, {args[2].first + lane, clock});
                auto& n = c.nodes[id];
                n.name = cell.lane(lane);
                n.enable = selected[row];
                n.initial = static_cast<Bit>(d.words[row][out.width - 1 - lane]);
            }
        }
        std::vector<Id> level(depth);
        for (Id lane = 0; lane < out.width; ++lane) {
            for (Id row = 0; row < depth; ++row) level[row] = first + row * out.width + lane;
            read_tree(d, out.first + lane, args[0], level);
        }
    }

    Id majority(const Declaration& d, Id x, Id y, Id z) {
        const Id generated = hidden(d, Kind::land, {x, y});
        if (z == no_id) return generated;
        const Id propagates = hidden(d, Kind::lor, {x, y});
        const Id passed = hidden(d, Kind::land, {propagates, z});
        return hidden(d, Kind::lor, {generated, passed});
    }

    void arithmetic(const Declaration& d, const View& out, const View& a, const View& b) {
        // For subtraction, invert the minuend bit in the borrow equation.
        // Using OR rather than XOR in the carry propagator preserves the
        // known carry of (x, 1, 1). Delay is only on visible output lanes.
        Id carry = 0;
        for (Id i = 0; i < out.width; ++i) {
            Id x = a.first + i, y = b.first + i;
            if (i == 0) gate(out.first, Kind::lxor, {x, y});
            else {
                const Id parity = hidden(d, Kind::lxor, {x, y});
                gate(out.first + i, Kind::lxor, {parity, carry});
            }
            if (i + 1 == out.width) break;
            if (d.op == Composite::sub) x = hidden(d, Kind::inv, {x});
            carry = majority(d, x, y, i ? carry : no_id);
        }
    }

    void multiply(const Declaration& d, const View& out, const View& a, const View& b) {
        const Id width = a.width;
        const bool high = d.op == Composite::mulh || d.op == Composite::smulh;
        const bool signed_product = d.op == Composite::smulh || d.op == Composite::smul;
        const Id offset = high ? width : 0;
        const Id limit = out.width + offset;
        // Weight zero can never generate a carry. A one-bit product
        // consequently has a constant high bit even with signed operands.
        if (!high) gate(out.first, Kind::land, {a.first, b.first});
        if (width == 1) {
            if (limit == 2) gate(out.first + 1 - offset, Kind::buf, {constant(d, Bit::low)});
            return;
        }

        const auto correction = [&](Id k) {
            return signed_product && (k == width || k + 1 == limit);
        };
        const Id one = signed_product ? constant(d, Bit::high) : no_id;
        // Count the required helpers one column at a time before any
        // quadratic expansion. Each triple emits one carry and two parity
        // gates, each remaining pair emits one carry and one parity gate.
        Id incoming = 0, cost = 0;
        for (Id k = 1; k < limit; ++k) {
            const Id partials = k < width ? k + 1 : 2 * width - 1 - k;
            const Id n = partials + incoming + correction(k);
            const Id triples = (n - 1) / 2;
            const bool pair = n % 2 == 0;
            cost += partials;
            if (k + 1 < limit) cost += 4 * triples + pair;
            // The final XOR is visible. For a discarded low column,
            // omit its whole final sum while still generating its carry.
            if (n > 1) cost += (k >= offset || pair) ? n - 2 : n - 3;
            check_capacity(c.nodes.size(), cost, d.line);
            incoming = n / 2;
        }

        std::vector<Id> terms, carries;
        for (Id k = 1; k < limit; ++k) {
            terms.swap(carries);
            carries.clear();
            if (k % 2 == 0) {
                terms.push_back(hidden(d, Kind::land, {a.first + k / 2, b.first + k / 2}));
            }
            // Baugh-Wooley: complement terms with exactly one sign pin.
            // Their constant offset is 2^(2w-1) - 2^w. Add its negation.
            if (correction(k)) terms.push_back(one);
            const Id output = k < offset ? no_id : out.first + k - offset;
            Id head = 0;
            auto compress = [&](Id x, Id y, bool last_group) {
                const Id z = head < terms.size() ? terms[head++] : no_id;
                if (k + 1 < limit) carries.push_back(majority(d, x, y, z));
                const bool final = last_group && head == terms.size();
                if (final && output == no_id) return;
                if (z != no_id) {
                    x = hidden(d, Kind::lxor, {x, y});
                    y = z;
                }
                if (final) gate(output, Kind::lxor, {x, y});
                else terms.push_back(hidden(d, Kind::lxor, {x, y}));
            };

            // Pair reflected partials in the same adder. Swapping operands
            // swaps two symmetric pins even when the input contains x.
            for (Id i = k < width ? 0 : k - width + 1; i < k - i; ++i) {
                const Id j = k - i;
                const auto kind = signed_product && j + 1 == width ? Kind::nand : Kind::land;
                const Id xy = hidden(d, kind, {a.first + i, b.first + j});
                const Id yx = hidden(d, kind, {a.first + j, b.first + i});
                compress(xy, yx, j - i <= 2);
            }
            while (terms.size() - head >= 2) {
                const Id x = terms[head++];
                const Id y = terms[head++];
                compress(x, y, true);
            }
            if (head < terms.size() && output != no_id) gate(output, Kind::buf, {terms[head]});
        }
    }

    void compare(const Declaration& d, Id out, const View& a, const View& b) {
        // Order the sign bit in reverse for signed words. Each operand pin
        // then has one fixed polarity throughout an AND/OR network. Even
        // with unknown bits, the two endpoint assignments bound the result.
        const bool signed_order = d.op == Composite::slt || d.op == Composite::sle;
        const bool inclusive = d.op == Composite::le || d.op == Composite::sle;
        struct Block { Id less, pass; };
        std::vector<Block> level;
        level.reserve(a.width);
        for (Id i = 0; i < a.width; ++i) {
            Id x = a.first + i, y = b.first + i;
            if (signed_order && i + 1 == a.width) std::swap(x, y);
            x = hidden(d, Kind::inv, {x});
            const auto op = !i && inclusive ? Kind::lor : Kind::land;
            if (a.width == 1) {
                gate(out, op, {x, y});
                return;
            }
            const Id less = hidden(d, op, {x, y});
            const Id pass = i ? hidden(d, Kind::lor, {x, y}) : no_id;
            level.push_back({less, pass});
        }
        // A higher block either wins directly or permits the lower block
        // to decide. The least significant block needs no pass output.
        while (level.size() > 1) {
            Id dst = 0;
            for (Id i = 0; i < level.size(); i += 2) {
                const Block lo = level[i];
                if (i + 1 == level.size()) {
                    level[dst++] = lo;
                    continue;
                }
                const Block hi = level[i + 1];
                const Id passed = hidden(d, Kind::land, {hi.pass, lo.less});
                if (level.size() == 2) {
                    gate(out, Kind::lor, {hi.less, passed});
                    return;
                }
                const Id less = hidden(d, Kind::lor, {hi.less, passed});
                const Id pass = lo.pass == no_id ? no_id : hidden(d, Kind::land, {lo.pass, hi.pass});
                level[dst++] = {less, pass};
            }
            level.resize(dst);
        }
    }

    void equality(const Declaration& d, Id out, const View& a, const View& b) {
        if (a.width == 1) {
            gate(out, Kind::xnor, {a.first, b.first});
            return;
        }
        std::vector<Id> level;
        level.reserve(a.width);
        for (Id i = 0; i < a.width; ++i) {
            level.push_back(hidden(d, Kind::xnor, {a.first + i, b.first + i}));
        }
        // Balanced reduction. A known mismatch forces the whole result low.
        while (level.size() > 2) {
            Id dst = 0;
            for (Id i = 0; i < level.size(); i += 2) {
                level[dst++] = i + 1 < level.size()
                    ? hidden(d, Kind::land, {level[i], level[i + 1]}) : level[i];
            }
            level.resize(dst);
        }
        gate(out, Kind::land, {level[0], level[1]});
    }

    void translate(const Declaration& d, const View& out, const std::array<View, 3>& args) {
        const auto& a = args[0];
        const auto& b = args[1];
        switch (d.op) {
        case Composite::ram:
            ram(d, out, args);
            return;
        case Composite::rom:
            rom(d, out, a);
            return;
        case Composite::add:
        case Composite::sub:
            arithmetic(d, out, a, b);
            return;
        case Composite::mul:
        case Composite::mulh:
        case Composite::smulh:
        case Composite::umul:
        case Composite::smul:
            multiply(d, out, a, b);
            return;
        case Composite::lt:
        case Composite::le:
        case Composite::slt:
        case Composite::sle:
            compare(d, out.first, a, b);
            return;
        case Composite::eq:
            equality(d, out.first, a, b);
            return;
        case Composite::cat:
            for (Id i = 0; i < out.width; ++i) {
                const Id source = i < b.width ? b.first + i : a.first + i - b.width;
                gate(out.first + i, Kind::buf, {source});
            }
            return;
        case Composite::shl:
        case Composite::shr:
        case Composite::asr:
            for (Id i = 0; i < out.width; ++i) {
                Id source;
                if (d.op == Composite::shl) {
                    source = d.shift <= i ? a.first + i - static_cast<Id>(d.shift) : constant(d, Bit::low);
                } else if (d.shift < out.width - i) {
                    source = a.first + i + static_cast<Id>(d.shift);
                } else {
                    source = d.op == Composite::asr ? a.first + a.width - 1 : constant(d, Bit::low);
                }
                gate(out.first + i, Kind::buf, {source});
            }
            return;
        case Composite::none:
            for (Id i = 0; i < out.width; ++i) {
                auto& n = c.nodes[out.first + i];
                n.kind = d.kind;
                n.arity = d.arity;
                if (!d.initial.empty()) n.initial = static_cast<Bit>(d.initial[out.width - 1 - i]);
                for (unsigned pin = 0; pin < d.arity; ++pin) {
                    n.args[pin] = args[pin].first + (args[pin].width == 1 ? 0 : i);
                }
            }
            return;
        }
    }

public:
    explicit Builder(Circuit& circuit) : c(circuit) {}

    void build(const std::vector<Declaration>& defs) {
        auto widths = infer_widths(c, defs);
        Id count = 0;
        c.signals.reserve(defs.size());
        for (Id i = 0; i < defs.size(); ++i) {
            check_capacity(count, widths[i], defs[i].line);
            c.signals.push_back({defs[i].output.base, count, widths[i]});
            count += widths[i];
        }
        // Reserve all visible lanes before allocating helpers. Signal views
        // refer to integer indices, so vector relocation is harmless.
        c.nodes.resize(count);
        for (Id id = 0; id < defs.size(); ++id) {
            const auto& d = defs[id];
            const auto& out = c.signals[id];
            std::array<View, 3> args{};
            Id enable = no_id, reset = no_id;
            try {
                if (d.enable) enable = c.resolve(*d.enable).first;
                if (d.reset) reset = c.resolve(*d.reset).first;
                for (unsigned i = 0; i < d.arity; ++i) args[i] = c.resolve(d.inputs[i]);
            } catch (const std::invalid_argument& e) {
                fail(d.line, e.what());
            }
            if (d.first_rise) c.clock_starts.emplace(out.first, d.first_rise);
            Selector range{out.name, 0, out.width == 1 ? 0 : out.width};
            for (Id i = 0; i < out.width; ++i) {
                auto& node = c.nodes[out.first + i];
                node.name = range.lane(i);
                node.line = d.line;
                node.delay = d.delay;
                node.fall_delay = d.fall_delay;
                node.transport = d.transport;
                node.enable = enable;
                node.reset = reset;
                node.falling = d.falling;
                if (d.reset) node.reset_value = static_cast<Bit>(d.reset_value[out.width - 1 - i]);
            }
            translate(d, out, args);
        }
    }
};
} // namespace

void elaborate(Circuit& c, const std::vector<Declaration>& defs) {
    Builder(c).build(defs);
}
} // namespace ew
