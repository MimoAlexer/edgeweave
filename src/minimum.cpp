#include "minimum.hpp"

#include <algorithm>
#include <bit>
#include <unordered_set>

namespace ew {
namespace {
class Solver {
    const std::span<const Mask> matrix;
    const std::span<std::uint32_t> scores;
    const Id words, faults;
    CoverBudget& work;
    MinimumStats& stats;
    std::vector<Id> targets, best;
    std::vector<Mask> occupied, domain;

    std::span<const Mask> row(Id f) const { return matrix.subspan(f * words, words); }
    bool hits(Id f, Id test) const { return (matrix[f * words + test / 64] >> (test % 64)) & 1; }

    bool subset(Id a, Id b) {
        work.spend(words);
        const auto x = row(a), y = row(b);
        for (Id i = 0; i < words; ++i) {
            if (x[i] & ~y[i]) return false;
        }
        return true;
    }

    void reduce() {
        // Hitting a smaller support automatically hits all its supersets.
        // Stable fault order makes the representative of equal rows unique.
        std::vector<std::pair<Id, Id>> order;
        work.spend(matrix.size());
        for (Id f = 0; f < faults; ++f) {
            Id size = 0;
            for (auto bits : row(f)) size += static_cast<Id>(std::popcount(bits));
            if (size) order.emplace_back(size, f);
        }
        work.spend(order.size() * std::bit_width(order.size()));
        std::sort(order.begin(), order.end());
        for (const auto& entry : order) {
            const auto f = entry.second;
            const bool redundant = std::any_of(targets.begin(), targets.end(),
                                               [&](Id earlier) { return subset(earlier, f); });
            if (!redundant) targets.push_back(f);
        }
        stats.constraints = targets.size();
    }

    template<class F>
    void visit(Id f, F action) {
        work.spend(words);
        auto support = row(f);
        for (Id i = 0; i < words; ++i) {
            work.spend(static_cast<Id>(std::popcount(support[i])));
            for (Mask bits = support[i]; bits; bits &= bits - 1) {
                action(i * 64 + static_cast<Id>(std::countr_zero(bits)));
            }
        }
    }

    void improve_upper_bound() {
        // Pick a maximum-gain candidate from the rarest remaining fault.
        work.spend(scores.size());
        std::fill(scores.begin(), scores.end(), 0);
        for (auto f : targets) visit(f, [&](Id i) { ++scores[i]; });
        auto left = targets;
        std::vector<Id> chosen;
        while (!left.empty() && chosen.size() + 1 < best.size()) {
            Id test = no_id;
            visit(left.front(), [&](Id i) {
                if (test == no_id || scores[i] > scores[test]) test = i;
            });
            chosen.push_back(test);
            work.spend(left.size());
            std::erase_if(left, [&](Id f) {
                if (!hits(f, test)) return false;
                visit(f, [&](Id i) { --scores[i]; });
                return true;
            });
        }
        if (left.empty()) best = std::move(chosen);
    }

    // With exactly one choice per disjoint support, a target intersecting
    // just one support must be hit by that support's choice. Intersect all
    // such requirements. An empty domain proves another test is necessary.
    bool forces_extra(std::span<const Id> active, std::span<const Id> pack) {
        work.spend(words);
        domain = occupied;
        for (auto f : active) {
            auto support = row(f);
            work.spend(words);
            Id witness = no_id;
            for (Id i = 0; i < words; ++i) {
                if (auto bits = occupied[i] & support[i]) {
                    witness = i * 64 + static_cast<Id>(std::countr_zero(bits));
                    break;
                }
            }
            if (witness == no_id) return true;
            work.spend(pack.size());
            auto it = std::find_if(pack.begin(), pack.end(), [&](Id p) { return hits(p, witness); });
            if (it == pack.end()) throw std::logic_error("invalid disjoint fault packing");
            const auto own = row(*it);
            bool other = false;
            work.spend(words);
            for (Id i = 0; i < words; ++i) {
                if (support[i] & occupied[i] & ~own[i]) {
                    other = true;
                    break;
                }
            }
            if (other) continue;
            bool possible = false;
            work.spend(words);
            for (Id i = 0; i < words; ++i) {
                domain[i] &= ~own[i] | support[i];
                if (domain[i] & own[i]) possible = true;
            }
            if (!possible) return true;
        }
        return false;
    }

    Id bound(std::span<const Id> active, Id goal, Id seeds) {
        Id lower = 0;
        std::vector<Id> pack;
        for (Id seed = 0; seed < std::min(seeds, active.size()); ++seed) {
            pack.clear();
            pack.push_back(active[seed]);
            work.spend(words);
            std::copy(row(active[seed]).begin(), row(active[seed]).end(), occupied.begin());
            for (auto f : active) {
                if (pack.size() >= goal) break;
                work.spend(words);
                const auto support = row(f);
                bool overlaps = false;
                for (Id i = 0; i < words; ++i) {
                    if (support[i] & occupied[i]) {
                        overlaps = true;
                        break;
                    }
                }
                if (!overlaps) {
                    pack.push_back(f);
                    work.spend(words);
                    for (Id i = 0; i < words; ++i) occupied[i] |= support[i];
                }
            }
            if (pack.size() >= goal) return goal;
            if (pack.size() >= lower) {
                lower = pack.size() + static_cast<Id>(forces_extra(active, pack));
                if (lower >= goal) break;
            }
        }
        return lower;
    }

