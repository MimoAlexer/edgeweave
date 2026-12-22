// Shared, immutable circuit description. All times are integral nanoseconds.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <istream>
#include <limits>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace ew {
using Time = std::uint64_t;
using Id = std::size_t;
constexpr Id no_id = std::numeric_limits<Id>::max();

enum class Bit : char { low = '0', high = '1', x = 'x' };
constexpr char digit(Bit bit) { return static_cast<char>(bit); }
constexpr Bit invert(Bit bit) {
    return bit == Bit::x ? bit : (bit == Bit::low ? Bit::high : Bit::low);
}

enum class Kind { input, constant, clock, dff, buf, inv, land, lor, lxor, nand, nor, xnor, mux };
constexpr bool is_gate(Kind k) {
    return k != Kind::input && k != Kind::constant && k != Kind::clock && k != Kind::dff;
}

struct Node {
    std::string name;
    Kind kind{};
    std::size_t line{};
    std::array<Id, 3> args{};
    unsigned arity = 0;
    Bit initial = Bit::x, reset_value = Bit::x;
    bool falling = false, transport = false;
    Id enable = no_id, reset = no_id;
    Time delay = 0;  // clock low duration, DFF latency or gate rise delay
    Time fall_delay = 0;  // clock high duration or gate fall delay, zero means equal to delay
    std::size_t rank = 0;

    Time fall() const { return fall_delay ? fall_delay : delay; }
    Time maximum_delay() const { return fall_delay > delay ? fall_delay : delay; }
    Time propagation(Bit target) const {
        if (target == Bit::high) return delay;
        if (target == Bit::low) return fall();
        return delay < fall() ? delay : fall();
    }

    // A shared data/control net is reported once, in D, EN, RESET order.
    std::array<Id, 3> capture_inputs() const { return {args[0], enable, reset}; }
    std::string_view pin_name(Id signal) const {
        if (signal == args[0]) return ".D";
        return signal == enable ? ".EN" : ".RESET";
    }
};

struct Point {
    Time time;
    Id signal;
    Bit value;
    std::size_t line;
    bool from_vectors = false;
};

constexpr std::size_t max_word_bits = 65536;

// width == 0 describes a bare name. Explicit selectors have a positive
// width and a zero-based low bit. Text and trace cells are MSB first.
struct Selector {
    std::string base;
    std::size_t low = 0, width = 0;
    std::string lane(std::size_t offset) const;
    std::string label() const;
};
Selector selector(std::string_view text);
std::vector<std::string> parse_names(std::string_view text, std::string_view option = "--signals");

struct View {
    std::string name;
    Id first;
    std::size_t width;
};

enum class Condition { always, eventually, known };

struct Window {
    Condition condition;
    Time first, last;
    View target;
    std::string pattern;
    std::size_t line;
};

enum class Edge { rising, falling, change };

constexpr bool triggered(Edge edge, Bit before, Bit after) {
    if (edge == Edge::change) return before != after;
    if (edge == Edge::rising) return before == Bit::low && after == Bit::high;
    return before == Bit::high && after == Bit::low;
}

// A DFF word shares a single clock and polarity across all its lanes.
// Its first selected bit identifies one sampling event for the rule.
struct SampleRule {
    View anchor, target;
    std::string pattern; // empty requires every bit to be known
    Id guard, line;
};

enum class SampleFailure { mismatch, unknown_guard, no_sample };

struct Response {
    Edge edge;
    Id trigger;
    Time minimum, maximum;
    View target;
    std::string pattern;
    std::size_t line;
};

bool matches(const View& target, std::string_view pattern, std::span<const Bit> values);

// Each RAM has a visible read port and a contiguous, row-major set
// of register bits used as capture endpoints by structural reports.
struct Bank {
    Id first_cell;
    std::size_t depth, width;
    Id write_address, enable, clock;
};

// Vector scenarios share a compiled circuit and immutable assertions.
// Only point drives and point checks vary from one scenario to the next.
struct Stimulus {
    std::vector<Point> drives;
    std::vector<Point> checks;
    std::optional<std::string> vector_file;
};

struct Image {
    std::string name, path;
};

struct LibrarySource {
    std::string path;
    Id offset;  // number of preceding lines across the main file and earlier libraries
};

