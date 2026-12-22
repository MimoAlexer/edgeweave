#pragma once

#include "model.hpp"

#include <memory>
#include <ostream>

namespace ew {
// Protect extra CLI inputs that are independent of the circuit stimulus.
void protect_vcd_input(const std::string& source, const std::string& target, const std::string& role);

class Trace final : public Observer {
    class File;
    const Circuit& c;
    const Stimulus& events;
    std::ostream& diagnostic;
    std::string source;
    bool csv;
    std::unique_ptr<File> vcd;
    std::vector<std::string> codes;
    std::vector<Id> index, changes;
    std::vector<std::string> previous;
    std::vector<bool> reported;
    Time last = 0;
    std::size_t errors = 0;
    void header();

public:
    Trace(const Circuit&, const Stimulus&, const std::string& input_path, bool show_csv,
          const std::optional<std::string>& vcd_path, std::ostream& diagnostics);
    ~Trace() override;
    void frame(Time time, std::span<const Bit> values, std::span<const Id> touched) override;
    void mismatch(const Point& expected, Bit actual) override;
    void failed_window(const Window& check, Time time, std::span<const Bit> values) override;
    void failed_sample(const SampleRule& rule, Time time, std::span<const Bit> values,
                       SampleFailure reason) override;
    void failed_response(const Response& rule, Time time, std::optional<Time> trigger) override;
    void finish(Time end);
};
} // namespace ew