    std::vector<Mask> representatives() {
        // On small residual problems, equivalent columns cannot both be
        // necessary. Keep the earliest one. Beyond the cache cap, leaving
        // some duplicates in the search changes only its running time.
        std::vector<Mask> allowed(words, ~Mask{0});
        if (targets.size() > 64) return allowed;
        std::unordered_set<Mask> seen;
        for (Id i = 0; i < scores.size(); ++i) {
            work.spend(targets.size());
            Mask signature = 0;
            for (Id j = 0; j < targets.size(); ++j) {
                if (hits(targets[j], i)) signature |= Mask{1} << j;
            }
            if (!signature || seen.contains(signature)) allowed[i / 64] &= ~(Mask{1} << (i % 64));
            else if (seen.size() < 65536) seen.insert(signature);
        }
        return allowed;
    }

    void search() {
        const auto allowed = representatives();
        struct Frame {
            Id pivot, undo, word = 0;
            Mask choices = 0;
        };
        std::vector<Frame> stack{{targets.front(), 0}};
        std::vector<bool> covered(faults);
        std::vector<Id> trail, chosen, remaining;
        auto undo = [&](Id marker) {
            while (trail.size() > marker) {
                covered[trail.back()] = false;
                trail.pop_back();
            }
        };
        // Branch on a required fault. A covering set contains some test
        // from its row, even when this test has a later index than the
        // next pivot's witness. A global increasing-index rule would lose
        // valid solutions. The explicit stack avoids a recursion limit.
        while (!stack.empty() && best.size() > stats.lower_bound) {
            auto& frame = stack.back();
            while (!frame.choices && frame.word < words) {
                work.spend(1);
                frame.choices = row(frame.pivot)[frame.word] & allowed[frame.word];
                ++frame.word;
            }
            if (!frame.choices || chosen.size() + 1 >= best.size()) {
                undo(frame.undo);
                stack.pop_back();
                if (!chosen.empty()) chosen.pop_back();
                continue;
            }
            const auto test = (frame.word - 1) * 64 + static_cast<Id>(std::countr_zero(frame.choices));
            frame.choices &= frame.choices - 1;
            ++stats.branches;
            const auto marker = trail.size();
            remaining.clear();
            work.spend(targets.size());
            for (auto f : targets) {
                if (covered[f]) continue;
                if (hits(f, test)) {
                    covered[f] = true;
                    trail.push_back(f);
                } else remaining.push_back(f);
            }
            if (remaining.empty()) {
                best = chosen;
                best.push_back(test);
            } else {
                const auto goal = best.size() - chosen.size() - 1;
                if (goal > 1 && bound(remaining, goal, 1) < goal) {
                    chosen.push_back(test);
                    stack.push_back({remaining.front(), marker});
                    continue;
                }
            }
            undo(marker);
        }
    }

    void verify() {
        // Validate the answer against every original target, including
        // those omitted by the subset reduction.
        work.spend(matrix.size());
        for (Id f = 0; f < faults; ++f) {
            const auto support = row(f);
            if (std::none_of(support.begin(), support.end(), [](Mask bits) { return bits != 0; })) continue;
            work.spend(best.size());
            if (std::none_of(best.begin(), best.end(), [&](Id i) { return hits(f, i); })) {
                throw std::logic_error("minimum suite lost a detectable fault");
            }
        }
        std::sort(best.begin(), best.end());
    }

public:
    Solver(std::span<const Mask> data, std::span<std::uint32_t> scratch, std::vector<Id> incumbent,
           CoverBudget& budget, MinimumStats& report)
        : matrix(data), scores(scratch), words((scratch.size() - 1) / 64 + 1), faults(data.size() / words),
          work(budget), stats(report), best(std::move(incumbent)), occupied(words) {}

    std::vector<Id> solve() {
        reduce();
        if (!targets.empty()) {
            improve_upper_bound();
            stats.lower_bound = bound(targets, best.size(), 8);
            if (stats.lower_bound < best.size()) search();
        }
        verify();
        return std::move(best);
    }
};
} // namespace

std::vector<Id> minimum_cover(std::span<const Mask> matrix, std::span<std::uint32_t> scores,
                              std::vector<Id> incumbent, CoverBudget& budget, MinimumStats& stats) {
    return Solver(matrix, scores, std::move(incumbent), budget, stats).solve();
}
} // namespace ew
