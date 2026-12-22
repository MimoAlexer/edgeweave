"""Exercise witness replay, stream handling and CLI error paths."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / "examples"
REF = ROOT / "majority.ew"
DUT = ROOT / "majority_mux.ew"


class EquivEdges(unittest.TestCase):
    def cli(self, *args, status=0, stdin=""):
        result = subprocess.run([EXE, *args], text=True, input=stdin,
                                capture_output=True, timeout=8)
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.strip())
        return result

    def test_reference_replay(self):
        for limit in (1, 2, 99):
            result = self.cli("equiv", REF, DUT, "--ternary", "--replay", "--stats",
                              "--limit", str(limit), status=1)
            shown = min(limit, 2)
            self.assertIn(f"cases=27 differing_cases=2 reported={shown}", result.stderr)
            self.assertEqual(result.stdout, "time_ns,drive.a,drive.b,drive.c,expect.vote\n"
                             "18,x,0,0,0\n" + ("22,x,1,1,1\n" if shown == 2 else ""))
            self.cli("run", REF, "--vectors", "-", stdin=result.stdout)
            with tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / "mismatch.vcd"
                failure = self.cli("run", DUT, "--vectors", "-", "--vcd", output, "--stats",
                                   status=1, stdin=result.stdout)
                self.assertTrue(output.read_bytes())
                self.assertIn(f"checks={shown} failures={shown}", failure.stderr)
                self.assertIn("at 18 ns, expected vote=0, got x", failure.stderr)

    def test_both_stdin_directions(self):
        first = self.cli("equiv", REF, "-", "--ternary", stdin=DUT.read_text(), status=1)
        second = self.cli("equiv", "-", DUT, "--ternary", stdin=REF.read_text(), status=1)
        self.assertEqual(first.stdout, second.stdout)
        self.assertTrue(first.stdout.endswith("18,x,0,0,0,x\n22,x,1,1,1,x\n"))
        self.cli("equiv", "-", "-", status=2)

    def test_quiet_limits_and_invalid_options(self):
        result = self.cli("equiv", REF, DUT, "--replay", "--ternary", "--limit", "0",
                          "--stats", status=1)
        self.assertEqual(result.stdout, "time_ns,drive.a,drive.b,drive.c,expect.vote\n")
        self.assertIn("differing_cases=2 reported=0", result.stderr)
        self.assertEqual(self.cli("equiv", REF, DUT, "--quiet").stdout, "")
        for option in ["--limit", "--limit 3 --limit 1", "--replay --replay", "--vectors -"]:
            self.cli("equiv", REF, DUT, *option.split(), status=2)
        self.cli("truth", REF, "--replay", status=2)
        self.cli("equiv", REF, status=2)

    def test_no_variables_and_nonzero_unused_lanes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "first.ew"
            path.write_text("gate q[3:0] SHR q 1\n")
            other = "gate tail[3:0] SHR tail 1\ngate q NOT tail\nprobe q\n"
            result = self.cli("equiv", path, "-", "--stats", stdin=other, status=1)
            self.assertIn("cases=1 differing_cases=1 reported=1", result.stderr)
            self.assertTrue(result.stdout.endswith("\n0,0000,1111\n"))


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
