#include "modules.hpp"

#include <algorithm>
#include <unordered_set>
#include <utility>

namespace ew {
namespace {
using Names = std::unordered_set<std::string>;
using Index = std::unordered_map<std::string, Id>;

const std::string& identifier(const std::string& name, Id line, bool local = false) {
    if (!valid_name(name)) fail(line, "expected a bare identifier, got '" + name + "'");
    if (local && name.find("__") != name.npos) {
        fail(line, "double underscores are reserved for instance paths in '" + name + "'");
    }
    return name;
}

void validate_scope(const Scope& scope, const std::vector<Scope>& defs, const Index& ids) {
    const bool local = !scope.name.empty();
    Names declared(scope.inputs.begin(), scope.inputs.end()), instances;
    auto declare = [&](const std::string& name, Id line) {
        if (!declared.insert(identifier(name, line, local)).second) {
            fail(line, "multiple drivers or attempt to drive an input port '" + name + "'");
        }
    };
    for (const auto& d : scope.declarations) declare(d.output.base, d.line);
    for (const auto& call : scope.instances) {
        if (!instances.insert(call.name).second) fail(call.line, "duplicate instance '" + call.name + "'");
        const auto found = ids.find(call.module);
        if (found == ids.end()) fail(call.line, "unknown module '" + call.module + "'");
        const auto& target = defs[found->second];
        if (target.inputs.size() != call.inputs.size() || target.outputs.size() != call.outputs.size()) {
            fail(call.line, "module '" + call.module + "' needs " + std::to_string(target.inputs.size()) +
                 " inputs and " + std::to_string(target.outputs.size()) + " outputs");
        }
        for (const auto& output : call.outputs) declare(output, call.line);
    }
    for (const auto& name : scope.outputs) {
        if (!declared.contains(name)) fail(scope.line, "undriven output '" + name + "' in " + scope.name);
    }

    // Resolve the whole local scope before elaboration so unused modules
    // cannot accidentally read wires from the parent or the top level.
    auto require = [&](const Selector& ref, Id line) {
        if (!declared.contains(ref.base)) {
            fail(line, "unknown signal '" + ref.base + "'" + (local ? " in module " + scope.name : ""));
        }
    };
    for (const auto& call : scope.instances) {
        for (const auto& arg : call.inputs) require(arg, call.line);
    }
    // Top-level connections must also use exposed ports. Debug-only
    // references (probes, checks and report filters) resolve after expansion.
    for (const auto& d : scope.declarations) {
        for (unsigned pin = 0; pin < d.arity; ++pin) require(d.inputs[pin], d.line);
        if (d.enable) require(*d.enable, d.line);
        if (d.reset) require(*d.reset, d.line);
        if (d.write) {
            require(d.write->enable, d.line);
            require(d.write->clock, d.line);
        }
    }
}

// This graph records module dependencies, distinct from the later
// per-bit signal graph. Enforce the depth limit before each recursive call.
struct Size {
    Id height = 0, instances = 0, drivers = 0, arguments = 0;
    void append(const Size& child) {
        // Saturate each count just above its budget. A short definition
        // graph can describe an exponentially large expansion.
        height = std::max(height, 1 + child.height);
        instances = std::min(Id{100001}, instances + child.instances);
        drivers = std::min(Id{200001}, drivers + child.drivers);
        arguments = std::min(Id{1000001}, arguments + child.arguments);
    }
};

Size validate_graph(const Scope& top, const std::vector<Scope>& defs, const Index& ids) {
    constexpr Id max_depth = 64;
    std::vector<Size> sizes(defs.size());
    std::vector<bool> active(defs.size());
    auto visit = [&](auto& self, Id index, Id depth) -> Size {
        if (sizes[index].height) return sizes[index];
        active[index] = true;
        const auto& def = defs[index];
        Size result{1, 1, def.declarations.size(), def.inputs.size()};
        for (const auto& call : def.instances) {
            const auto child = ids.at(call.module);
            if (active[child]) fail(call.line, "recursive module instantiation of '" + call.module + "'");
            if (depth >= max_depth) fail(call.line, "module nesting exceeds 64 levels");
            result.append(self(self, child, depth + 1));
            if (result.height > max_depth) fail(call.line, "module nesting exceeds 64 levels");
        }
        active[index] = false;
        return sizes[index] = result;
    };
    for (Id i = 0; i < defs.size(); ++i) visit(visit, i, 1);
    Size total{0, 0, top.declarations.size(), 0};
    for (const auto& call : top.instances) {
        total.append(sizes[ids.at(call.module)]);
        if (total.instances > 100000) fail(call.line, "module expansion exceeds 100000 instances");
        if (total.drivers > 200000) fail(call.line, "module expansion exceeds 200000 declarations");
        if (total.arguments > 1000000) fail(call.line, "module expansion exceeds 1000000 port arguments");
    }
    return total;
}

struct Binding {
    Selector name;
    bool internal;
};
using Ports = std::unordered_map<std::string, Binding>;

struct Frame {
    std::string prefix;
    Ports ports;

