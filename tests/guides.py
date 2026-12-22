"""Use the exact circuit snippets that a reader copies from the guides."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def blocks(name, lang="text"):
    doc = (ROOT / name).read_text()
    return re.findall(r"^~~~" + lang + r"\n(.*?)^~~~$", doc, re.MULTILINE | re.DOTALL)


class Guides(unittest.TestCase):
    def run_circuit(self, netlist):
        result = subprocess.run([EXE, "run", "-"], input=netlist, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_first_run(self):
        counter, toggle, trace, *_ = blocks("README.md")
        output = self.run_circuit((ROOT / "examples/counter.ew").read_text())
        self.assertTrue(output.startswith(counter))
        self.assertEqual(self.run_circuit(toggle), trace)

    def test_reference_examples(self):
        self.run_circuit(blocks("docs/language.md")[2])
        for example in blocks("docs/modules.md", "ew"):
            self.run_circuit(example)
        for example in blocks("docs/memory.md"):
            self.run_circuit(example)
        add, shift = blocks("docs/words.md")
        self.run_circuit(add)
        self.assertEqual(self.run_circuit(shift), blocks("docs/words.md", "csv")[-1])

    def test_signed_midpoint(self):
        p = subprocess.run([EXE, "run", ROOT / "examples/midpoint.ew", "--vectors",
                            ROOT / "examples/midpoint.csv"], text=True, capture_output=True,
                           timeout=10, check=True)
        self.assertEqual(p.stdout, blocks("docs/midpoint.md", "csv")[0])

    def test_signed_thermostat(self):
        circuit = ROOT / "examples/thermostat.ew"
        for args, expected in ((["verify", circuit, "--cover"], "5,0011,0\n15,1000,1\n"),
                               (["histories", circuit, "--depth", "2"], "2,15,256,50,206,0,0\n")):
            p = subprocess.run([EXE, *args], text=True, capture_output=True, timeout=10, check=True)
            self.assertTrue(p.stdout.endswith(expected), p.stdout)

    def test_fault_reports(self):
        site_report, compact, source, result = blocks("docs/faults.md", "csv")
        data = ROOT / "examples/ripple_sparse.csv"
        self.assertEqual(data.read_text(), source)
        p = subprocess.run([EXE, "faults", ROOT / "examples/ripple8.ew", "--vectors", data,
                            "--sites", "result[8],result[0]"], capture_output=True, text=True,
                           timeout=10, check=True)
        self.assertEqual(p.stdout, result)
        for options, expected in zip([["--sites", "ab,vote"], ["--compact"]], [site_report, compact]):
            p = subprocess.run([EXE, "faults", ROOT / "examples/majority.ew", *options],
                               text=True, capture_output=True, check=True, timeout=10)
            self.assertEqual(p.stdout, expected)
        p = subprocess.run([EXE, "faults", ROOT / "examples/ripple8.ew", "--compact"],
                           text=True, capture_output=True, check=True, timeout=30)
        self.assertEqual(p.stdout, blocks("docs/fault-study.md", "csv")[0])
        self.assertEqual(p.stdout, (ROOT / "examples/ripple_tests.csv").read_text())

    def test_module_comparison(self):
        design = ROOT / "examples/library_adder.ew"
        lib = ROOT / "examples/lib"
        p = subprocess.run([EXE, "equiv", design, design, "--library", lib / "word.ew",
                            "--left-library", lib / "cell_or.ew", "--right-library", lib / "cell_xor.ew",
                            "--ternary", "--limit", "1"], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout, blocks("docs/modules.md", "csv")[0])

    def test_transaction(self):
        design = ROOT / "examples/transaction.ew"
        p = subprocess.run([EXE, "capture", design, "--register", "word", "--only-hidden"],
                           text=True, capture_output=True, timeout=10, check=True)
        self.assertEqual(p.stdout, blocks("docs/sampled.md", "csv")[0])

    def test_history_examples(self):
        observed, summary = blocks("docs/histories.md", "csv")
        case = ROOT / "examples"
        p = subprocess.run([EXE, "capture", case / "button_memory.ew", "--image", f"freeze={case / 'wrap.hex'}",
                            "--vectors", case / "hold_button.csv", "--phase", "sample", "--from", "305",
                            "--signals", "symbol,button,count,ready,drop", "--register", "count"],
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout, observed)
        p = subprocess.run([EXE, "histories", case / "one_shot.ew", "--depth", "2"],
                           text=True, capture_output=True, check=True, timeout=10)
        self.assertEqual(p.stdout, summary)

    def test_shortest_stream(self):
        design = ROOT / "examples/serial_majority.ew"
        stream = subprocess.run([EXE, "verify", design, "--cover"], text=True, capture_output=True,
                                check=True, timeout=15).stdout
        p = subprocess.run([EXE, "capture", design, "--vectors", "-", "--register", "filtered",
                            "--phase", "sample", "--signals", "serial,window,majority,primed"],
                           input=stream, text=True, capture_output=True, check=True, timeout=15)
        self.assertEqual(p.stdout, blocks("docs/cover.md", "csv")[0])

    def test_button_replay(self):
        design = ROOT / "examples/debounce.ew"
        patch = f"freeze={ROOT / 'examples/wrap.hex'}"
        witness = subprocess.run([EXE, "verify", design, "--image", patch],
                                 text=True, capture_output=True, timeout=10)
        self.assertEqual(witness.returncode, 1, witness.stderr)
        p = subprocess.run([EXE, "capture", design, "--image", patch, "--vectors", "-", "--until", "315",
                            "--register", "count", "--from", "295", "--signals", "button,count,ready,drop",
                            "--phase", "sample"], input=witness.stdout,
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout, blocks("docs/verify.md", "csv")[0])

    def test_clock_walk(self):
        design = ROOT / "examples/clock_walk.ew"
        cases = [["run", design, "--signals", "miss,seen"],
                 ["capture", design, "--register", "seen", "--signals", "pulse",
                  "--phase", "sample", "--from", "1000"]]
        outputs = blocks("docs/clocks.md", "csv")
        self.assertEqual(len(cases), len(outputs))
        for cmd, expected in zip(cases, outputs):
            actual = subprocess.run([EXE, *cmd], text=True, capture_output=True, timeout=10, check=True)
            self.assertEqual(actual.stdout, expected)

    def test_capture_examples(self):
        cases = [["run", ROOT / "examples/hidden.ew"],
                 ["capture", ROOT / "examples/hidden.ew", "--register", "seen", "--only-hidden"],
                 ["capture", ROOT / "examples/hidden.ew", "--register", "seen", "--phase", "sample",
                  "--signals", "skew,seen"]]
        outputs = blocks("docs/capture.md", "csv")
        self.assertEqual(len(cases), len(outputs))
        for cmd, expected in zip(cases, outputs):
            actual = subprocess.run([EXE, *cmd], text=True, capture_output=True, timeout=10, check=True)
            self.assertEqual(actual.stdout, expected)

    def test_margin_examples(self):
        p = subprocess.run([EXE, "margins", ROOT / "examples/margins.ew", "--signals",
                            "direct,guarded,early", "--setup", "3", "--hold", "4", "--until", "58"],
                           capture_output=True, text=True, timeout=8)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout, blocks("docs/margins.md", "csv")[0])
        trace = subprocess.run([EXE, "run", ROOT / "examples/margins.ew", "--signals",
                                "tick,d,launch,skew,flag"], capture_output=True, text=True,
                               check=True, timeout=8)
        wave = subprocess.run([EXE, "wave", "-", "--from", "0", "--until", "14", "--width", "15"],
                              input=trace.stdout, capture_output=True, text=True, check=True, timeout=8)
        self.assertEqual(wave.stdout, blocks("docs/margins.md", "console")[0])

    def test_directional_paths(self):
        p = subprocess.run([EXE, "timing", ROOT / "examples/edge_path.ew", "--signals",
                            "straight,inverted", "--edges"], capture_output=True,
                           text=True, check=True, timeout=8)
        self.assertEqual(p.stdout, blocks("docs/timing.md", "csv")[1])

    def test_buffer_order(self):
        for netlist in blocks("docs/language.md", "ew"):
            self.run_circuit(netlist)
        p = subprocess.run([EXE, "run", ROOT / "examples/buffer_order.ew", "--vectors",
                            ROOT / "examples/pulse_train.csv", "--signals", "ordered,reversed"],
                           capture_output=True, text=True, check=True, timeout=8)
        self.assertEqual(p.stdout, blocks("docs/pulse-study.md", "csv")[0])

    def test_handoff(self):
        design = ROOT / "examples/mux_hazard.ew"
        trace = self.run_circuit(design.read_text())
        chart = subprocess.run([EXE, "wave", "-", "--signals", "select,mux,safe,sampled,guarded",
                                "--from", "35", "--until", "64", "--width", "30"],
                               input=trace, capture_output=True, check=True, text=True, timeout=8)
        self.assertEqual(chart.stdout, blocks("docs/hazard-study.md", "console")[0])
        report = subprocess.run([EXE, "sweep", design, "--delay", "mux=6:8", "--signals", "mux,sampled",
                                 "--from", "30", "--min-pulse", "8", "--only-failures", "--stats"],
                                text=True, capture_output=True, timeout=8)
        self.assertEqual(report.returncode, 1)
        self.assertEqual(report.stdout, blocks("docs/sweep.md", "csv")[0])

    def test_handoff_replay_guide(self):
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder) / "handoff.vcd"
            subprocess.run([EXE, "run", ROOT / "examples/mux_hazard.ew",
                            "--delay", "old_path=0:12", "--delay", "new_path=0:12", "--delay", "mux=0:12",
                            "--delay", "tick=40:64", "--case", "11560", "--signals",
                            "tick,select,old_path,new_path,consensus,mux,safe,sampled,guarded",
                            "--quiet", "--stats", "--vcd", trace], capture_output=True, check=True, timeout=8)
            result = subprocess.run([EXE, "wave", trace, "--from", "40", "--until", "61", "--width", "22"],
                                    text=True, capture_output=True, check=True, timeout=8)
        self.assertEqual(result.stdout, blocks("docs/sweep.md", "console")[0])

    def test_xprop_examples(self):
        outputs = blocks("docs/xprop.md", "csv")
        for i, options in enumerate(([], ["--examples"])):
            cmd = [EXE, "xprop", ROOT / "examples/unknown_carry.ew", *options]
            result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=8)
            self.assertEqual(result.stdout, outputs[i])

    def test_clocked_reports(self):
        reference = ROOT / "examples/bcd.ew"
        candidate = ROOT / "examples/bcd_rom.ew"
        patch = ROOT / "examples/bcd_fault.hex"
        result = subprocess.run([EXE, "equiv", reference, candidate, "--clocked",
                                 "--right-image", f"next={patch}"], capture_output=True,
                                text=True, timeout=8)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, blocks("docs/clocked.md", "csv")[0])
        payment = subprocess.run([EXE, "reach", ROOT / "examples/vending.ew",
                                  "--target", "vend=1", "--target", "credit=000"],
                                 capture_output=True, text=True, check=True, timeout=8)
        self.assertEqual(payment.stdout, blocks("docs/reach.md", "csv")[0])

    def test_assembly_walkthrough(self):
        with tempfile.TemporaryDirectory() as name:
            image = Path(name) / "triangle.hex"
            data = subprocess.run([EXE, "asm8", "-"], input=blocks("docs/assembly.md", "asm")[0],
                                  check=True, capture_output=True, text=True, timeout=8).stdout
            image.write_text(data)
            trace = subprocess.run([EXE, "run", ROOT / "examples/cpu.ew", "--image",
                                    f"instruction={image}", "--until", "745"],
                                   check=True, capture_output=True, text=True, timeout=8).stdout
            samples = subprocess.run([EXE, "sample", "-", "--clock", "tick",
                                      "--signals", "pc,a,b,halted", "--from", "685"],
                                     input=trace, check=True, capture_output=True, text=True, timeout=8)
            self.assertEqual(samples.stdout, blocks("docs/assembly.md", "csv")[0])

    def test_memory_image(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "patch.hex"
            path.write_text(blocks("docs/memory.md", "hex")[0])
            result = subprocess.run([EXE, "run", "-", "--image", f"code={path}"],
                                    input=blocks("docs/memory.md")[-1], capture_output=True,
                                    text=True, timeout=8, check=True)
            self.assertEqual(result.stdout, blocks("docs/memory.md", "csv")[-1])

    def test_processor_variant(self):
        program, checks = blocks("docs/processor.md")
        design = (ROOT / "examples/sum_cpu.ew").read_text().split("# The six additions")[0]
        netlist = re.sub(r"^rom instruction .*\n", program, design, flags=re.MULTILINE) + checks
        result = self.run_circuit(netlist)
        self.assertIn("27,1,011,11100000,00000101,00000000,1\n", result)

    def test_cli_help(self):
        result = subprocess.run([EXE, "--help"], check=True, capture_output=True, text=True)
        self.assertNotIn(r"\n", result.stdout)
        self.assertIn("rom NAME ADDRESS", result.stdout)
        self.assertIn("respond rising|falling|change", result.stdout)

    def test_local_links(self):
        for page in [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]:
            for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", page.read_text()):
                if "://" in target:
                    continue
                self.assertTrue((page.parent / target).is_file(), (page, target))


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
