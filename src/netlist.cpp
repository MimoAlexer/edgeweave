#include "elaborate.hpp"
#include "modules.hpp"

#include <algorithm>
#include <bit>
#include <charconv>
#include <deque>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <utility>

namespace ew {
namespace {
struct GateSpec {
    std::string_view name;
    Kind kind;
    unsigned arity;
    Composite op = Composite::none;
};

constexpr GateSpec gates[] = {
    {"BUF", Kind::buf, 1}, {"NOT", Kind::inv, 1}, {"AND", Kind::land, 2},
    {"OR", Kind::lor, 2}, {"XOR", Kind::lxor, 2}, {"NAND", Kind::nand, 2},
    {"NOR", Kind::nor, 2}, {"XNOR", Kind::xnor, 2}, {"MUX", Kind::mux, 3},
    {"ADD", Kind::buf, 2, Composite::add}, {"SUB", Kind::buf, 2, Composite::sub},
    {"MUL", Kind::buf, 2, Composite::mul}, {"MULH", Kind::buf, 2, Composite::mulh},
    {"SMULH", Kind::buf, 2, Composite::smulh},
    {"UMUL", Kind::buf, 2, Composite::umul}, {"SMUL", Kind::buf, 2, Composite::smul},
    {"EQ", Kind::buf, 2, Composite::eq}, {"CAT", Kind::buf, 2, Composite::cat},
    {"LT", Kind::buf, 2, Composite::lt}, {"LE", Kind::buf, 2, Composite::le},
    {"SLT", Kind::buf, 2, Composite::slt}, {"SLE", Kind::buf, 2, Composite::sle},
    {"ASR", Kind::buf, 1, Composite::asr},
    {"SHL", Kind::buf, 1, Composite::shl}, {"SHR", Kind::buf, 1, Composite::shr},
};

void parse_delay(Declaration& d, const Tokens& t, std::size_t base) {
    if (t.size() == base) return;
    const bool mode = t.size() == base + 3 && (t.back() == "inertial" || t.back() == "transport");
    if ((!mode && t.size() != base + 2) || t[base] != "after") {
        fail(d.line, "wrong operand count or malformed 'after NS' on " + t[0]);
    }
    d.transport = mode && t.back() == "transport";
    const std::string_view spec = t[base + 1];
    const auto slash = spec.find('/');
    d.delay = parse_time(spec.substr(0, slash));
    if (slash != spec.npos) {
        d.fall_delay = parse_time(spec.substr(slash + 1));
        if ((!d.delay) != (!d.fall_delay)) {
            fail(d.line, "rise and fall delays must both be positive or both zero");
        }
    }
}

// The word count fixes address width, including when the address is a
// forward reference. Keep the optional latency outside the image.
void memory_image(Declaration& d, const Tokens& t, Id first) {
    const auto suffix = std::find(t.begin() + static_cast<std::ptrdiff_t>(first), t.end(), "after");
    if (suffix != t.end() && std::find(suffix + 1, t.end(), "after") != t.end()) {
        fail(d.line, "duplicate memory read delay");
    }
    const auto last = static_cast<Id>(suffix - t.begin());
    parse_delay(d, t, last);
    if (last > first && t[first] == "fill") {
        if (last != first + 3) fail(d.line, "expected fill DEPTH BITS");
        const auto depth = parse_time(t[first + 1]);
        if (depth < 2 || depth > 65536 || !std::has_single_bit(depth)) {
            fail(d.line, "fill needs a power of two words from 2 through 65536");
        }
        d.repeats = static_cast<Id>(depth);
        first += 2;
    }
    const auto count = d.repeats ? d.repeats : last - first;
    if (count < 2 || count > 65536 || !std::has_single_bit(count)) {
        fail(d.line, "memory needs a power of two words from 2 through 65536");
    }
    const auto width = t[first].size();
    if (width > max_word_bits) fail(d.line, "memory word exceeds 65536 bits");
    d.words.reserve(last - first);
    for (Id i = first; i < last; ++i) {
        if (t[i].size() != width || t[i].find_first_not_of("01x") != std::string::npos) {
            fail(d.line, "memory word " + std::to_string(i - first) +
                 " must contain " + std::to_string(width) + " bits of 0, 1 or x");
        }
        d.words.push_back(t[i]);
    }
}

struct Reference {
    std::size_t line;
    Selector name;
};

struct UnboundPoint {
    Reference ref;
    Time time;
    std::string value;
    bool drive;
};

void order_points(std::vector<Point>& items, const Circuit& c,
                  const std::optional<std::string>& vector_file, std::string_view cmd) {
    std::sort(items.begin(), items.end(), [](const Point& a, const Point& b) {
        if (a.time != b.time) return a.time < b.time;
        if (a.signal != b.signal) return a.signal < b.signal;
        if (a.from_vectors != b.from_vectors) return !a.from_vectors;
        return a.line < b.line;
    });
    for (std::size_t i = 1; i < items.size(); ++i) {
        auto& p = items[i];
        if (p.time == items[i - 1].time && p.signal == items[i - 1].signal) {
            const auto origin = p.from_vectors ? *vector_file + ":" : std::string{};
            throw std::runtime_error(origin + "line " + std::to_string(p.line) +
                 ": duplicate " + std::string(cmd) + " for '" +
                 c.nodes[p.signal].name + "' at " + std::to_string(p.time) + " ns");
        }
    }
}

// Every unconsumed vertex has an unconsumed predecessor. Follow these
// backwards until we revisit a vertex, then print the cycle in driver order.
// This avoids both recursion on deep designs and blaming a downstream gate.
[[noreturn]] void report_cycle(const Circuit& c, const std::vector<unsigned>& degree) {
    Id id = 0;
    while (degree[id] == 0) ++id;
    std::vector<Id> path;
    std::vector<std::size_t> seen(c.nodes.size(), c.nodes.size());
    while (seen[id] == c.nodes.size()) {
        seen[id] = path.size();
        path.push_back(id);
        auto& node = c.nodes[id];
        for (unsigned i = 0; i < node.arity; ++i) {
            if (degree[node.args[i]] != 0) {
                id = node.args[i];
                break;
            }
        }
    }
    std::string desc = "combinational cycle: " + c.nodes[id].name;
    for (std::size_t i = path.size(); i > seen[id]; --i) {
        desc += " -> " + c.nodes[path[i - 1]].name;
    }
    fail(c.nodes[id].line, desc);
}

void compile(Circuit& c) {
    c.fanout.resize(c.nodes.size());
    c.triggered.resize(c.nodes.size());
    std::deque<Id> ready;
    std::vector<unsigned> degree(c.nodes.size());
    std::size_t count = 0;
    for (Id id = 0; id < c.nodes.size(); ++id) {
        auto& n = c.nodes[id];
        if (n.kind == Kind::dff) {
            const auto clock_kind = c.nodes[n.args[1]].kind;
            if (clock_kind != Kind::input && clock_kind != Kind::clock) {
                fail(n.line, "DFF clock '" + c.nodes[n.args[1]].name +
                     "' must be an input or clock source");
            }
            // Register a single listener for the whole RAM below. Its
            // cells remain ordinary DFFs for structural analysis.
            if (id < c.visible_count()) c.triggered[n.args[1]].push_back(id);
        }
        if (!is_gate(n.kind)) continue;
        ++count;
        for (unsigned i = 0; i < n.arity; ++i) {
            Id src = n.args[i];
            c.fanout[src].push_back(id);
            if (is_gate(c.nodes[src].kind)) ++degree[id];
        }
        if (!degree[id]) ready.push_back(id);
    }
    if (!c.banks.empty()) {
        for (const auto& signal : c.signals) {
            if (auto it = c.banks.find(signal.first); it != c.banks.end()) {
                c.triggered[it->second.clock].push_back(signal.first);
            }
        }
    }
    std::size_t rank = 0;
    while (!ready.empty()) {
        Id src = ready.front();
        ready.pop_front();
        c.nodes[src].rank = rank++;
        for (Id dst : c.fanout[src]) {
            if (--degree[dst] == 0) ready.push_back(dst);
        }
    }
    if (rank != count) report_cycle(c, degree);
}

void register_options(Declaration& d, const Tokens& t) {
    bool edge = false, after = false;
    for (std::size_t i = 6; i < t.size(); ++i) {
        const auto& clause = t[i];
        auto value = [&]() -> const std::string& {
            if (++i == t.size()) fail(d.line, "missing argument to DFF " + clause);
            return t[i];
        };
        if (clause == "after" && !after) {
            d.delay = parse_time(value());
            after = true;
        } else if (clause == "edge" && !edge) {
            const auto& trigger = value();
            if (trigger != "rising" && trigger != "falling") {
                fail(d.line, "edge must be rising or falling");
            }
            d.falling = trigger == "falling";
            edge = true;
        } else if (clause == "enable" && !d.enable) {
            d.enable = selector(value());
        } else if (clause == "reset" && !d.reset) {
            d.reset = selector(value());
            d.reset_value = value();
            if (d.reset_value.size() != d.initial.size()) fail(d.line, "reset width mismatch");
            for (char bit : d.reset_value) {
                if (bit != '0' && bit != '1' && bit != 'x') fail(d.line, "invalid reset bits");
            }
        } else {
            fail(d.line, "unknown or repeated DFF option '" + clause + "'");
        }
    }
}

struct PendingWindow {
    Condition condition;
    Time first, last;
    Reference target;
    std::string pattern;
};

struct PendingSample {
    Selector anchor;
    Reference target;
    std::string pattern;
    std::optional<Selector> guard;
};

struct PendingResponse {
    Edge edge;
    Selector trigger;
    Time minimum, maximum;
    Reference target;
    std::string pattern;
};

void validate_pattern(const View& view, const std::string& pattern, std::size_t line) {
    if (pattern.size() != view.width || pattern.find_first_not_of("01x?") != pattern.npos) {
        fail(line, "expected " + std::to_string(view.width) + " pattern digits from 0, 1, x or ?");
    }
}

class Parser {
    Circuit c;
    ModuleBook modules;
    std::vector<Reference> probes;
    std::vector<UnboundPoint> points;
    std::vector<PendingWindow> windows;
    std::vector<PendingResponse> responses;
    std::vector<PendingSample> samples;

