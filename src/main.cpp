#include "model.hpp"
#include "asm8.hpp"
#include "basins.hpp"
#include "campaign.hpp"
#include "storage.hpp"
#include "delays.hpp"
#include "trace.hpp"
#include "observe.hpp"
#include "timing.hpp"
#include "table.hpp"
#include "histories.hpp"
#include "suite.hpp"
#include "waveform.hpp"

#include <algorithm>
#include <csignal>
#include <fstream>
#include <iostream>
#include <stdexcept>

namespace {
constexpr auto help = R"(Edgeweave | event-driven digital logic simulator
Usage:
  edgeweave check FILE [--storage] [--set INPUT=BITS] [--state BITS] [--flip NS:MASK] [--vectors CSV] [--signals a,b] [--delay ...] [--case INDEX]
  edgeweave run FILE [--set INPUT=BITS] [--state BITS] [--flip NS:MASK] [--vectors CSV] [--observe CSV] [--until NS] [--vcd PATH] [--stats] [--quiet] [--max-slots N]
                [--signals a,b] [--delay ...] [--case INDEX]
  edgeweave sweep FILE --delay SIGNAL=START:STOP[:STEP] [--delay ...] [--signals a,b]
                  [--vectors CSV] [--from NS] [--until NS] [--min-pulse NS] [--reject-x]
                  [--max-cases N] [--max-slots N] [--only-failures] [--quiet] [--stats]
  edgeweave suite FILE VECTORS.csv [MORE.csv ...] [--jobs N] [--until NS] [--delay ...] [--case INDEX]
                  [--max-slots N] [--quiet] [--stats]
  edgeweave compare EXPECTED ACTUAL [--signals a,b] [--from NS] [--until NS]
                    [--quiet] [--stats]
  edgeweave sample TRACE [--signals a,b] [--from NS] [--until NS] [--relative]
                    [--every NS | --clock NAME [--edge rising|falling|change] [--before]]
                    [--when NAME] [--max-rows N] [--quiet] [--stats]
  edgeweave wave TRACE [--signals a,b] [--from NS] [--until NS] [--width N] [--quiet] [--stats]
  edgeweave activity TRACE [--signals a,b] [--from NS] [--until NS]
                     [--reject-x] [--min-pulse NS] [--quiet] [--stats]
  edgeweave campaign FILE --times START[:END[:STEP]] [--bits a,b] [--signals y,z]
                     [--vectors CSV] [--until NS] [--delay ...] [--case INDEX]
                     [--fail-on-difference] [--fail-on-check] [--detect-within NS]
                     [--minimum-samples | --distinguish [--pair-scope SCOPE] [--require-unique] [--max-pairs N]] [--max-intervals N]
                     [--max-trials N] [--max-slots N] [--max-work N] [--max-changes N] [--quiet] [--stats]
  edgeweave switching FILE [--signals a,b | --gates] [--group kind|node|total] [--both-phases]
                      [--vectors CSV] [--from NS] [--until NS] [--delay ...] [--case INDEX]
                      [--window NS [--peak-budget N] [--max-window-entries N]]
                      [--reject-x] [--budget N] [--top N] [--max-slots N] [--quiet] [--stats]
  edgeweave basins FILE [--set INPUT=BITS] [--states | --cycles | --orbit BITS|initial | --upsets BITS|initial | --replay-upset SOURCE:FLIPPED]
                   [--weight N] [--details] [--recover-within N] [--max-trials N]
                   [--converge BITS] [--max-states N] [--max-work N] [--quiet] [--stats]
  edgeweave reach FILE --target NAME=PATTERN [--target ...] [--inputs a,b | --fixed]
                  [--ternary] [--depth N] [--max-cases N] [--max-states N]
                  [--max-transitions N] [--quiet] [--stats]
  edgeweave histories FILE --depth N [--inputs a,b | --fixed] [--ternary]
                      [--max-cases N] [--max-states N] [--max-transitions N] [--quiet] [--stats]
  edgeweave verify FILE [--cover] [--inputs a,b | --fixed] [--ternary] [--depth N]
                   [--max-cases N] [--max-states N] [--max-transitions N] [--quiet] [--stats]
  edgeweave faults FILE [[--inputs a,b] [--ternary] | --vectors CSV] [--signals y,z] [--sites x,y]
                  [--max-cases N]
                  [--compact | --minimum | --only-undetected] [--fail-on-undetected] [--max-work N] [--quiet] [--stats]
  edgeweave xprop FILE [--inputs a,b] [--signals y,z] [--max-cases N]
                 [--examples | --replay] [--limit N] [--fail-on-loss] [--quiet] [--stats]
  edgeweave truth FILE [--inputs a,b] [--signals y,z] [--ternary] [--max-cases N]
                  [--quiet] [--stats]
  edgeweave equiv LEFT.ew RIGHT.ew [--inputs a,b] [--signals y,z] [--ternary]
                  [--max-cases N] [--limit N] [--replay] [--quiet] [--stats]
  edgeweave equiv LEFT.ew RIGHT.ew --clocked [--inputs a,b | --fixed] [--signals y,z]
                  [--depth N] [--ternary] [--max-cases N] [--max-states N]
                  [--max-transitions N] [--replay] [--quiet] [--stats]
  edgeweave cone FILE [--signals a,b] [--fanout] [--captures] [--through-registers]
                 [--depth N] [--max-nodes N] [--format dot|json] [--quiet] [--stats]
  edgeweave timing FILE [--signals a,b] [--captures] [--edges] [--budget NS] [--top N] [--quiet] [--stats]
                   [--delay ...] [--case INDEX]
  edgeweave capture FILE --register Q [--signals a,b] [--phase all|prior|sample|settled]
                   [--only-hidden] [--fail-on-hidden] [--vectors CSV] [--from NS] [--until NS]
                   [--delay ...] [--case INDEX] [--max-slots N] [--quiet] [--stats]
  edgeweave margins FILE [--signals q1,q2] [--setup NS] [--hold NS] [--reject-x]
                   [--allow-incomplete] [--only-failures] [--vectors CSV] [--until NS]
                   [--delay ...] [--case INDEX] [--max-slots N] [--quiet] [--stats]
  edgeweave crossings FILE [--from CLOCK] [--to CLOCK] [--signals q1,q2]
                      [--min-stages N] [--fail-on-crossing] [--quiet] [--stats]
  edgeweave asm8 PROGRAM.asm
  edgeweave disasm8 IMAGE.hex
  edgeweave --help | --version

Use - for either FILE or CSV to read standard input. check validates without running.
Repeat --library PATH after the design file(s) to load module definitions on any netlist command.
equiv loads shared libraries on both sides and accepts --left-library and --right-library.
--observe CSV checks a passive time_ns,expect.NAME schedule alongside run's stimulus.
--vectors CSV adds timed input drives and expected probe values from a CSV file.
--image NAME=PATH overlays ROM or RAM words in check, run, suite, sweep, truth, faults, xprop, reach, basins, timing, margins, capture, switching, campaign, cone or crossings.
Repeat for distinct memories. equiv accepts --left-image and --right-image.
run emits CSV at time zero and on probe changes. --quiet suppresses CSV.
On run/check, --signals overrides the probe list. On run/check/suite/timing/margins/capture/switching/campaign,
repeat --delay SIGNAL=NS for fixed overrides or use sweep ranges with --case INDEX.
check --storage lists the packed bit order and initial values of registers and RAM.
Use --set INPUT=BITS and --state BITS with check, run, suite, sweep, capture, margins,
switching, campaign, reach, histories or verify. Clocked equiv accepts --left-state BITS and --right-state BITS.
--flip NS:MASK or --flip NS:BIT[+BIT...] inverts stored bits just after capture, once.
Repeat for more times. Use with check, run, suite, sweep, capture, margins and switching.
--until overrides the inclusive end time. --stats reports work on stderr.
--vcd saves the probed signals as a waveform. --max-slots caps distinct times.

Modules: module NAME IN... -> OUT...  (finish with end)
         use INSTANCE NAME ARG... -> RESULT...

Words use MSB-first 0/1/x strings, e.g. input a[3:0] 0011 or const one 1. Select a[0] or a[3:1].
Gates: BUF NOT AND OR XOR NAND NOR XNOR MUX ADD SUB MUL MULH SMULH UMUL SMUL
       EQ LT LE SLT SLE CAT SHL SHR ASR.
Gate and memory read delay: after NS or after RISE/FALL, optionally followed by inertial or transport.
ROM: rom NAME ADDRESS WORD0 WORD1 ... [after NS]
RAM: ram Q READ_ADDR WRITE_ADDR DATA ENABLE CLOCK init WORD0 WORD1 ... [after NS]
Use fill DEPTH BITS in place of inline words for uniform initial memory.
Clocks: clock NAME LOW[/HIGH] [first NS]. Use --delay NAME.low=NS, NAME.high=NS or NAME.first=NS.
DFFs: dff Q D CLK init BITS [edge rising|falling] [enable EN] [reset R BITS] [after NS]

Checks: expect NS NAME BITS, always|eventually START END NAME PATTERN, known START END NAME.
        respond rising|falling|change TRIGGER MIN MAX TARGET PATTERN
        sampled REGISTER TARGET PATTERN [when GUARD], sample_known REGISTER TARGET [when GUARD]

Example:
  input d 1
  clock clk 5
  dff q d clk init 0
  gate nq NOT q
  probe clk q nq
  expect 5 q 1
  until 10

asm8 and disasm8 translate programs for examples/cpu.ew. Use - for stdin.
sweep varies propagation delays or clock waveforms and measures each signal.
suite runs independent vector files and prints one summary row per scenario.
compare reports inclusive mismatch intervals. Trace inputs may be CSV or binary-value VCD.
sample extracts changes, fixed intervals or clock edges as CSV.
wave draws a text waveform. A mixed column retains evidence of short pulses.
activity measures level occupancy, edges and complete pulse widths.
campaign compares each one-bit storage upset with the clean settled trace through the horizon.
--minimum-samples emits a shortest passive detection schedule for run --observe.
--distinguish minimizes observations preserving every separable pair including the clean run.
--pair-scope chooses all, bit, time, known-bit or known-time. Clean comparisons are always included.
--require-unique fails after the schedule if even one pair cannot be separated.
--detect-within requires a known opposite on a selected bit within N ns in every trial.
switching counts bit and pin transitions after the settled --from baseline through --until.
--both-phases includes sample values. --budget limits known 0-to-1 and 1-to-0 bit transitions.
--reject-x fails on any selected unknown bit, including at the baseline.
--window NS finds the earliest busiest sliding interval. --peak-budget tests the joint peak.
basins finds all recurrent cycles of a fixed-input synchronous circuit and their transient states.
--converge requires every binary start to reach a given fixed point. --set overrides an input.
Basins and orbits analyze complete cycles regardless of the run horizon set by until.
--upsets flips storage bits at each phase of the selected cycle. --weight sets the number
of simultaneous flips (default 1). --recover-within requires exact phase recovery in N steps.
--replay-upset runs clean and disturbed event simulations for a pair from --details.
reach finds a shortest input sequence to a joint target in a synchronous circuit.
histories counts passing, uncovered and failed input histories at each active edge.
verify checks sampled rules over reachable transitions and emits a shortest failing replay.
verify --cover finds a shortest passing replay that enables every rule in one run.
faults counts definite single stuck-at detections. --compact emits a replayable covering set.
--minimum finds a smallest covering set or stops with an error if the search exceeds --max-work.
With --vectors, grade the checked bits at each time or select observations with --signals.
xprop measures unnecessary x values against the consensus of all binary completions.
truth emits replayable vectors for zero-delay combinational circuits (default limit 65536).
equiv compares both designs over the same assignments. --replay emits failing vectors.
equiv --clocked compares synchronous designs and finds a shortest differing sequence.
cone walks drivers or loads and writes pin-labeled DOT or JSON.
timing reports the longest structural delay to each selected endpoint. --edges separates rise and fall.
capture shows values before a slot, at register sampling and after updates settle.
margins measures setup and hold gaps at each data and control pin using both settle phases.
crossings lists register pairs connected across different clock sources.
Exit codes: 0 success, 1 failed checks, differences or missed targets, 2 invalid input or execution error.
)";

