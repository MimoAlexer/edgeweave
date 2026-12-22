#pragma once
#include "model.hpp"

#include <stdexcept>

namespace ew {
inline std::string_view kind_name(Kind kind) {
    switch (kind) {
    case Kind::input: return "INPUT";
    case Kind::constant: return "CONST";
    case Kind::clock: return "CLOCK";
    case Kind::dff: return "DFF";
    case Kind::buf: return "BUF";
    case Kind::inv: return "NOT";
    case Kind::land: return "AND";
    case Kind::lor: return "OR";
    case Kind::lxor: return "XOR";
    case Kind::nand: return "NAND";
    case Kind::nor: return "NOR";
    case Kind::xnor: return "XNOR";
    case Kind::mux: return "MUX";
    }
    throw std::logic_error("invalid node kind");
}
} // namespace ew