    void declare(const Tokens& t, std::size_t line) {
        if (t.size() < 3) fail(line, "incomplete " + t[0] + " declaration");
        Declaration d;
        d.output = selector(t[1]);
        d.line = line;
        if (d.output.width && (d.output.low || d.output.width == 1)) {
            fail(line, "declare a bus with a descending range [N:0], N >= 1");
        }
        if (t[0] == "input" || t[0] == "const") {
            if (t.size() != 3) fail(line, "expected " + t[0] + " NAME BITS");
            d.kind = t[0] == "input" ? Kind::input : Kind::constant;
            d.initial = t[2];
        } else if (t[0] == "clock") {
            if (t.size() != 3 && (t.size() != 5 || t[3] != "first")) {
                fail(line, "expected clock NAME LOW[/HIGH] [first NS]");
            }
            if (d.output.width) fail(line, "clock must be scalar");
            d.kind = Kind::clock;
            d.initial = "0";
            const std::string_view spec = t[2];
            const auto slash = spec.find('/');
            d.delay = parse_time(spec.substr(0, slash));
            if (!d.delay) fail(line, "clock low duration must be positive");
            if (slash != spec.npos) {
                d.fall_delay = parse_time(spec.substr(slash + 1));
                if (!d.fall_delay) fail(line, "clock high duration must be positive");
            }
            if (t.size() == 5) {
                d.first_rise = parse_time(t[4]);
                if (!d.first_rise) fail(line, "first clock edge must be positive");
            }
        } else if (t[0] == "rom") {
            d.kind = Kind::buf;
            d.op = Composite::rom;
            d.arity = 1;
            d.inputs[0] = selector(t[2]);
            memory_image(d, t, 3);
        } else if (t[0] == "ram") {
            if (t.size() < 10 || t[7] != "init") {
                fail(line, "expected ram Q READ_ADDR WRITE_ADDR DATA ENABLE CLOCK init WORD0 WORD1 ... [after NS]");
            }
            d.kind = Kind::buf;
            d.op = Composite::ram;
            d.arity = 3;
            for (unsigned i = 0; i < d.arity; ++i) d.inputs[i] = selector(t[i + 2]);
            d.write = std::make_shared<const WritePort>(selector(t[5]), selector(t[6]));
            memory_image(d, t, 8);
            if (d.repeats > 256 || d.words.size() > 256 || d.words.front().size() > 64) {
                fail(line, "RAM is limited to 256 words of 64 bits each");
            }
        } else if (t[0] == "dff") {
            if (t.size() < 6 || t[4] != "init") {
                fail(line, "expected dff Q DATA CLOCK init BITS [options]");
            }
            d.kind = Kind::dff;
            d.arity = 2;
            d.inputs[0] = selector(t[2]);
            d.inputs[1] = selector(t[3]);
            d.initial = t[5];
            register_options(d, t);
        } else {
            auto spec = std::find_if(std::begin(gates), std::end(gates),
                                     [&](const GateSpec& g) { return t[2] == g.name; });
            if (spec == std::end(gates)) fail(line, "unknown gate '" + t[2] + "'");
            d.kind = spec->kind;
            d.arity = spec->arity;
            d.op = spec->op;
            const bool shift = d.op == Composite::shl || d.op == Composite::shr || d.op == Composite::asr;
            parse_delay(d, t, 3 + d.arity + (shift ? 1 : 0));
            if (shift) d.shift = parse_time(t[4]);
            for (unsigned i = 0; i < d.arity; ++i) d.inputs[i] = selector(t[3 + i]);
        }
        if (d.initial.find_first_not_of("01x") != std::string::npos) {
            fail(line, "expected 0, 1 or x in initial value '" + d.initial + "'");
        }
        modules.add(std::move(d));
    }

public:
    void statement(const Tokens& t, std::size_t line) {
        const auto& op = t.front();
        if (op == "module" || op == "use" || op == "end") {
            modules.statement(t, line);
            return;
        }
        if (modules.in_body() && op != "const" && op != "gate" && op != "dff" && op != "rom" && op != "ram") {
            fail(line, "a module body allows only const, gate, dff, rom, ram and use");
        }
        if (op == "input" || op == "const" || op == "clock" || op == "gate" || op == "dff" || op == "rom" || op == "ram") {
            declare(t, line);
        } else if (op == "at" || op == "expect") {
            if (t.size() != 4) fail(line, "expected " + op + " NS NAME BITS");
            points.push_back({{line, selector(t[2])}, parse_time(t[1]), t[3], op == "at"});
        } else if (op == "always" || op == "eventually" || op == "known") {
            const auto condition = op == "known" ? Condition::known :
                (op == "always" ? Condition::always : Condition::eventually);
            const bool known = condition == Condition::known;
            if (t.size() != (known ? 4U : 5U)) {
                fail(line, "expected " + op + " START END SIGNAL" + (known ? "" : " PATTERN"));
            }
            const auto first = parse_time(t[1]), last = parse_time(t[2]);
            if (first > last) fail(line, "window start exceeds end");
            windows.push_back({condition, first, last, {line, selector(t[3])}, known ? "" : t[4]});
        } else if (op == "sampled" || op == "sample_known") {
            const bool known = op == "sample_known";
            const Id required = known ? 3 : 4;
            if (t.size() != required && (t.size() != required + 2 || t[required] != "when")) {
                fail(line, "expected " + op + " REGISTER TARGET" + (known ? "" : " PATTERN") + " [when GUARD]");
            }
            std::optional<Selector> guard;
            if (t.size() > required) guard = selector(t.back());
            samples.push_back({selector(t[1]), {line, selector(t[2])}, known ? "" : t[3], std::move(guard)});
        } else if (op == "respond") {
            if (t.size() != 7) fail(line, "expected respond EDGE TRIGGER MIN MAX TARGET PATTERN");
            Edge edge;
            if (t[1] == "rising") edge = Edge::rising;
            else if (t[1] == "falling") edge = Edge::falling;
            else if (t[1] == "change") edge = Edge::change;
            else fail(line, "expected rising, falling or change");
            const auto minimum = parse_time(t[3]), maximum = parse_time(t[4]);
            if (minimum > maximum) fail(line, "response minimum exceeds maximum");
            responses.push_back({edge, selector(t[2]), minimum, maximum,
                                 {line, selector(t[5])}, t[6]});
        } else if (op == "probe") {
            if (t.size() < 2) fail(line, "probe needs at least one signal");
            for (std::size_t i = 1; i < t.size(); ++i) probes.push_back({line, selector(t[i])});
        } else if (op == "until") {
            if (t.size() != 2 || c.until) fail(line, "expected a single until NS");
            c.until = parse_time(t[1]);
        } else {
            fail(line, "unknown statement '" + op + "'");
        }
    }