// Keep netlist loading flags separate from simulation and analysis flags.
// In a suite, a literal -- switches all remaining tokens to path operands.
struct InputFiles {
    std::optional<std::string> state;
    std::vector<std::string> fixed, flips;
    std::vector<ew::Image> images;
    std::vector<std::string> libraries;
};

struct Bindings {
    InputFiles first, second;
    ew::Replay replay;
};

Bindings bindings(int& argc, char** argv) {
    Bindings settings;
    if (argc < 3) return settings;
    const std::string_view command = argv[1];
    const bool pair = command == "equiv";
    const bool replay = command == "check" || command == "run" || command == "timing" ||
                        command == "suite" || command == "margins" || command == "capture" || command == "switching" ||
                        command == "campaign";
    if (!pair && !replay && command != "basins" && command != "truth" && command != "cone" &&
        command != "reach" && command != "histories" && command != "verify" && command != "faults" && command != "xprop" && command != "sweep" && command != "crossings") return settings;
    const bool can_flip = (replay && command != "timing" && command != "campaign") || command == "sweep";
    const bool seedable = can_flip || command == "campaign" ||
                          command == "reach" || command == "verify" || command == "histories";
    const int start = pair ? 4 : 3;
    if (argc <= start) return settings;
    int out = start;
    bool positional = false;
    for (int i = start; i < argc; ++i) {
        const std::string_view arg = argv[i];
        if (arg == "--") positional = true;
        if (!positional && ((seedable && (arg == "--state" || arg == "--set")) ||
                            (can_flip && arg == "--flip") ||
                            (pair && (arg == "--left-state" || arg == "--right-state")))) {
            if (++i == argc || std::string_view(argv[i]).starts_with("--")) {
                throw std::invalid_argument("missing value for " + std::string(arg));
            }
            auto& side = arg == "--right-state" ? settings.second : settings.first;
            if (arg == "--set") side.fixed.emplace_back(argv[i]);
            else if (arg == "--flip") side.flips.emplace_back(argv[i]);
            else {
                if (side.state) throw std::invalid_argument("duplicate " + std::string(arg));
                side.state = argv[i];
            }
            continue;
        }
        if (!positional && (arg == "--library" ||
                            (pair && (arg == "--left-library" || arg == "--right-library")))) {
            const std::string_view path = i + 1 < argc ? argv[++i] : "";
            if (path.empty() || path == "-" || path.starts_with("--")) {
                throw std::invalid_argument(std::string(arg) + " needs a file path");
            }
            if (arg != "--right-library") settings.first.libraries.emplace_back(path);
            if (pair && arg != "--left-library") settings.second.libraries.emplace_back(path);
            continue;
        }
        if (!positional && replay && (arg == "--delay" || arg == "--case")) {
            if (i + 1 == argc || std::string_view(argv[i + 1]).starts_with("--")) {
                throw std::invalid_argument("missing value for " + std::string(arg));
            }
            if (arg == "--delay") settings.replay.specs.emplace_back(argv[++i]);
            else if (!settings.replay.index) settings.replay.index = ew::parse_time(argv[++i]);
            else throw std::invalid_argument("duplicate --case");
            continue;
        }
        if (positional || (pair ? (arg != "--left-image" && arg != "--right-image") : arg != "--image")) {
            argv[out++] = argv[i];
            // Preserve option/value pairs. Treat unfamiliar switches as
            // value-taking so removing a binding can never attach an
            // unrelated path to --vcd or any other output option.
            const bool toggle = arg == "--states" || arg == "--cycles" || arg == "--details" || arg == "--storage" ||
                                arg == "--both-phases" || arg == "--gates" ||
                                arg == "--quiet" || arg == "--stats" || arg == "--captures" ||
                                arg == "--fail-on-crossing" || arg == "--ternary" || arg == "--replay" ||
                                arg == "--fanout" || arg == "--through-registers" || arg == "--fixed" ||
                                arg == "--clocked" || arg == "--cover" || arg == "--examples" || arg == "--fail-on-loss" ||
                                arg == "--only-failures" || arg == "--reject-x" || arg == "--edges" ||
                                arg == "--compact" || arg == "--minimum" || arg == "--only-undetected" || arg == "--fail-on-undetected" ||
                                arg == "--distinguish" || arg == "--require-unique" ||
                                arg == "--minimum-samples" || arg == "--fail-on-difference" || arg == "--fail-on-check" ||
                                arg == "--allow-incomplete" || arg == "--only-hidden" || arg == "--fail-on-hidden";
            if (!positional && arg.starts_with("--") && !toggle) {
                if (i + 1 == argc || std::string_view(argv[i + 1]).starts_with("--")) {
                    throw std::invalid_argument("missing value for " + std::string(arg));
                }
                argv[out++] = argv[++i];
            }
            continue;
        }
        const std::string_view spec = i+1 < argc ? argv[++i] : "";
        const auto equals = spec.find('=');
        const auto name = spec.substr(0, equals);
        if (equals == spec.npos || !ew::valid_name(name) || equals + 1 == spec.size() ||
            spec.substr(equals + 1) == "-") {
            throw std::invalid_argument(std::string(arg) + " needs NAME=PATH with a file path");
        }
        auto& list = arg == "--right-image" ? settings.second.images : settings.first.images;
        list.push_back({std::string(name), std::string(spec.substr(equals + 1))});
    }
    argc = out;
    argv[out] = nullptr;
    return settings;
}