struct SourcePosition {
    Id library; // one-based, zero for the main file
    Id line;
};

struct ClockShape {
    Time low, high, first;

    // A positive low and high duration may sum to more than the full
    // simulation horizon. No complete period then fits in any interval.
    Time periods(Time span) const {
        if (!low || high > std::numeric_limits<Time>::max() - low) return 0;
        return span / (low + high);
    }
    bool operator==(const ClockShape&) const = default;
};

struct Flip {
    Time time;
    Id signal;
};

struct Circuit {
    // Store only explicit first-edge offsets. With no override, a clock's
    // first rise follows any sweep of its low duration.
    std::unordered_map<Id, Time> clock_starts;
    ClockShape clock_shape(Id id) const {
        const auto& n = nodes[id];
        const auto it = clock_starts.find(id);
        return {n.delay, n.fall(), it == clock_starts.end() ? n.delay : it->second};
    }
    std::vector<std::string> image_files;
    std::vector<LibrarySource> libraries;
    SourcePosition position(Id line) const;
    std::string location(Id line) const;
    std::vector<View> signals, probes;
    std::unordered_map<std::string, Id> names;
    std::vector<Node> nodes;
    std::unordered_map<Id, Bank> banks; // indexed by first bit of the read port
    std::vector<std::vector<Id>> fanout;    // combinational consumers only
    std::vector<std::vector<Id>> triggered; // DFFs and RAM port IDs by clock source
    Stimulus base;
    std::vector<Flip> flips; // ordered (time, storage bit) pairs, shared across suite cases
    std::vector<Window> windows;
    std::vector<Response> responses;
    std::vector<SampleRule> samples;

    std::optional<Time> until;
    bool has_clock = false;

    bool has_timed_stimulus() const {
        return !flips.empty() || !base.drives.empty() || !base.checks.empty() || !windows.empty() || !responses.empty();
    }
    bool has_stimulus() const { return has_timed_stimulus() || !samples.empty(); }

    View resolve(const Selector& ref) const;
    Id visible_count() const { return signals.back().first + signals.back().width; }
    std::vector<Id> endpoints(const std::vector<std::string>& selected, bool registers) const;
    void add_point(Stimulus& events, bool drive, Time time, const View& view, std::string_view value,
                   std::size_t line, bool external) const;
    void order_events(Stimulus& events) const;
    Time horizon(const Stimulus& events, std::optional<Time> override_time = {}) const;
};

Time parse_time(std::string_view token);
bool valid_name(std::string_view name);
Bit parse_bit(std::string_view token);
// Append, sort and validate actions. Return expectation columns in file order.
std::vector<View> load_vectors(const Circuit& c, Stimulus& events, const std::string& path);
Circuit parse(std::istream& in, std::span<const Image> images = {},
              std::span<const std::string> libraries = {});

struct Stats {
    std::uint64_t slots = 0, gate_evals = 0, captures = 0, cancellations = 0, retractions = 0;
    std::uint64_t checks = 0, failures = 0, triggers = 0, ram_samples = 0;
    std::size_t peak_pending = 0;
    std::uint64_t flips = 0, unknown_flips = 0;
};

struct Observer {
    virtual ~Observer() = default;
    // Only called on slots with actual captures, after primary and timed
    // writes settle but before registers sample. Ordinary traces omit it.
    virtual void before_capture(Time, std::span<const Bit>, std::span<const Id>, std::span<const Id>) {}
    // touched includes each net written at this time at most once. At t=0
    // all nets must be observed, regardless of whether they were written.
    virtual void frame(Time time, std::span<const Bit> values, std::span<const Id> touched) = 0;
    virtual void mismatch(const Point& expected, Bit actual) = 0;
    virtual void failed_window(const Window& check, Time time, std::span<const Bit> values) = 0;
    virtual void failed_sample(const SampleRule& rule, Time time, std::span<const Bit> values,
                               SampleFailure reason) = 0;
    virtual void failed_response(const Response& rule, Time time, std::optional<Time> trigger) = 0;
};

Stats simulate(const Circuit& circuit, const Stimulus& events, Time until, Observer& out,
               std::optional<std::uint64_t> max_slots = {},
               std::optional<std::uint64_t> max_work = {});
} // namespace ew
