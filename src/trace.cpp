#include "trace.hpp"
#include "sample_checks.hpp"

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <utility>
#include <sys/stat.h>
#include <unistd.h>

namespace ew {
namespace fs = std::filesystem;

namespace {
std::string identifier(std::size_t n) {
    // All printable non-space characters are valid VCD id digits.
    std::string s;
    do {
        s.push_back(static_cast<char>('!' + n % 94));
        n /= 94;
    } while (n);
    return s;
}

void validate_destination(const std::string& source, const fs::path& target,
                          const std::string& role = "input netlist") {
    if (target.empty() || target == "-") throw std::runtime_error("--vcd needs a file path");
    auto status = fs::symlink_status(target);
    if (!fs::exists(status)) return;
    if (!fs::is_regular_file(status)) {
        throw std::runtime_error("VCD destination must be a regular file, not a symlink or device");
    }
    struct stat destination{};
    if (::stat(target.c_str(), &destination)) {
        throw std::runtime_error("could not inspect VCD destination");
    }
    auto aliases = [&](int fd) {
        struct stat other{};
        return ::fstat(fd, &other) == 0 && other.st_dev == destination.st_dev &&
               other.st_ino == destination.st_ino;
    };
    if (source == "-" ? aliases(STDIN_FILENO) : fs::equivalent(source, target)) {
        throw std::runtime_error("VCD destination aliases the " + role);
    }
    if (aliases(STDOUT_FILENO) || aliases(STDERR_FILENO)) {
        throw std::runtime_error("VCD destination aliases stdout or stderr");
    }
}
} // namespace

void protect_vcd_input(const std::string& source, const std::string& target, const std::string& role) {
    validate_destination(source, target, role);
}

// Stage beside the destination. A parse error, I/O error or slot limit
// leaves any previous waveform intact. A completed failing test still
// publishes a waveform, since that is often the one worth inspecting.
class Trace::File {
    fs::path path;
    std::string staging;
    std::FILE* stream = nullptr;

public:
    File(const std::string& source, const fs::path& target) : path(target) {
        validate_destination(source, path);
        staging = (path.parent_path() / ".edgeweave-XXXXXX").string();
        const int fd = ::mkstemp(staging.data());
        if (fd < 0) {
            throw std::runtime_error("cannot create VCD beside '" + path.string() +
                                     "': " + std::strerror(errno));
        }
        stream = ::fdopen(fd, "w");
        if (!stream) {
            ::close(fd);
            ::unlink(staging.c_str());
            throw std::runtime_error("cannot open VCD stream");
        }
    }
    File(const File&) = delete;
    File& operator=(const File&) = delete;
    ~File() {
        if (stream) std::fclose(stream);
        if (!staging.empty()) ::unlink(staging.c_str());
    }

    void write(const std::string& text) {
        if (std::fwrite(text.data(), 1, text.size(), stream) != text.size()) {
            throw std::runtime_error("could not write VCD data");
        }
    }

