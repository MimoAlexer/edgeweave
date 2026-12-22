#pragma once
#include "table.hpp"

#include <stdexcept>

namespace ew {
inline Mask low_bits(unsigned count) {
    return count == 64 ? ~Mask{0} : (Mask{1} << count) - 1;
}

inline Plane constant(Bit bit) {
    if (bit == Bit::low) return {~Mask{0}, 0};
    if (bit == Bit::high) return {0, ~Mask{0}};
    return {};
}

inline Plane inverse(Plane x) { return {x.one, x.zero}; }

inline Plane parity(Plane a, Plane b) {
    return {(a.zero & b.zero) | (a.one & b.one), (a.zero & b.one) | (a.one & b.zero)};
}

inline Plane plane_mux(Plane select, Plane low, Plane high) {
    // Consensus preserves matching inputs even when the select is unknown.
    return {(select.zero & low.zero) | (select.one & high.zero) | (low.zero & high.zero),
            (select.zero & low.one) | (select.one & high.one) | (low.one & high.one)};
}

// A full table and a sparse fault overlay both support indexed reads.
template<class Values>
inline Plane evaluate_gate(const Node& n, const Values& values) {
    const auto a = values[n.args[0]], b = values[n.args[1]];
    switch (n.kind) {
    case Kind::buf: return a;
    case Kind::inv: return inverse(a);
    case Kind::land: return {a.zero | b.zero, a.one & b.one};
    case Kind::lor: return {a.zero & b.zero, a.one | b.one};
    case Kind::lxor: return parity(a, b);
    case Kind::nand: return {a.one & b.one, a.zero | b.zero};
    case Kind::nor: return {a.one | b.one, a.zero & b.zero};
    case Kind::xnor: return inverse(parity(a, b));
    case Kind::mux: return plane_mux(a, b, values[n.args[2]]);
    default: throw std::logic_error("expected a combinational gate");
    }
}

} // namespace ew