struct Options {
    std::string path;
    std::optional<std::string> vcd, vectors, observe;
    std::vector<std::string> signals;
    std::optional<ew::Time> until, max_slots;
    bool check = false, stats = false, quiet = false, storage = false;
};

Options arguments(int argc, char** argv) {
    if (argc < 3) throw std::runtime_error("expected check FILE or run FILE (see --help)");
    const std::string_view command = argv[1];
    Options opts;
    opts.check = command == "check";
    if (!opts.check && command != "run") throw std::runtime_error("unknown command: " + std::string(command));
    opts.path = argv[2];
    for (int i = 3; i < argc; ++i) {
        const std::string arg = argv[i];
        auto value = [&]() -> std::string {
            if (++i >= argc || std::string_view(argv[i]).starts_with("--")) {
                throw std::runtime_error("missing value for " + arg);
            }
            return argv[i];
        };
        if (arg == "--vectors" && !opts.vectors) opts.vectors = value();
        else if (arg == "--signals" && opts.signals.empty()) opts.signals = ew::parse_names(value());
        else if (arg == "--storage" && opts.check && !opts.storage) opts.storage = true;
        else if (opts.check) throw std::runtime_error("unknown or duplicate check argument '" + arg + "'");
        else if (arg == "--stats" && !opts.stats) opts.stats = true;
        else if (arg == "--quiet" && !opts.quiet) opts.quiet = true;
        else if (arg == "--observe" && !opts.observe) opts.observe = value();
        else if (arg == "--vcd" && !opts.vcd) opts.vcd = value();
        else if (arg == "--until" && !opts.until) opts.until = ew::parse_time(value());
        else if (arg == "--max-slots" && !opts.max_slots) {
            opts.max_slots = ew::parse_time(value());
            if (!*opts.max_slots) throw std::runtime_error("--max-slots must be positive");
        } else {
            throw std::runtime_error("unknown or duplicate argument '" + arg + "'");
        }
    }
    if (opts.observe == "-" && (opts.vectors == "-" || opts.path == "-")) {
        throw std::runtime_error("only one of netlist, vectors and observations may use stdin");
    }
    if (opts.vectors == "-" && opts.path == "-") {
        throw std::runtime_error("netlist and vectors cannot both use stdin");
    }
    return opts;
}

