"""Check switching peaks by recounting every candidate window independently."""

import csv
import io
from pathlib import Path
import re
import subprocess
import sys
import unittest

from switching_oracle import HEADER, LOGIC, fixture


MAX = (1 << 64) - 1
PEAK = ["peak_toggles", "peak_start_ns", "peak_end_ns"]


def recount(times, width, start, stop):
    # Repeated timestamps are distinct toggles. For large sparse traces,
    # activity cannot increase between events, so only event ends can win.
    ends = range(start, stop + 1) if stop - start < 1000 else sorted(set(times))
    best = (0, start, start)
    for right in ends:
        left = max(start, right - width)
        count = sum(left < t <= right for t in times)
        if count > best[0]:
            best = (count, left, right)
    return best


def events(frames, names, start, stop, both):
    changes = {n: [] for n in names}
    for t, (before, after) in enumerate(frames):
        if t <= start:
            prior = after
            continue
        if t > stop:
            break
        for frame in ((before, after) if both else (after,)):
            for name in names:
                if prior[name] + frame[name] in ("01", "10"):
                    changes[name].append(t)
            prior = frame
    return changes


class Peak(unittest.TestCase):
    def compare(self, net, groups, width, start, stop, args, top=None, budget=None, quiet=False):
        all_times = [t for times in groups.values() for t in times]
        total = recount(all_times, width, start, stop)
        cmd = [EXE, "switching", "-", "--window", str(width), "--stats",
               "--from", str(start), "--until", str(stop), *args]
        if budget is not None:
            cmd += ["--peak-budget", str(budget)]
        if top is not None:
            cmd += ["--top", str(top)]
        if quiet:
            cmd.append("--quiet")
        p = subprocess.run(cmd, input=net, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, int(budget is not None and total[0] > budget),
                         f"{cmd}\n{p.stderr}")
        stats = dict(re.findall(r"\b(peak_[a-z_]+)=(\d+)\b", p.stderr))
        self.assertEqual(tuple(int(stats[name]) for name in PEAK), total)
        if quiet:
            self.assertEqual(p.stdout, "")
            return
        rows = csv.DictReader(io.StringIO(p.stdout))
        self.assertEqual(rows.fieldnames, HEADER + PEAK)
        actual = list(rows)
        def rank(k):
            maximum = recount(groups[k], width, start, stop)[0]
            return -maximum, -len(groups[k]), k

        order = sorted(groups, key=rank)[:top]
        self.assertEqual([r["group"] for r in actual], order)
        for row in actual:
            times = groups[row["group"]]
            self.assertEqual(int(row["toggles"]), len(times))
            self.assertEqual(tuple(int(row[name]) for name in PEAK),
                             recount(times, width, start, stop), row["group"])

    def test_direct_recounts(self):
        for seed in range(6):
            net, kinds, _, frames = fixture(seed)
            end = len(frames) - 1
            choices = [(1, 0, end, False, "node", "all"),
                       (3, 2, end - 1, True, "kind", "gates"),
                       (7, 1, 37, True, "total", "select"),
                       (11, 3, end, False, "kind", "all"),
                       (end + 1, 7, end, True, "node", "select"),
                       (4, 10, 10, True, "total", "all")]
            for width, start, stop, both, group, selection in choices:
                with self.subTest(seed=seed, group=group, width=width):
                    flags = ["--group", group]
                    if both:
                        flags.append("--both-phases")
                    if selection == "select":
                        names = ["a", "q", "pulse", "late", "hidden", "g4", "maybe"]
                        flags += ["--signals", ",".join(names)]
                    elif selection == "gates":
                        names = [n for n, kind in kinds.items() if kind in LOGIC]
                        flags.append("--gates")
                    else:
                        names = list(kinds)
                    groups = {}
                    for name, times in events(frames, names, start, stop, both).items():
                        key = {"node": name, "kind": kinds[name], "total": "TOTAL"}[group]
                        groups.setdefault(key, []).extend(times)
                    self.compare(net, groups, width, start, stop, flags)

    def test_hidden_reversals_ties_and_truncated_table(self):
        net = """clock tick 2
input d 0
dff q d tick init 0
gate pulse XOR d q
gate copy BUF pulse
at 2 d 1
at 6 d 0
at 10 d 1
until 10
"""
        flags = ["--signals", "pulse,copy", "--group", "node"]
        self.compare(net, {"pulse": [], "copy": []}, 4, 0, 10, flags, budget=0)
        flags.append("--both-phases")
        # Both outputs rise then fall at each capture. Width 4 excludes
        # changes exactly 4 ns apart. Width 5 covers two such bursts.
        groups = {name: [2, 2, 6, 6, 10, 10] for name in ("pulse", "copy")}
        self.compare(net, groups, 4, 0, 10, flags, top=1, budget=3)
        self.compare(net, groups, 4, 0, 10, flags, budget=4)
        self.compare(net, groups, 5, 0, 10, flags, top=1, budget=7, quiet=True)
        self.compare(net, groups, 5, 0, 10, flags, budget=8)
        clipped = {name: [6, 6, 10, 10] for name in groups}
        self.compare(net, clipped, 5, 2, 10, flags, budget=8)

    def test_sparse_unsigned_limits(self):
        raw = {"a": [3, 10, MAX - 15, MAX - 10, MAX - 5, MAX],
               "b": [3, MAX - 10, MAX - 6, MAX - 5, MAX],
               "c": []}
        lines = ["input a 0", "input b 0", "input c x", f"until {MAX}"]
        for name, times in raw.items():
            lines += [f"at {t} {name} {1 - i % 2}" for i, t in enumerate(times)]
        # All of c's changes involve x and must never create a peak.
        lines += ["at 7 c 1", f"at {MAX - 10} c x", f"at {MAX} c 0"]
        net = "\n".join(lines) + "\n"
        for width, start, stop in ((1, 0, MAX), (5, MAX - 16, MAX), (6, MAX - 10, MAX),
                                   (MAX, 0, MAX), (MAX, 3, MAX - 1), (17, 11, MAX - 16),
                                   (MAX, MAX, MAX)):
            with self.subTest(width=width, start=start, stop=stop):
                groups = {n: [t for t in times if start < t <= stop] for n, times in raw.items()}
                self.compare(net, groups, width, start, stop, ["--group", "node"])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/peak_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