    Selector reference(const Selector& ref, Id line) const {
        const auto it = ports.find(ref.base);
        if (it == ports.end()) return {prefix + ref.base, ref.low, ref.width};
        const auto& bound = it->second.name;
        if (!ref.width) return bound;
        if (bound.width && (bound.width == 1 || ref.low + ref.width > bound.width)) {
            fail(line, "selector '" + ref.label() + "' exceeds binding '" + bound.label() +
                 "' in " + prefix);
        }
        return {bound.base, bound.low + ref.low, ref.width};
    }

    Binding output(const std::string& base) const {
        if (auto it = ports.find(base); it != ports.end()) return it->second;
        return {{prefix + base}, !prefix.empty()};
    }
};

class Expansion {
    const std::vector<Scope>& definitions;
    const Index& ids;
    std::vector<BoundArgument>& checked;
    std::vector<Declaration> flat;
    Id remaining = 64 * 1024 * 1024;

    void charge(Id bytes, Id line) {
        if (bytes > remaining) fail(line, "expanded module names and data exceed 64 MiB");
        remaining -= bytes;
    }

    void emit(const Declaration& source, const Frame& frame) {
        if (!source.words.empty()) {
            const auto depth = source.repeats ? source.repeats : source.words.size();
            const auto per_word = source.words.front().size() + sizeof(std::string);
            if (depth > remaining / per_word) fail(source.line, "expanded module names and data exceed 64 MiB");
            charge(depth * per_word, source.line);
        }
        charge(source.initial.size() + source.reset_value.size(), source.line);
        auto d = source;
        const auto target = frame.output(d.output.base);
        d.output.base = target.name.base;
        d.internal = target.internal;
        charge(d.output.base.size(), d.line);
        auto rewrite = [&](const Selector& ref) {
            auto mapped = frame.reference(ref, d.line);
            charge(mapped.base.size(), d.line);
            return mapped;
        };
        for (unsigned i = 0; i < d.arity; ++i) d.inputs[i] = rewrite(source.inputs[i]);
        if (d.enable) d.enable = rewrite(*source.enable);
        if (d.reset) d.reset = rewrite(*source.reset);
        if (d.write) {
            const auto enable = rewrite(source.write->enable);
            const auto clock = rewrite(source.write->clock);
            d.write = std::make_shared<const WritePort>(enable, clock);
        }
        flat.push_back(std::move(d));
    }

