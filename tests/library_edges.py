"""File boundaries, source mapping and output protection on the real CLI."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CELL = "module inv d -> q\ngate q NOT d\nend"
TOP = "# design\ninput d 0\nuse change inv d -> q\nprobe q"


class FileBoundary(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="module path ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cell = self.write("bit cell.ew", CELL)
        self.main = self.write("top design.ew", TOP)

    def write(self, name, body):
        path = self.root / name
        path.write_text(body, encoding="ascii")
        return path

    def run_cli(self, *args, code=2, stdin=None):
        p = subprocess.run([EXE, *args], input=stdin, cwd=self.root,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, code, (args, p.stderr, p.stdout))
        if code == 2:
            self.assertEqual(p.stdout, "")
        return p

    def test_definition_files_only(self):
        for stmt in ("input d 1", "clock tick 3", "until 2", "at 1 d 1",
                     "use x inv d -> y", "probe q", "end", "expect 1 q 1"):
            with self.subTest(stmt=stmt):
                bad = self.write("commands.ew", CELL + "\n\n" + stmt)
                p = self.run_cli("check", self.main, "--library", bad)
                self.assertIn(f"{bad}:line 5", p.stderr)
                self.assertIn("module definitions", p.stderr)
        empty = self.write("nothing.ew", "\n # unused")
        self.assertIn("no modules", self.run_cli("check", self.main, "--library", empty).stderr)
        self.assertIn("cannot open", self.run_cli("check", self.main, "--library", "absent").stderr)

    def test_modules_cannot_span_files(self):
        start = self.write("first.ew", "# preface\nmodule open d -> q")
        finish = self.write("second.ew", "gate q BUF d\nend")
        p = self.run_cli("check", self.main, "--library", start, "--library", finish)
        self.assertIn(f"{start}:line 2: unclosed module", p.stderr)
        p = self.run_cli("check", start, "--library", finish)
        self.assertIn(f"{start}: line 2: unclosed module", p.stderr)

    def test_forward_main_module_and_duplicate(self):
        wrapper = self.write("wrap.ew", "module box x -> y\nuse i inv x -> y\nend")
        body = TOP.replace("change inv", "change box") + "\n" + CELL
        p = self.run_cli("run", "-", "--library", wrapper, stdin=body, code=0)
        self.assertEqual(p.stdout, "time_ns,q\n0,1\n")
        p = self.run_cli("check", "-", "--library", self.cell, stdin=body)
        self.assertIn(f"{self.cell}:line 1: duplicate module", p.stderr)
        p = self.run_cli("check", self.main, "--library", self.cell, "--library", self.cell)
        self.assertIn("duplicate module 'inv'", p.stderr)

    def test_source_last_line_no_newline(self):
        nested = self.write("module two.ew", "#\n\nmodule bad a -> b\ngate b BUF unknown\nend")
        p = self.run_cli("check", self.main, "--library", self.cell, "--library", nested)
        self.assertIn(f"{nested}:line 4: unknown signal", p.stderr)
        self.write("module two.ew", CELL.replace(" inv ", " second "))
        for body in (CELL.replace("NOT d", "NOT unknown"), CELL.replace("NOT", "WRONG"),
                     CELL.replace("NOT d", "NOT d[77]")):
            first = self.write("module one.ew", body)
            p = self.run_cli("check", self.main, "--library", first, "--library", "module two.ew")
            self.assertIn(f"{first}:line 2:", p.stderr)
        p = self.run_cli("check", "-", "--library", self.cell, stdin=TOP.replace("probe q", "probe ghost"))
        self.assertIn("-: line 4:", p.stderr)
        self.assertNotIn(str(self.cell), p.stderr)

    def test_cycle_and_recursion_across_files(self):
        a = self.write("outer.ew", "module inv d -> q\nuse n other d -> q\nend")
        b = self.write("inner.ew", "module other d -> q\nuse n inv d -> q\nend")
        p = self.run_cli("check", self.main, "--library", a, "--library", b)
        self.assertIn(f"{b}:line 2: recursive module", p.stderr)
        loop = self.write("loop.ew", "module inv d -> q\ngate q XOR d q after 3\nend")
        p = self.run_cli("check", self.main, "--library", loop)
        self.assertIn(f"{loop}:line 2: combinational cycle", p.stderr)
        self.assertIn("q -> q", p.stderr)

    def test_analysis_local_line(self):
        delayed = self.write("delayed.ew", "\n\n" + CELL.replace("NOT d", "NOT d after 2"))
        for args in [("truth", self.main), ("xprop", self.main),
                     ("reach", self.main, "--target", "q=1")]:
            p = self.run_cli(*args, "--library", delayed)
            self.assertIn(f"{delayed}:line 4:", p.stderr)
            self.assertIn("zero-delay", p.stderr)

    def test_no_stealing_values(self):
        for args in [("--library",), ("--library", "-"), ("--library", ""),
                     ("--vcd", "--library", self.cell), ("--library", "--vcd", "oops"),
                     ("--left-library", self.cell), ("--right-library", self.cell)]:
            with self.subTest(args=args):
                self.run_cli("run", self.main, *args)
        self.assertEqual(set(self.root.iterdir()), {self.main, self.cell})
        p = self.run_cli("equiv", self.main, self.main, "--library", self.cell, "--left-library")
        self.assertIn("--left-library needs a file path", p.stderr)

    def test_vcd_rejects_every_library_alias(self):
        hard = self.root / "shared"
        os.link(self.cell, hard)
        link = self.root / "pointer"
        link.symlink_to(self.cell)
        optional = self.write("unused.ew", CELL.replace(" inv ", " alt "))
        for path in (self.cell, hard, link, optional):
            with self.subTest(path=path):
                p = self.run_cli("run", self.main, "--vcd", path,
                                 "--library", optional, "--library", self.cell)
                self.assertIn("symlink" if path == link else "module library", p.stderr)
                self.assertEqual(self.cell.read_text(), CELL)
                self.assertEqual(optional.read_text(), CELL.replace(" inv ", " alt "))
        self.assertEqual(list(self.root.glob(".edgeweave-*")), [])

    def test_suite_literal_after_delimiter(self):
        self.write("--library", "time_ns,d,q\n0,0,1\n1,1,0\n")
        p = self.run_cli("suite", self.main, "--library", self.cell,
                         "--", "--library", code=0)
        self.assertIn("--library,pass,", p.stdout)

    def test_nested_file_labels_and_adder_equivalence(self):
        top = ROOT / "examples/library_adder.ew"
        lib = ROOT / "examples/lib"
        common = ["--library", lib / "word.ew"]
        cell = lib / "cell_or.ew"
        opts = [*common, "--left-library", cell, "--right-library", lib / "cell_xor.ew"]
        p = self.run_cli("equiv", top, top, *opts, "--stats", code=0)
        self.assertIn("cases=512 differing_cases=0", p.stderr)
        p = self.run_cli("equiv", top, top, *opts, "--stats", "--ternary", "--limit", "1", code=1)
        self.assertIn("cases=19683 differing_cases=2322", p.stderr)
        self.assertIn("250,0001,000x,1,0001x,000xx", p.stdout)
        p = self.run_cli("cone", top, *common, "--library", cell, "--signals", "result[0]",
                         "--format", "json", code=0)
        nodes = {n["name"]: (n.get("library_index"), n["line"]) for n in json.loads(p.stdout)["nodes"]}
        self.assertEqual(nodes["result[0]"], (None, 6))
        self.assertEqual(nodes["sum[0]"], (1, 9))
        self.assertEqual(nodes["dut__bit0__partial"], (2, 3))
        self.assertNotIn(str(ROOT), p.stdout)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()