    void commit() {
        if (std::fclose(std::exchange(stream, nullptr))) {
            throw std::runtime_error("could not finish VCD data");
        }
        fs::rename(staging, path);
        staging.clear();
    }
};

Trace::Trace(const Circuit& circuit, const Stimulus& stimulus, const std::string& input_path,
             bool show_csv, const std::optional<std::string>& vcd_path, std::ostream& diagnostics)
    : c(circuit), events(stimulus), diagnostic(diagnostics), source(input_path), csv(show_csv) {
    if (vcd_path) {
        if (events.vector_file) validate_destination(*events.vector_file, *vcd_path, "input vectors");
        for (const auto& image : c.image_files) validate_destination(image, *vcd_path, "memory image");
        for (const auto& file : c.libraries) validate_destination(file.path, *vcd_path, "module library");
        vcd = std::make_unique<File>(source, *vcd_path);
    }
    if (!csv && !vcd) return;
    index.assign(c.nodes.size(), c.probes.size());
    reported.resize(c.probes.size());
    for (Id i = 0; i < c.probes.size(); ++i) {
        const auto& probe = c.probes[i];
        previous.emplace_back(probe.width, 'x');
        for (Id id = probe.first; id < probe.first + probe.width; ++id) index[id] = i;
        if (vcd) codes.push_back(identifier(i));
    }
    header();
}

Trace::~Trace() = default;

void Trace::header() {
    if (csv) {
        std::cout << "time_ns";
        for (const auto& probe : c.probes) std::cout << ',' << probe.name;
        std::cout << '\n';
    }
    if (vcd) {
        vcd->write("$version Edgeweave $end\n$timescale 1 ns $end\n$scope module edgeweave $end\n");
        for (Id i = 0; i < c.probes.size(); ++i) {
            auto name = c.probes[i].name;
            if (auto bracket = name.find('['); bracket != name.npos) name.insert(bracket, 1, ' ');
            vcd->write("$var wire " + std::to_string(c.probes[i].width) + " " +
                       codes[i] + " " + name + " $end\n");
        }
        vcd->write("$upscope $end\n$enddefinitions $end\n");
    }
}

void Trace::frame(Time time, std::span<const Bit> values, std::span<const Id> touched) {
    if (!csv && !vcd) return;
    changes.clear();
    if (time == 0) {
        for (Id i = 0; i < c.probes.size(); ++i) {
            const auto& probe = c.probes[i];
            for (Id bit = 0; bit < probe.width; ++bit) {
                previous[i][probe.width - bit - 1] = digit(values[probe.first + bit]);
            }
            changes.push_back(i);
        }
    } else {
        for (Id id : touched) {
            Id i = index[id];
            if (i == c.probes.size()) continue;
            const auto& probe = c.probes[i];
            auto& prior = previous[i][probe.width - 1 - (id - probe.first)];
            if (prior == digit(values[id])) continue;
            prior = digit(values[id]);
            if (!reported[i]) changes.push_back(i);
            reported[i] = true;
        }
        if (changes.empty()) return;
        if (vcd) std::sort(changes.begin(), changes.end());
    }

    last = time;
    if (vcd) {
        vcd->write("#" + std::to_string(time) + "\n");
        if (time == 0) vcd->write("$dumpvars\n");
    }
    for (Id i : changes) {
        reported[i] = false;
        if (vcd) {
            if (previous[i].size() == 1) vcd->write(previous[i] + codes[i] + "\n");
            else vcd->write("b" + previous[i] + " " + codes[i] + "\n");
        }
    }
    if (vcd && time == 0) vcd->write("$end\n");
    if (csv) {
        std::cout << time;
        for (const auto& value : previous) std::cout << ',' << value;
        std::cout << '\n';
        if (!std::cout) throw std::runtime_error("could not write CSV to stdout");
    }
}

void Trace::mismatch(const Point& point, Bit actual) {
    if (++errors > 20) return;
    auto& origin = point.from_vectors ? *events.vector_file : source;
    diagnostic << origin << ":line " << point.line << ": at " << point.time << " ns, expected "
              << c.nodes[point.signal].name << '=' << digit(point.value)
              << ", got " << digit(actual) << '\n';
}

void Trace::failed_window(const Window& w, Time time, std::span<const Bit> values) {
    if (++errors > 20) return;
    diagnostic << source << ":line " << w.line << ": at " << time << " ns, ";
    if (w.condition == Condition::known) diagnostic << w.target.name << " contains x";
    else {
        diagnostic << w.target.name << (w.condition == Condition::always ? " must stay " : " never matched ")
                  << w.pattern;
    }
    diagnostic << " in [" << w.first << ',' << w.last << "] ns, got ";
    for (Id i = w.target.width; i > 0; --i) diagnostic << digit(values[w.target.first + i - 1]);
    diagnostic << '\n';
}

void Trace::failed_sample(const SampleRule& r, Time time, std::span<const Bit> values,
                          SampleFailure reason) {
    if (++errors > 20) return;
    diagnostic << source << ":line " << r.line << ": at " << time << " ns, ";
    std::string actual;
    if (reason == SampleFailure::mismatch) {
        actual.reserve(r.target.width);
        for (Id i = r.target.width; i > 0; --i) actual.push_back(digit(values[r.target.first + i - 1]));
    }
    diagnostic << sample_message(c, r, reason, actual);
    diagnostic << '\n';
}

void Trace::failed_response(const Response& r, Time time, std::optional<Time> trigger) {
    if (++errors > 20) return;
    diagnostic << source << ":line " << r.line << ": at " << time << " ns, ";
    const auto& name = c.nodes[r.trigger].name;
    if (!trigger) {
        const auto event = r.edge == Edge::rising ? "rising edge" :
                           r.edge == Edge::falling ? "falling edge" : "change";
        diagnostic << "no " << event << " on " << name << '\n';
        return;
    }
    diagnostic << "trigger " << name << " at " << *trigger << " ns, expected "
              << r.target.name << '=' << r.pattern << " within [" << r.minimum << ','
              << r.maximum << "] ns";
    if (time - *trigger < r.maximum) diagnostic << " (window cut short by horizon)";
    diagnostic << '\n';
}

void Trace::finish(Time end) {
    if (csv && !std::cout.flush()) throw std::runtime_error("could not finish CSV on stdout");
    if (vcd) {
        if (last < end) vcd->write("#" + std::to_string(end) + "\n");
        vcd->commit();
    }
}
} // namespace ew
