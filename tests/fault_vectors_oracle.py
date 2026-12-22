"""Differential checks for sparse, timestamped stuck-at fault experiments."""

import csv
import io
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


NET = """input d 1
input a x
input choose 0
input b 1
gate u XOR d a
gate v AND b u
gate w OR v a
gate y MUX choose w u
gate z XOR y d
gate rare BUF choose
gate unused AND a d
probe a z y b
"""
DEFAULTS = {"d": "1", "a": "x", "choose": "0", "b": "1"}
CHECKS = ("w", "z", "rare", "v")
SITES = ("v", "d", "a", "rare", "unused", "b", "u", "y", "z", "w", "choose")
HEADER = ["site", "stuck_at", "detecting_times", "first_time_ns"]


def xor(a, b):
    return "x" if "x" in (a, b) else str(int(a != b))


def evaluate(drive, site=None, stuck=None):
    values = drive.copy()
    if site is not None:
        values[site] = stuck

    def stem(name, value):
        return values.setdefault(name, value)

    a, b, d, sel = (values[k] for k in ("a", "b", "d", "choose"))
    u = stem("u", xor(d, a))
    v = stem("v", "0" if "0" in (u, b) else "1" if u == b == "1" else "x")
    w = stem("w", "1" if "1" in (v, a) else "0" if v == a == "0" else "x")
    y = stem("y", w if sel == "0" or w == u else u if sel == "1" else "x")
    stem("z", xor(y, d))
    stem("rare", sel)
    return values


def encode(table):
    output = io.StringIO()
    csv.writer(output, lineterminator="\n").writerows(table)
    return output.getvalue()


def stimulus(seed, sparse):
    rng = random.Random(seed)
    drive = DEFAULTS.copy()
    columns = ["b", "choose", "a", "d", *(CHECKS if sparse else ())]
    header = ["time_ns", "b", "drive.choose", "a", "drive.d"]
    if sparse:
        header.extend(["expect.w", "z", "expect.rare", "v"])
    cases, actions = {}, []
    t = 0
    for index in range(105):
        if index:
            t += rng.randint(1, 17)
        changed = rng.sample(list(drive), rng.randrange(1, 5))
        updates = {name: rng.choice("0011x") for name in changed}
        checks = []
        if sparse:
            if index % 7:
                checks = rng.sample(["v", "w", "z"], rng.randint(1, 3))
            if index % 11 == 3:
                updates, checks = {}, ["z", "v"]
            if index == 104:
                updates["choose"] = "1"
                checks.append("rare")  # One observable timestamp beyond batch 1.
        if index == 0:
            updates = dict(a="1", b="0", d="x")
            if sparse:
                checks = ["v", "w"]
        drive.update(updates)
        good = evaluate(drive)
        cases[t] = (drive.copy(), good, checks)
        updates.update({name: good[name] for name in checks})
        # Serialize one action per row. Shuffling interleaves checks and drives.
        for name, value in updates.items():
            actions.append([str(t), *(value if name == col else "" for col in columns)])
    rng.shuffle(actions)
    return encode([header, *actions]), cases


def reference(cases, sparse, selected):
    names = selected or (CHECKS if sparse else ("z", "y"))
    vectors = {None: ["time_ns", *("drive." + n for n in DEFAULTS),
                      *("expect." + n for n in names)]}
    hits = {(site, value): set() for site in SITES for value in "01"}
    for t, (drive, good, checks) in cases.items():
        observed = checks if sparse and not selected else names
        vectors[t] = [str(t), *(drive[k] for k in DEFAULTS),
                      *(good[n] if n in observed else "" for n in names)]
        for fault, times in hits.items():
            bad = evaluate(drive, *fault)
            if any(good[n] + bad[n] in ("01", "10") for n in observed):
                times.add(t)
    return vectors, hits


class VectorFaults(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="edgeweave fault vectors ")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "timed observations.csv"

    def invoke(self, command, vectors, *opts, code=0):
        self.path.write_text(vectors, encoding="ascii")
        result = subprocess.run([EXE, command, "-", "--vectors", self.path, *opts],
                                input=NET, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, f"{opts}\n{result.stderr}")
        if "--stats" in opts:
            self.assertTrue(result.stderr.strip())
        return list(csv.reader(io.StringIO(result.stdout), strict=True))

    def experiment(self, text, cases, sparse, selected):
        vectors, hits = reference(cases, sparse, selected)
        report = [HEADER, *[[name, bit, str(len(times)), str(min(times, default=""))]
                            for (name, bit), times in hits.items()]]
        opts = ["--sites", ",".join(SITES)]
        if selected:
            opts += ["--signals", ",".join(selected)]
        self.assertEqual(self.invoke("faults", text, *opts, "--stats"), report)
        missing = [HEADER, *(row for row in report[1:] if row[2] == "0")]
        self.assertEqual(self.invoke("faults", text, *opts, "--only-undetected",
                                     "--fail-on-undetected", code=1), missing)
        self.assertEqual(self.invoke("faults", text, *opts, "--quiet", "--stats"), [])
        self.assertEqual(self.invoke("faults", text, "--sites", "v,d,a", *opts[2:],
                                     "--fail-on-undetected"), report[:7])
        compact = self.invoke("faults", text, *opts, "--compact")
        self.assertEqual(compact[0], vectors[None])
        kept = [int(row[0]) for row in compact[1:]]
        self.assertEqual(kept, sorted(set(kept)))
        for t, row in zip(kept, compact[1:]):
            self.assertEqual(row, vectors[t])
        essential = set()
        for fault, times in hits.items():
            covered = times.intersection(kept)
            self.assertEqual(bool(times), bool(covered), fault)
            if len(covered) == 1:
                essential.update(covered)
        self.assertEqual(essential, set(kept))
        replay = encode(compact)
        self.invoke("run", replay, "--quiet")
        # All compact observations are now explicit, including sparse blanks.
        again = self.invoke("faults", replay, "--sites", ",".join(SITES))
        replay_report = [HEADER]
        for (name, bit), times in hits.items():
            retained = times.intersection(kept)
            replay_report.append([name, bit, str(len(retained)), str(min(retained, default=""))])
        self.assertEqual(again, replay_report)

    def test_sparse_and_unchecked_vectors(self):
        for seed in (401, 913):
            for sparse in (True, False):
                text, cases = stimulus(seed, sparse)
                self.invoke("run", text, "--quiet")
                for selected in ((), ("y", "u", "w")):
                    with self.subTest(seed=seed, sparse=sparse, selected=selected):
                        self.experiment(text, cases, sparse, selected)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/fault_vectors_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
