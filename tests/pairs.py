"""Direct replay and packed storage controls on the public CLI."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXED = "clock c 1\nconst z 00\ndff q z c init xx\n"
MEMORY = """clock tick 3/2 first 5
const a 00
const data 1
const wr 1
ram r a a data wr tick init 0 1 0 0
dff q r tick init 0 edge falling
probe r q
"""
MAX = str(2**64 - 1)


class PairedReplay(unittest.TestCase):
    def call(self, command, circuit, *args, status=0):
        text = "\n" in circuit
        p = subprocess.run([EXE, command, "-" if text else ROOT / "examples" / circuit, *args],
                           input=circuit if text else None, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, status, (p.stderr, args))
        if status == 2 or "--quiet" in args:
            self.assertEqual(p.stdout, "")
        return p

    def replay(self, circuit, pair, *args, status=0):
        return self.call("basins", circuit, "--replay-upset", pair, *args, status=status)

    def test_initialization_and_fixed_input_override(self):
        source = """clock c 2
input word 000
dff q word c init 111
at 3 word 001
probe word q
"""
        args = ("--state", "01x", "--set", "word[2:1]=10", "--set", "word[0]=1")
        p = self.call("run", source, *args, "--until", "6")
        self.assertEqual(p.stdout.splitlines()[1:], ["0,101,01x", "2,101,101", "3,001,101", "6,001,001"])
        f = self.call("check", source, "--storage", *args)
        self.assertEqual(f.stdout, "offset,bit,initial\n0,q[2],0\n1,q[1],1\n2,q[0],x\n")
        p = self.call("run", source+"at 0 word 111\n", *args, "--until", "6")
        self.assertIn("0,111,01x\n2,111,111\n", p.stdout)

    def test_nondefault_latency_and_held_input(self):
        net = "clock t 2\ninput d 1\ndff q d t init 1 after 3\nprobe q\n"
        self.assertEqual(self.call("run", net, "--state", "0", "--until", "6").stdout,
                         "time_ns,q\n0,0\n5,1\n")
        delayed = net.replace("input d 1", "input d 0")
        self.assertEqual(self.call("run", delayed, "--set", "d=1", "--until", "6").stdout,
                         "time_ns,q\n0,1\n")

    def test_mixed_polarity_ram_and_invisible_differences(self):
        layout = self.call("check", MEMORY, "--storage")
        self.assertEqual(layout.stdout, "offset,bit,initial\n0,r@0,0\n1,r@1,1\n2,r@2,0\n3,r@3,0\n4,q,0\n")
        for flipped in ("01001", "11000"):
            r = self.replay(MEMORY, "11001:"+flipped, "--recover-within", "1")
            self.assertEqual(r.stdout.splitlines()[1:],
                             [f"0,0,11001,{flipped},1", "1,7,11001,11001,0", "2,12,11001,11001,0"])
        p = self.replay(MEMORY, "11001:10001", "--stats", "--recover-within", MAX, status=1)
        self.assertIn("bits=r@1 outcome=different distance=0 phase_offset=none", p.stderr)
        self.assertIn("1,7,11001,10001,1", p.stdout)
        copies = [self.call("run", MEMORY, "--until", "12", "--state", s).stdout for s in ("11001", "10001")]
        self.assertEqual(copies[0], copies[1])

    def test_ram_image_and_packed_override_order(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "words.hex"
            image.write_text("1 0 1 1\n")
            flags = ["--image", f"r={image}"]
            for args, want in ((flags, "10110"), (["--state", "01001", *flags], "01001"),
                               ([*flags, "--state", "x1011"], "x1011")):
                p = self.call("check", MEMORY, "--storage", *args)
                self.assertEqual("".join(row["initial"] for row in csv.DictReader(io.StringIO(p.stdout))), want)

    def test_time_limit_and_no_partial_reports(self):
        late = f"clock c 1 first {MAX}\ndff q q c init 0\n"
        self.assertTrue(self.replay(late, "0:1").stdout.endswith(f"1,{MAX},0,1,1\n"))
        force = f"clock c 1 first {MAX}\nconst z 1\ndff q z c init 1\n"
        for flags in ([], ["--quiet"]):
            self.replay(force, "1:0", *flags, status=2)
        p = self.replay(FIXED, "00:01", "--max-work", "32", "--stats")
        self.assertIn("work=32 ", p.stderr)
        self.replay(FIXED, "00:01", "--max-work", "31", status=2)
        self.replay(FIXED, "00:01", "--recover-within", "0", "--quiet", status=1)

    def test_malformed_inputs_and_new_flag_isolation(self):
        for pair in ("00:00", "00-10", "00:1", "x0:00", "00:1x", "01:00", "00:01:11"):
            self.replay(FIXED, pair, status=2)
        for flags in (["--states"], ["--cycles"], ["--upsets", "initial"], ["--details"],
                      ["--weight", "1"], ["--orbit", "00"], ["--replay-upset", "00:10"]):
            self.replay(FIXED, "00:01", *flags, status=2)
        for command in ("run", "check"):
            for flags in (["--state", "0"], ["--state", "000"], ["--state", "0z"],
                          ["--state", "01", "--state", "00"], ["--set", "q=01"]):
                self.call(command, FIXED, *flags, status=2)
            self.call(command, "input a 0\n", "--state", "0", status=2)
        self.call("run", FIXED, "--storage", status=2)
        self.call("check", FIXED, "--storage", "--storage", status=2)
        self.assertEqual(self.call("check", "input a 0\n", "--storage").stdout, "offset,bit,initial\n")

    def test_seeds_across_analyses(self):
        # Rewriting only the two declarations must give identical reports.
        net = (ROOT / "examples/bcd.ew").read_text()
        changed = net.replace("input step 0", "input step 1").replace("init 0000", "init 0111")
        seeds = ["--set", "step=1", "--state", "0111"]
        for command, args in [
            ("capture", ["--register", "digit", "--until", "6"]),
            ("margins", ["--setup", "0", "--hold", "0", "--until", "6", "--signals", "digit"]),
            ("switching", ["--until", "6", "--signals", "digit", "--group", "total"]),
            ("sweep", ["--delay", "tick=2:3", "--until", "6", "--signals", "digit"]),
            ("reach", ["--fixed", "--target", "digit=1001"]),
        ]:
            with self.subTest(command=command):
                self.assertEqual(self.call(command, net, *args, *seeds).stdout,
                                 self.call(command, changed, *args).stdout)
        net = (ROOT / "examples/thermostat.ew").read_text()
        changed = net.replace("init 0", "init 1").replace("temp 0000", "temp 0111")
        for command, args, code in (("histories", ["--depth", "3"], 0), ("verify", ["--stats"], 1)):
            a = self.call(command, net, "--state", "1", "--set", "temp=0111", "--fixed", *args, status=code)
            b = self.call(command, changed, "--fixed", *args, status=code)
            self.assertEqual((a.stdout, a.stderr), (b.stdout, b.stderr))

    def test_suite_and_reach_share_initialization(self):
        with tempfile.TemporaryDirectory() as folder:
            net = ROOT / "examples/bcd.ew"
            inputs = ["--state", "0111", "--set", "step=1"]
            rows = self.call("reach", "bcd.ew", *inputs, "--target", "digit=1001", "--fixed").stdout
            self.assertTrue(rows.endswith("0,0111\n2,1000\n6,1001\n"))
            replay = Path(folder) / "replay.csv"
            replay.write_text(rows)
            p = subprocess.run([EXE, "suite", net, replay, "--until", "6", *inputs],
                               capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_clocked_equivalence_despite_a_phase_shift(self):
        net = ROOT / "examples/scan4.ew"
        shared = ["--clocked", "--left-state", "0001010", "--signals", "echo", "--stats"]
        passing = self.call("equiv", "scan4.ew", net, *shared, "--right-state", "1001010")
        self.assertIn("result=equivalent", passing.stderr)
        failed = self.call("equiv", "scan4.ew", net, *shared, "--right-state", "0001110",
                           "--replay", status=1)
        self.assertIn("result=different depth=4 time_ns=12", failed.stderr)
        self.assertTrue(failed.stdout.endswith("10,1\n12,0\n"))
        for bad in (["--left-state", "0001010"], ["--clocked", "--state", "0001010"],
                    [*shared, "--left-state", "0001010"], ["--clocked", "--right-state", "01"]):
            self.call("equiv", "scan4.ew", net, *bad, status=2)

    def test_hamming_word_and_changed_table(self):
        for args, code, phase in (([], 0, "exact"), (["--image", "mask="+str(ROOT/"examples/trust.hex")],
                                                      1, "shifted")):
            p = self.replay("phase7.ew", "0000000:0000001", "--recover-within", "1", "--stats",
                            *args, status=code)
            rows = list(csv.DictReader(io.StringIO(p.stdout)))
            self.assertEqual(len(rows), 18)
            self.assertEqual([int(r["differing_bits"]) for r in rows[:3]], [1, 4, 3] if args else [1, 0, 0])
            self.assertIn(f"outcome={phase} distance=1 phase_offset={code}", p.stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