    void instantiate(const Instance& call, const Frame& parent) {
        const auto& def = definitions[ids.at(call.module)];
        Frame child{parent.prefix + call.name + "__", {}};
        if (child.prefix.size() > 1024) fail(call.line, "instance path exceeds 1024 bytes");
        for (Id i = 0; i < def.inputs.size(); ++i) {
            auto actual = parent.reference(call.inputs[i], call.line);
            charge(actual.base.size() + def.inputs[i].size(), call.line);
            // Retain the full slice even when the callee only uses a small
            // portion. A bad upper bound must not disappear during inlining.
            checked.push_back({actual, call.line});
            child.ports.emplace(def.inputs[i], Binding{std::move(actual), false});
        }
        for (Id i = 0; i < def.outputs.size(); ++i) {
            auto actual = parent.output(call.outputs[i]);
            charge(actual.name.base.size() + def.outputs[i].size(), call.line);
            child.ports.emplace(def.outputs[i], std::move(actual));
        }
        expand(def, child);
    }

    void expand(const Scope& scope, const Frame& frame) {
        Id next = 0;
        for (Id i = 0; i <= scope.declarations.size(); ++i) {
            while (next < scope.instances.size() && scope.instances[next].position == i) {
                instantiate(scope.instances[next++], frame);
            }
            if (i < scope.declarations.size()) emit(scope.declarations[i], frame);
        }
    }
public:
    Expansion(const std::vector<Scope>& defs, const Index& index, std::vector<BoundArgument>& args)
        : definitions(defs), ids(index), checked(args) {}

    std::vector<Declaration> run(const Scope& top, Size size) {
        flat.reserve(size.drivers);
        checked.reserve(size.arguments);
        expand(top, {});
        return std::move(flat);
    }
};
} // namespace

void ModuleBook::add(Declaration declaration) {
    scope().declarations.push_back(std::move(declaration));
}

void ModuleBook::statement(const Tokens& t, Id line) {
    if (t[0] == "end") {
        if (t.size() != 1 || !in_body()) fail(line, "expected end inside a module");
        current = no_id;
        return;
    }
    const bool definition = t[0] == "module";
    const Id first = definition ? 2 : 3;
    const auto arrow = static_cast<Id>(std::find(t.begin(), t.end(), "->") - t.begin());
    if (arrow <= first || arrow + 1 >= t.size()) {
        fail(line, definition ? "expected module NAME IN... -> OUT..." :
                               "expected use INSTANCE NAME ARG... -> RESULT...");
    }
    if (definition) {
        if (in_body()) fail(line, "nested module definition");
        Scope def;
        def.name = identifier(t[1], line);
        def.line = line;
        if (!ids.emplace(def.name, definitions.size()).second) fail(line, "duplicate module '" + def.name + "'");
        Names ports;
        for (Id i = first; i < t.size(); ++i) {
            if (i == arrow) continue;
            const auto& name = identifier(t[i], line, true);
            if (!ports.insert(name).second) fail(line, "duplicate port '" + name + "'");
            (i < arrow ? def.inputs : def.outputs).push_back(name);
        }
        current = definitions.size();
        definitions.push_back(std::move(def));
    } else {
        Instance call{identifier(t[1], line, true), identifier(t[2], line),
                      {}, {}, line, scope().declarations.size()};
        for (Id i = first; i < arrow; ++i) call.inputs.push_back(selector(t[i]));
        for (Id i = arrow + 1; i < t.size(); ++i) call.outputs.push_back(identifier(t[i], line, in_body()));
        scope().instances.push_back(std::move(call));
    }
}

void ModuleBook::end_file() {
    if (in_body()) fail(scope().line, "unclosed module '" + scope().name + "'");
}

std::vector<Declaration> ModuleBook::expand() {
    end_file();
    if (definitions.empty() && top.instances.empty()) return std::move(top.declarations);
    for (const auto& def : definitions) validate_scope(def, definitions, ids);
    validate_scope(top, definitions, ids);
    const auto size = validate_graph(top, definitions, ids);
    if (top.instances.empty()) return std::move(top.declarations);
    return Expansion(definitions, ids, arguments).run(top, size);
}

void ModuleBook::check_bindings(const Circuit& c) const {
    for (const auto& arg : arguments) {
        try {
            (void)c.resolve(arg.actual);
        } catch (const std::invalid_argument& error) {
            fail(arg.line, error.what());
        }
    }
}
} // namespace ew
