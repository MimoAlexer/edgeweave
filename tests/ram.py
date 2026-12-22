"""Black-box RAM tests using concrete write alternatives and dense read histories."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import unittest


def indexes(address):
    digits = ("01" if b == "x" else b for b in address)
    return [int("".join(bits), 2) for bits in itertools.product(*digits)]


def agree(words):
    return "".join(bits[0] if len(set(bits)) == 1 else "x" for bits in zip(*set(words)))


def write(memory, address, data, enable):
    # Branch on every concrete choice of write control and address, then
    # collapse each cell independently at this edge.
    choices = list(itertools.product(indexes(address), indexes(enable)))
    return [agree(data if load and loc == i else word for loc, load in choices)
            for i, word in enumerate(memory)]


def label(name, width):
    return name if width == 1 else f"{name}[{width - 1}:0]"


def fixture(seed):
    rng = random.Random(seed)
    bits = 1 + seed % 4
    width = (1, 3, 7, 12, 5)[seed % 5]
    delay = (1, 2, 3, 5, 7)[seed % 5]

    def word(size):
        return "".join(rng.choices("000111x", k=size))

    memory = [word(width) for _ in range(1 << bits)]
    init = " ".join(memory)
    lines = ["input clk 0", "input rd " + "0" * bits, "input wr " + "0" * bits,
             "input data " + "0" * width, "input en 0",
             f"ram q rd wr data en clk init {init}",
             f"ram late rd wr data en clk init {init} after {delay}",
             "dff saved q clk init " + "0" * width, "dff saved_late late clk init " + "1" * width,
             "probe clk rd q late saved saved_late", "until 88"]
    rows = [["time_ns", "clk", label("rd", bits),
             *(label(n, width) for n in ("q", "late", "saved", "saved_late"))]]
    inputs = {"clk": "0", "rd": "0" * bits, "wr": "0" * bits, "data": "0" * width, "en": "0"}
    saved, saved_late = "0" * width, "1" * width
    history = []
    late = ["x"] * width
    for t in range(89):
        old_clk = inputs["clk"]
        # The initial override, changes through x, and repeated clock levels
        # must not create phantom writes. Force some simultaneous drives.
        clk = "10x10101"[t] if t < 8 else rng.choice("0011x")
        updates = {"clk": clk}
        if t % 3 == 0 or rng.random() < 0.4:
            updates["rd"] = word(bits)
        if t % 3 == 0 or rng.random() < 0.6:
            updates.update(wr=word(bits), data=word(width), en=rng.choice("011x"))
        if t % 9 == 0:
            updates["wr"] = updates["rd"]
        for pin, value in updates.items():
            lines.append(f"at {t} {pin} {value}")
        inputs.update(updates)
        addresses = indexes(inputs["rd"])

        # A stable desired pin over [t-delay,t) has arrived before sampling.
        if t >= delay:
            for lane, values in enumerate(zip(*history[-delay:])):
                if len(set(values)) == 1:
                    late[lane] = values[0]
        if t and old_clk + clk == "01":
            saved = agree(memory[i] for i in addresses)
            saved_late = "".join(late)
            memory = write(memory, inputs["wr"], inputs["data"], inputs["en"])
        history.append(agree(memory[i] for i in addresses))
        state = [clk, inputs["rd"], history[-1], "".join(late), saved, saved_late]
        if not t or rows[-1][1:] != state:
            rows.append([str(t), *state])
    return "\n".join(lines) + "\n", rows


class Ram(unittest.TestCase):
    def verify(self, net, expected):
        result = subprocess.run([EXE, "run", "-"], input=net, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
        for i, (got, want) in enumerate(itertools.zip_longest(rows, expected)):
            self.assertEqual(got, want, f"CSV row {i}")

    def test_collision_with_new_read_address(self):
        self.verify("""clock tick 2
input rd 0
input wr 0
input data 0000
input en 1
ram q rd wr data en tick init 0011 1010
dff captured q tick init 1111
at 2 rd 1
at 2 wr 1
at 2 data 1100
at 6 rd 0
at 6 data 0110
at 7 rd 1
at 10 en 0
expect 2 q 1100
expect 2 captured 1010
probe q captured
until 10
""", [["time_ns", "q[3:0]", "captured[3:0]"],
      ["0", "0011", "1111"], ["2", "1100", "1010"], ["6", "0011", "0011"],
      ["7", "0110", "0011"], ["10", "0110", "0110"]])

    def test_partial_address_and_uncertain_enable(self):
        self.verify("""clock tick 1
input rd 00
input wr 0x
input data 0101
input en 1
ram q rd wr data en tick init 0001 0011 1001 1011
at 2 rd 01
at 3 rd 10
at 3 wr 10
at 3 data 1011
at 3 en x
at 4 rd 11
at 5 en 0
at 5 rd 1x
at 6 rd x0
at 7 en 1
at 7 wr 00
at 7 rd 00
at 7 data 1111
probe q
until 7
""", [["time_ns", "q[3:0]"], ["0", "0001"], ["1", "0x01"], ["2", "0xx1"],
      ["3", "10x1"], ["4", "1011"], ["5", "10x1"], ["6", "xxx1"], ["7", "1111"]])

    def test_read_delay_and_coincident_samples(self):
        # At t=3 the read address changes, but the low bit still becomes 1
        # at t=4. The write at t=6 must not restart the high bit's timer.
        self.verify("""clock clk 2
input rd 0
input wr 0
input data 11
input en 1
ram q rd wr data en clk init 00 01 after 2
dff captured q clk init 11
at 3 rd 1
at 5 rd 0
at 6 data 10
at 10 en 0
probe q captured
until 10
""", [["time_ns", "q[1:0]", "captured[1:0]"], ["0", "xx", "11"], ["2", "00", "00"],
      ["4", "01", "00"], ["6", "01", "01"], ["7", "11", "01"],
      ["8", "10", "01"], ["10", "10", "10"]])

    def test_maximum_depth_and_width(self):
        words = [f"{i:08b}" + "0" * 56 for i in range(256)]
        net = ["clock tick 1", "input rd 11111111", "input wr 00000000",
               "input data " + "1" * 64, "input en 1",
               "ram q rd wr data en tick init " + " ".join(words),
               "at 1 rd 00000000", "at 2 rd xxxxxxxx", "at 3 en 0",
               "at 3 rd 10000000", "at 4 rd 11111111", "probe q", "until 4"]
        self.verify("\n".join(net), [["time_ns", "q[63:0]"], ["0", words[255]],
                                     ["1", "1" * 64], ["2", "x" * 64],
                                     ["3", words[128]], ["4", words[255]]])

    def test_dense_random_memory(self):
        for seed in range(20):
            with self.subTest(seed=seed):
                self.verify(*fixture(seed))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/ram.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