ew::Circuit load(const std::string& path, const InputFiles& files) {
    std::ifstream file;
    if (path != "-") {
        file.open(path);
        if (!file) throw std::runtime_error("cannot open netlist");
    }
    auto circuit = ew::parse(path == "-" ? std::cin : file, files.images, files.libraries);
    ew::set_inputs(circuit, files.fixed);
    if (files.state) ew::set_state(circuit, ew::storage_order(circuit), *files.state);
    ew::schedule_flips(circuit, files.flips);
    return circuit;
}

ew::Circuit configured(const std::string& path, const Bindings& settings, bool stats = false) {
    auto c = load(path, settings.first);
    settings.replay.apply(c, stats);
    return c;
}

int finish_stdout() {
    if (!std::cout.flush()) throw std::runtime_error("could not finish writing stdout");
    return 0;
}

int run(const Options& opts, const Bindings& settings) {
    auto circuit = configured(opts.path, settings, opts.stats);
    ew::select_probes(circuit, opts.signals);
    auto& events = circuit.base;
    if (opts.vectors) ew::load_vectors(circuit, events, *opts.vectors);
    if (opts.check) {
        if (circuit.until) (void)circuit.horizon(events);
        if (opts.storage) {
            const auto order = ew::storage_order(circuit);
            std::cout << "offset,bit,initial\n";
            for (ew::Id i = 0; i < order.size(); ++i) {
                const auto& n = circuit.nodes[order[i]];
                std::cout << i << ',' << n.name << ',' << ew::digit(n.initial) << '\n';
            }
            return finish_stdout();
        }
        std::cout << "ok: " << circuit.signals.size() << " signals, " << circuit.probes.size()
                  << " probes, " << events.checks.size() + circuit.windows.size() << " expectations, "
                  << circuit.responses.size() << " response rules";
        if (!circuit.samples.empty()) std::cout << ", " << circuit.samples.size() << " sample rules";
        if (!circuit.flips.empty()) std::cout << ", " << circuit.flips.size() << " storage flips";
        std::cout << '\n';
        return finish_stdout();
    }
    const auto end = circuit.horizon(events, opts.until);
    std::optional<ew::ObservationSeries> observations;
    ew::ObservationStats totals;
    if (opts.observe) {
        if (opts.vcd) ew::protect_vcd_input(*opts.observe, *opts.vcd, "observation schedule");
        observations = ew::read_observations(circuit, *opts.observe, end);
    }
    ew::Trace trace(circuit, events, opts.path, !opts.quiet, opts.vcd, std::cerr);
    const auto stats = observations
        ? ew::simulate_observed(circuit, events, end, trace, opts.max_slots, *observations, totals)
        : ew::simulate(circuit, events, end, trace, opts.max_slots);
    trace.finish(end);
    if (opts.stats) {
        std::cerr << "until_ns=" << end << " slots=" << stats.slots
                  << " gate_evals=" << stats.gate_evals << " captures=" << stats.captures
                  << " ram_samples=" << stats.ram_samples
                  << " cancellations=" << stats.cancellations
                  << " retractions=" << stats.retractions
                  << " peak_pending=" << stats.peak_pending << " triggers=" << stats.triggers
                  << " checks=" << stats.checks
                  << " failures=" << stats.failures;
        if (observations) {
            std::cerr << " samples=" << observations->samples.size() << " observed_bits=" << totals.checks
                      << " observation_failures=" << totals.failures << " opposites=" << totals.opposites;
            if (totals.first_opposite) std::cerr << " first_opposite_ns=" << *totals.first_opposite;
        }
        if (stats.flips) std::cerr << " flips=" << stats.flips << " unknown_flips=" << stats.unknown_flips;
        std::cerr << '\n';
    }
    if (stats.failures) {
        std::cerr << stats.failures << " of " << stats.checks << " expectations failed\n";
        return 1;
    }
    return 0;
}
} // namespace

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    std::signal(SIGPIPE, SIG_IGN);
    std::optional<Options> opts;
    try {
        if (argc == 2 && std::string_view(argv[1]) == "--help") {
            std::cout << help;
            return finish_stdout();
        }
        if (argc == 2 && std::string_view(argv[1]) == "--version") {
            std::cout << "edgeweave " EDGEWEAVE_VERSION "\n";
            return finish_stdout();
        }
        if (argc >= 2 && (std::string_view(argv[1]) == "asm8" || std::string_view(argv[1]) == "disasm8")) {
            if (argc != 3) throw std::invalid_argument(std::string(argv[1]) + " expects one input path");
            opts.emplace().path = argv[2];
            std::ifstream file;
            if (opts->path != "-") {
                file.open(opts->path);
                if (!file) throw std::runtime_error("cannot open program");
            }
            std::istream& input = opts->path == "-" ? std::cin : file;
            std::cout << (std::string_view(argv[1]) == "asm8" ? ew::assemble8(input) : ew::disassemble8(input));
            return finish_stdout();
        }
        const auto settings = bindings(argc, argv);
        if (argc >= 2 && std::string_view(argv[1]) == "campaign") {
            if (argc < 3) throw std::runtime_error("campaign requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::campaign(configured(opts->path, settings), opts->path, argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "switching") {
            if (argc < 3) throw std::runtime_error("switching requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::switching(configured(opts->path, settings), opts->path, argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "capture") {
            if (argc < 3) throw std::runtime_error("capture requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::capture(configured(opts->path, settings), opts->path, argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "margins") {
            if (argc < 3) throw std::runtime_error("margins requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::margins(configured(opts->path, settings), opts->path, argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "sweep") {
            if (argc < 3) throw std::runtime_error("sweep requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::sweep(load(opts->path, settings.first), opts->path, argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "suite") {
            if (argc < 4) throw std::runtime_error("suite requires a netlist and at least one vector file");
            const auto scenarios = ew::suite_options(argv[2], argc - 3, argv + 3);
            opts.emplace().path = argv[2];
            return ew::suite(configured(opts->path, settings), opts->path, scenarios);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "compare") {
            if (argc < 4) throw std::runtime_error("compare requires two trace paths");
            return ew::compare(argv[2], argv[3],
                               ew::wave_options(argc - 4, argv + 4, ew::WaveCommand::compare));
        }
        if (argc >= 2 && std::string_view(argv[1]) == "sample") {
            if (argc < 3) throw std::runtime_error("sample requires a trace path");
            return ew::sample(argv[2], ew::wave_options(argc - 3, argv + 3, ew::WaveCommand::sample));
        }
        if (argc >= 2 && std::string_view(argv[1]) == "wave") {
            if (argc < 3) throw std::runtime_error("wave requires a trace path");
            return ew::wave(argv[2], ew::wave_options(argc - 3, argv + 3, ew::WaveCommand::wave));
        }
        if (argc >= 2 && std::string_view(argv[1]) == "activity") {
            if (argc < 3) throw std::runtime_error("activity requires a trace path");
            return ew::activity(argv[2],
                                ew::wave_options(argc - 3, argv + 3, ew::WaveCommand::activity));
        }
        if (argc >= 2 && std::string_view(argv[1]) == "equiv") {
            if (argc < 4) throw std::runtime_error("equiv requires two netlist paths");
            if (std::string_view(argv[2]) == "-" && std::string_view(argv[3]) == "-") {
                throw std::runtime_error("netlists cannot both use stdin");
            }
            const bool clocked = std::any_of(argv + 4, argv + argc, [](std::string_view s) {
                return s == "--clocked";
            });
            opts.emplace().path = argv[2];
            if (!clocked && (settings.first.state || settings.second.state)) {
                throw std::invalid_argument("--left-state and --right-state require --clocked");
            }
            const auto left = load(opts->path, settings.first);
            opts->path = argv[3];
            const auto right = load(opts->path, settings.second);
            opts.reset();
            if (clocked) return ew::clocked_equiv(left, right, argc - 4, argv + 4);
            return ew::equiv(left, right, ew::table_options(argc - 4, argv + 4, true));
        }
        if (argc >= 2 && std::string_view(argv[1]) == "basins") {
            if (argc < 3) throw std::runtime_error("basins requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::basins(load(opts->path, settings.first), argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "reach") {
            if (argc < 3) throw std::runtime_error("reach requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::reach(load(opts->path, settings.first), argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "histories") {
            if (argc < 3) throw std::runtime_error("histories requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::histories(load(opts->path, settings.first), argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "verify") {
            if (argc < 3) throw std::runtime_error("verify requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::verify(load(opts->path, settings.first), opts->path, argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "faults") {
            if (argc < 3) throw std::runtime_error("faults requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::faults(load(opts->path, settings.first), opts->path, argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "xprop") {
            if (argc < 3) throw std::runtime_error("xprop requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::xprop(load(opts->path, settings.first), argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "truth") {
            if (argc < 3) throw std::runtime_error("truth requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::truth(load(opts->path, settings.first), ew::table_options(argc - 3, argv + 3));
        }
        if (argc >= 2 && std::string_view(argv[1]) == "crossings") {
            if (argc < 3) throw std::runtime_error("crossings requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::crossings(load(opts->path, settings.first), argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "cone") {
            if (argc < 3) throw std::runtime_error("cone requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::cone(load(opts->path, settings.first), argc - 3, argv + 3);
        }
        if (argc >= 2 && std::string_view(argv[1]) == "timing") {
            if (argc < 3) throw std::runtime_error("timing requires a netlist path");
            opts.emplace().path = argv[2];
            return ew::timing(configured(opts->path, settings), argc - 3, argv + 3);
        }
        opts = arguments(argc, argv);
        return run(*opts, settings);
    } catch (const std::exception& e) {
        std::cerr << (opts ? opts->path : "edgeweave") << ": " << e.what() << '\n';
        return 2;
    }
}
