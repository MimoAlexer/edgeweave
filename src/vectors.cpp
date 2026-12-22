#include "csv.hpp"
#include "model.hpp"

#include <fstream>
#include <iostream>
#include <stdexcept>
#include <utility>

namespace ew {
namespace {
struct Column {
    View view;
    bool drive;
};

std::vector<Column> header(const Circuit& circuit, const Row& row) {
    if (row.size() < 2 || row.front() != "time_ns") {
        throw std::invalid_argument("expected time_ns and at least one signal column");
    }
    std::vector<Column> columns;
    std::vector<bool> driven(circuit.nodes.size()), checked(circuit.nodes.size());
    for (std::size_t i = 1; i < row.size(); ++i) {
        auto name = row[i];
        std::optional<bool> direction;
        if (name.starts_with("drive.")) {
            direction = true;
            name.remove_prefix(6);
        } else if (name.starts_with("expect.")) {
            direction = false;
            name.remove_prefix(7);
        }
        auto view = circuit.resolve(selector(name));
        const bool input = circuit.nodes[view.first].kind == Kind::input;
        const bool drive = direction.value_or(input);
        if (drive && !input) {
            throw std::invalid_argument("only inputs can be driven: '" + std::string(name) + "'");
        }
        auto& seen = drive ? driven : checked;
        for (Id bit = view.first; bit < view.first + view.width; ++bit) {
            if (seen[bit]) throw std::invalid_argument("duplicate column '" + std::string(row[i]) + "'");
            seen[bit] = true;
        }
        columns.push_back({std::move(view), drive});
    }
    return columns;
}

void add_row(const Circuit& c, Stimulus& events, const Row& row,
             const std::vector<Column>& columns, std::size_t line) {
    if (row.size() != columns.size() + 1) {
        throw std::invalid_argument("expected " + std::to_string(columns.size() + 1) +
                                    " fields, got " + std::to_string(row.size()));
    }
    const auto time = parse_time(row.front());
    bool has_action = false;
    for (std::size_t i = 0; i < columns.size(); ++i) {
        const auto value = row[i + 1];
        if (value.empty()) continue;
        const auto& col = columns[i];
        c.add_point(events, col.drive, time, col.view, value, line, true);
        has_action = true;
    }
    if (!has_action) throw std::invalid_argument("row needs at least one drive or expectation");
}

std::vector<View> read_vectors(const Circuit& c, Stimulus& events, std::istream& in, const std::string& path) {
    events.vector_file = path;
    CsvReader reader(in, path);
    std::vector<Column> columns;
    bool any = false;
    while (reader.next()) {
        try {
            if (columns.empty()) {
                columns = header(c, reader.fields());
            } else {
                add_row(c, events, reader.fields(), columns, reader.line());
                any = true;
            }
        } catch (const std::invalid_argument& e) {
            reader.fail(e.what());
        }
    }
    if (!any) throw std::runtime_error(path + ": expected a header and at least one vector row");
    c.order_events(events);
    std::vector<View> checks;
    for (auto& column : columns) {
        if (!column.drive) checks.push_back(std::move(column.view));
    }
    return checks;
}
} // namespace

std::vector<View> load_vectors(const Circuit& c, Stimulus& events, const std::string& path) {
    if (path == "-") {
        return read_vectors(c, events, std::cin, path);
    } else {
        std::ifstream file(path);
        if (!file) throw std::runtime_error("cannot open vectors '" + path + "'");
        return read_vectors(c, events, file, path);
    }
}
} // namespace ew