    void read(std::istream& in, Id& line, const std::string& library = {}) {
        const bool definitions_only = !library.empty();
        if (definitions_only) c.libraries.push_back({library, line});
        bool any = false;
        std::string raw;
        while (std::getline(in, raw)) {
            ++line;
            if (const auto comment = raw.find('#'); comment != std::string::npos) raw.resize(comment);
            std::istringstream words(raw);
            Tokens tokens;
            for (std::string word; words >> word;) tokens.push_back(std::move(word));
            if (tokens.empty()) continue;
            if (definitions_only && !modules.in_body() && tokens.front() != "module") {
                fail(line, "a library can contain only complete module definitions");
            }
            any = true;
            try {
                statement(tokens, line);
            } catch (const std::invalid_argument& e) {
                fail(line, e.what());
            }
        }
        if (in.bad() || !in.eof()) {
            throw std::runtime_error(definitions_only ? library + ": could not read library" : "could not read netlist");
        }
        if (definitions_only && !any) throw std::runtime_error(library + ": library contains no modules");
        modules.end_file();
    }

    std::string location(Id line) const { return c.location(line); }

    Circuit finish(std::span<const Image> images) {
        auto declarations = modules.expand();
        for (Id i = 0; i < declarations.size(); ++i) {
            const auto& d = declarations[i];
            const auto [it, fresh] = c.names.emplace(d.output.base, i);
            if (!fresh) {
                fail(d.line, "multiple drivers for '" + d.output.base + "' (first on " +
                     c.location(declarations[it->second].line) + ")");
            }
            if (d.kind == Kind::clock) c.has_clock = true;
        }
        if (declarations.empty()) throw std::runtime_error("empty netlist: no signals declared");
        apply_images(c, declarations, images);
        elaborate(c, declarations);
        modules.check_bindings(c);
        for (const auto& p : points) {
            try {
                c.add_point(c.base, p.drive, p.time, c.resolve(p.ref.name), p.value, p.ref.line, false);
            } catch (const std::invalid_argument& e) {
                fail(p.ref.line, e.what());
            }
        }
        for (const auto& w : windows) {
            try {
                auto view = c.resolve(w.target.name);
                if (w.condition != Condition::known) validate_pattern(view, w.pattern, w.target.line);
                c.windows.push_back({w.condition, w.first, w.last, std::move(view), w.pattern, w.target.line});
            } catch (const std::invalid_argument& e) {
                fail(w.target.line, e.what());
            }
        }
        for (const auto& r : responses) {
            try {
                const auto trigger = c.resolve(r.trigger);
                if (trigger.width != 1) fail(r.target.line, "response trigger must be one bit");
                auto view = c.resolve(r.target.name);
                validate_pattern(view, r.pattern, r.target.line);
                c.responses.push_back({r.edge, trigger.first, r.minimum, r.maximum, std::move(view),
                                       r.pattern, r.target.line});
            } catch (const std::invalid_argument& e) {
                fail(r.target.line, e.what());
            }
        }
        for (const auto& s : samples) {
            const Id line = s.target.line;
            try {
                auto anchor = c.resolve(s.anchor);
                if (c.nodes[anchor.first].kind != Kind::dff) fail(line, "sample register must select a DFF");
                auto target = c.resolve(s.target.name);
                if (!s.pattern.empty()) validate_pattern(target, s.pattern, line);
                Id guard = no_id;
                if (s.guard) {
                    auto enable = c.resolve(*s.guard);
                    if (enable.width != 1) fail(line, "sample guard must be one bit");
                    guard = enable.first;
                }
                c.samples.push_back({std::move(anchor), std::move(target), s.pattern, guard, line});
            } catch (const std::invalid_argument& e) {
                fail(line, e.what());
            }
        }
        c.order_events(c.base);
        if (probes.empty()) {
            for (const auto& d : declarations) {
                if (!d.internal) c.probes.push_back(c.resolve(d.output));
            }
        } else {
            std::vector<bool> seen(c.nodes.size());
            for (const auto& ref : probes) {
                try {
                    auto view = c.resolve(ref.name);
                    for (Id i = view.first; i < view.first + view.width; ++i) {
                        if (seen[i]) fail(ref.line, "duplicate probe '" + c.nodes[i].name + "'");
                        seen[i] = true;
                    }
                    c.probes.push_back(std::move(view));
                } catch (const std::invalid_argument& e) {
                    fail(ref.line, e.what());
                }
            }
        }
        compile(c);
        return std::move(c);
    }
};
} // namespace

bool valid_name(std::string_view name) {
    const auto letter = [](char c) {
        return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
    };
    return !name.empty() && name != "time_ns" && letter(name.front()) &&
           std::all_of(name.begin(), name.end(), [&](char c) {
               return letter(c) || (c >= '0' && c <= '9');
           });
}

Bit parse_bit(std::string_view token) {
    if (token == "0") return Bit::low;
    if (token == "1") return Bit::high;
    if (token == "x") return Bit::x;
    throw std::invalid_argument("expected 0, 1 or x, got '" + std::string(token) + "'");
}

Time parse_time(std::string_view token) {
    if (token.empty()) throw std::invalid_argument("missing unsigned 64-bit decimal");
    Time result = 0;
    const auto end = token.data() + token.size();
    auto [ptr, ec] = std::from_chars(token.data(), end, result);
    if (ec != std::errc{} || ptr != end) {
        throw std::invalid_argument("expected an unsigned 64-bit decimal, got '" +
                                    std::string(token) + "'");
    }
    return result;
}

SourcePosition Circuit::position(Id line) const {
    const auto end = std::lower_bound(libraries.begin(), libraries.end(), line,
                                      [](const auto& file, Id n) { return file.offset < n; });
    const auto index = static_cast<Id>(end - libraries.begin());
    return {index, line - (index ? libraries[index - 1].offset : 0)};
}

std::string Circuit::location(Id line) const {
    const auto pos = position(line);
    const auto prefix = pos.library ? libraries[pos.library - 1].path + ":" : std::string{};
    return prefix + "line " + std::to_string(pos.line);
}

Circuit parse(std::istream& in, std::span<const Image> images, std::span<const std::string> libraries) {
    Parser parser;
    Id line = 0;
    try {
        parser.read(in, line);
        for (const auto& path : libraries) {
            std::ifstream file(path);
            if (!file) throw std::runtime_error("cannot open module library '" + path + "'");
            parser.read(file, line, path);
        }
        return parser.finish(images);
    } catch (const SourceError& error) {
        throw std::runtime_error(parser.location(error.line) + ": " + error.reason);
    }
}

void Circuit::order_events(Stimulus& events) const {
    order_points(events.drives, *this, events.vector_file, "drive");
    order_points(events.checks, *this, events.vector_file, "expect");
}

Time Circuit::horizon(const Stimulus& events, std::optional<Time> override_time) const {
    const auto& [drives, checks, vector_file] = events;
    auto requested = override_time ? override_time : until;
    if (!requested && has_clock && !vector_file && windows.empty()) {
        throw std::runtime_error("periodic clocks require 'until NS' or --until NS");
    }
    Time end = requested.value_or(std::max(drives.empty() ? Time{0} : drives.back().time,
                                           checks.empty() ? Time{0} : checks.back().time));
    for (const auto& w : windows) {
        if (requested && w.last > end) fail(w.line, "check window extends beyond the simulation horizon");
        end = std::max(end, w.last);
    }
    if (!flips.empty()) {
        if (requested && flips.back().time > end) {
            throw std::runtime_error("--flip lies beyond the simulation horizon");
        }
        end = std::max(end, flips.back().time);
    }
    if (!checks.empty() && checks.back().time > end) {
        const auto& p = checks.back();
        const auto origin = p.from_vectors ? *vector_file + ":" : std::string{};
        throw std::runtime_error(origin + "line " + std::to_string(p.line) +
                                 ": expect lies beyond the simulation horizon");
    }
    return end;
}
} // namespace ew
