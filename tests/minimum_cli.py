"""Proof and resource checks on the exact native test suite selector."""
import io
import csv
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ADDER = ROOT / "examples/ripple8.ew"


def invoke(*args, data=None):
    return subprocess.run([EXE, *args], input=data, text=True, capture_output=True, timeout=35)


def stats(p):
    return {key: int(value) for key, value in (pair.split("=") for pair in p.stderr.split())}


class Minimum(unittest.TestCase):
    def test_sparse_observation_sets(self):
        for outputs, count, greedy, exact in [("result[8:1]", 175, 5, 4),
                                               ("result[2],result[4],result[6]", 107, 7, 5),
                                               ("result[8],result[4]", 109, 9, 9)]:
            with self.subTest(outputs=outputs):
                args = ["faults", ADDER, "--signals", outputs, "--stats"]
                plain = invoke(*args, "--compact")
                self.assertEqual(plain.returncode, 0, plain.stderr)
                self.assertEqual(stats(plain)["replay_cases"], greedy)
                p = invoke(*args, "--minimum")
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(stats(p)["detected"], count)
                self.assertEqual(stats(p)["initial_bound"], exact)
                self.assertEqual(stats(p)["minimum_tests"], exact)
                self.assertEqual(len(p.stdout.splitlines()), exact + 1)
                replay = invoke("run", ADDER, "--vectors", "-", "--quiet", data=p.stdout)
                self.assertEqual(replay.returncode, 0, replay.stderr)
                grade = invoke("faults", ADDER, "--vectors", "-", "--stats", "--quiet", data=p.stdout)
                self.assertEqual(grade.returncode, 0, grade.stderr)
                self.assertEqual(stats(grade)["detected"], count)
                if outputs == "result[8],result[4]":
                    self.assertEqual(p.stdout, (ROOT / "examples/nine.csv").read_text())

    def test_published_probe_choices(self):
        rows = list(csv.DictReader((ROOT / "docs/probe-study.csv").read_text().splitlines()))
        page = (ROOT / "docs/probe-study.md").read_text()
        self.assertEqual(len(rows), 511)
        for n in range(1, 10):
            entries = [r for r in rows if int(r["observed_count"]) == n]
            best = min(entries, key=lambda r: (-int(r["detectable_faults"]), int(r["minimum_tests"]),
                                               r["observed_8_to_0"]))
            bits = [str(8-i) for i, b in enumerate(best["observed_8_to_0"]) if b == "1"]
            desc = ", ".join(bits) if n < 9 else "8 through 0"
            self.assertIn(f'| {n} | {desc} | {best["detectable_faults"]} | {best["minimum_tests"]} |', page)
        for i in range(8):
            r = rows[255 + 2**i]
            self.assertIn(f'| {i} | {r["detectable_faults"]} | {r["minimum_tests"]} |', page)

    def test_branching_and_work_limit(self):
        body = "input a 0\ninput b 0\ngate y XOR a b\nprobe y\n"
        args = ["faults", "-", "--minimum", "--stats"]
        p = invoke(*args, data=body)
        self.assertEqual(p.returncode, 0, p.stderr)
        details = stats(p)
        self.assertEqual(details["initial_bound"], 2)
        self.assertEqual(details["minimum_tests"], 3)
        self.assertGreater(details["branches"], 0)
        enough = invoke(*args, "--max-work", str(details["work"]), data=body)
        self.assertEqual((p.stdout, p.stderr), (enough.stdout, enough.stderr))
        short = invoke(*args, "--max-work", str(details["work"] - 1), data=body)
        self.assertEqual(short.returncode, 2)
        self.assertIn("max-work", short.stderr)
        self.assertEqual(short.stdout, "")
        quiet = invoke(*args, "--quiet", data=body)
        self.assertEqual(quiet.stderr, p.stderr)
        self.assertEqual(quiet.stdout, "")

    def test_search_with_more_than_64_targets_and_cases(self):
        # The first 65 targets require distinct singleton rows. Six more
        # encode both polarities of two independent bits and their XOR.
        names = [f"f{i}" for i in range(71)]
        body = "".join(f"const {name} 0\n" for name in names)
        rows = [{i} for i in range(65)]
        rows.extend({65 + a, 67 + b, 69 + (a ^ b)} for a in (0, 1) for b in (0, 1))
        vectors = io.StringIO()
        out = csv.writer(vectors, lineterminator="\n")
        out.writerow(["time_ns", *names])
        for i, group in enumerate(rows):
            out.writerow([i + 1, *("0" if j in group else "" for j in range(71))])
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "test matrix.csv"
            source.write_text(vectors.getvalue())
            p = invoke("faults", "-", "--vectors", source, "--sites", ",".join(names),
                       "--minimum", "--stats", data=body)
            self.assertEqual(p.returncode, 0, p.stderr)
            proof = stats(p)
            self.assertEqual(proof["minimum_tests"], 68)
            self.assertEqual(proof["constraints"], 71)
            self.assertGreater(proof["branches"], 0)
            chosen = [int(r[0]) - 1 for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]
            self.assertEqual(set().union(*(rows[i] for i in chosen)), set(range(71)))
            source.write_text(p.stdout)
            replay = invoke("run", "-", "--vectors", source, "--quiet", data=body)
            self.assertEqual(replay.returncode, 0, replay.stderr)

    def test_limits_and_libraries(self):
        for args in (["--minimum"], ["--only-undetected"], ["--compact"],
                     ["--max-work", "0"], ["--max-work", "2"]):
            p = invoke("faults", ADDER, "--minimum", *args)
            self.assertEqual(p.returncode, 2, (args, p.stderr))
            self.assertFalse(p.stdout)
        lib = ROOT / "examples/lib"
        args = ["--library", lib / "cell_or.ew", "--library", lib / "word.ew"]
        top = ROOT / "examples/library_adder.ew"
        p = invoke("faults", top, "--minimum", *args, "--stats")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(stats(p)["cases"], 512)
        replay = invoke("run", top, *args, "--quiet", "--vectors", "-", data=p.stdout)
        self.assertEqual(replay.returncode, 0, replay.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
