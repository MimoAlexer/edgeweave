#pragma once

#include "elaborate.hpp"

namespace ew {
using Tokens = std::vector<std::string>;

struct Instance {
    std::string name, module;
    std::vector<Selector> inputs;
    std::vector<std::string> outputs;
    Id line, position; // insert before declaration number position
};

struct Scope {
    std::string name;
    Id line = 0;
    std::vector<std::string> inputs, outputs;
    std::vector<Declaration> declarations;
    std::vector<Instance> instances;
};

struct BoundArgument {
    Selector actual;
    Id line;
};

class ModuleBook {
    Scope top;
    std::vector<Scope> definitions;
    std::unordered_map<std::string, Id> ids;
    std::vector<BoundArgument> arguments;
    Id current = no_id;

    Scope& scope() { return in_body() ? definitions[current] : top; }
public:
    bool in_body() const { return current != no_id; }
    void add(Declaration declaration);
    void statement(const Tokens& words, Id line);
    void end_file();
    std::vector<Declaration> expand();
    void check_bindings(const Circuit& circuit) const;
};
} // namespace ew
