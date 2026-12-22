"""Sparse write scheduling and simultaneous memory feedback through the CLI."""

from pathlib import Path
import subprocess
import sys
import unittest


class ScheduledBanks(unittest.TestCase):
    def run_net(self, design):
        result = subprocess.run([EXE, "run", "-", "--stats", "--quiet"], input=design,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(result.stdout)
        return {k: int(v) for k, v in (item.split("=") for item in result.stderr.split())}

    def test_candidate_rows(self):
        net = """clock tick 1
input we 0
input wa 0x0
input ra 001
input data 0101
ram q ra wa data we tick init 0000 0000 0000 0000 0000 0000 0000 0000
at 2 we 1
at 4 wa 1xx
at 6 wa 001
at 8 we x
at 8 data 1111
at 10 we 0
expect 3 q 0000
expect 5 q 0000
expect 7 q 0101
expect 9 q x1x1
expect 11 q x1x1
until 12
"""
        stats = self.run_net(net)
        self.assertEqual(stats["ram_samples"], (0 + 2 + 4 + 1 + 1 + 0) * 4)
        self.assertEqual(stats["captures"], 6 * 8 * 4)

    def test_disabled_large_bank(self):
        words = " ".join(["0" * 64] * 256)
        net = f"""clock tick 1
input addr xxxxxxxx
input data {'1' * 64}
input we 0
ram q addr addr data we tick init {words}
always 0 4096 q {'0' * 64}
until 4096
"""
        stats = self.run_net(net)
        self.assertEqual(stats["captures"], 256 * 64 * 2048)
        self.assertEqual(stats["ram_samples"], 0)
        self.assertEqual(stats["gate_evals"], 255 * 64 + 2 * 255 + 8)

    def test_two_banks_and_register_exchange(self):
        net = """clock clk 2
input en 1
input row 0
ram a row row b en clk init 00 xx
ram b row row a en clk init 11 xx
dff saved a clk init xx
expect 2 a 11
expect 2 b 00
expect 2 saved 00
expect 6 a 00
expect 6 b 11
expect 6 saved 11
until 6
"""
        stats = self.run_net(net)
        self.assertEqual(stats["ram_samples"], 8)
        self.assertEqual(stats["captures"], 20)

    def test_independent_clocks_and_decoded_enable(self):
        net = """clock first 2
clock second 3
input row 0
input start 0
gate en BUF start after 2
input one 1
ram a row row one en first init 0 x
ram b row row a en second init 0 x
at 4 start 1
at 8 start 0
expect 2 a 0
expect 3 b 0
expect 6 a 1
expect 9 b 1
expect 10 a 1
until 15
"""
        self.assertEqual(self.run_net(net)["ram_samples"], 2)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
