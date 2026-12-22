"""Differential tests for sparse ROM and RAM overlays via the public CLI."""

import csv
import io
import itertools
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


def make_image(width, seed):
    """Construct the expected binary words first, then encode just the writes."""
    rng = random.Random(seed)
    digits = (width + 3) // 4
    patches = {}

    def emit(index, mode):
        raw = (1 << width) - 1 if not index else rng.getrandbits(width)
        bits = format(raw, f"0{width}b")
        token = format(raw, f"0{digits}X")
        if mode == "binary":
            bits = "x" + bits[1:] if width == 1 else bits[0] + "x" + bits[2:]
            token = "b:" + bits
        elif mode in ("top", "inner"):
            # Count from the right so a partial top nibble contributes only
            # the bits that actually belong to the declared word.
            offset = digits - 1 if mode == "top" else (digits - 1) // 2
            start = max(0, width - 4 * (offset + 1))
            stop = width - 4 * offset
            bits = bits[:start] + "x" * (stop - start) + bits[stop:]
            p = digits - 1 - offset
            token = token[:p] + ("X" if mode == "top" else "x") + token[p + 1:]
        else:
            token = token.lower()
        patches[index] = bits
        return token

    lines = [
        "# Start at zero, then seek out of order.",
        f"  {emit(0, 'hex')}\t{emit(1, 'top')}   # two sequential entries",
        f"{emit(2, 'binary')}",
        "",
        f"@a  {emit(10, 'inner')} {emit(11, 'hex')}",
        f"@04\t{emit(4, 'binary')}  {emit(5, 'hex')}",
        f"@F {emit(15, 'top')}",
        f"@8 {emit(8, 'inner')}  # last line has no newline",
    ]
    return "\r\n".join(lines), patches


def overlay(base, patches):
    return [patches.get(i, word) for i, word in enumerate(base)]


def read(table, address):
    compatible = [word for i, word in enumerate(table)
                  if all(a == "x" or a == b for a, b in zip(address, f"{i:04b}"))]
    return "".join(bits[0] if len(set(bits)) == 1 else "x" for bits in zip(*compatible))


def label(name, width):
    return name if width == 1 else f"{name}[{width - 1}:0]"


class Images(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="edgeweave images ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def image(self, name, words):
        path = self.root / name
        path.write_bytes(words.encode("ascii"))
        return path

    def cli(self, command, net, *args, code=0):
        result = subprocess.run([EXE, command, "-", *args], input=net, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, code, f"{command} {args!r}\n{result.stderr}")
        if code:
            self.assertTrue(result.stderr.strip())
        return result.stdout

    def equivalent(self, command, loaded, explicit, images, *args):
        options = [arg for name, path in images for arg in ("--image", f"{name}={path}")]
        self.cli("check", explicit)
        self.cli("check", loaded, *options)
        expected = self.cli(command, explicit, *args)
        actual = self.cli(command, loaded, *options, *args)
        self.assertEqual(actual, expected)
        return list(csv.reader(io.StringIO(actual), strict=True))

    def test_ternary_rom_fill_and_existing_words(self):
        for width in (1, 3, 5, 7, 10, 13, 31, 64, 69):
            with self.subTest(width=width):
                first, patches = make_image(width, width)
                second, changes = make_image(width, width + 701)
                path_a = self.image("first table.hex", first)
                path_b = self.image("second table.hex", second)
                fill = ("10x" * width)[:width]
                base = [format((13 * i + 3) % (1 << width), f"0{width}b") for i in range(16)]
                front = overlay([fill] * 16, patches)
                back = overlay(base, changes)
                net = "input addr 0000\nrom front addr {}\nrom back addr {}\nprobe addr front back\n"
                loaded = net.format(f"fill 16 {fill}", " ".join(base))
                explicit = net.format(" ".join(front), " ".join(back))
                rows = self.equivalent("truth", loaded, explicit,
                                       [("back", path_b), ("front", path_a)], "--ternary")
                expected = [["time_ns", "drive.addr[3:0]", label("expect.front", width),
                             label("expect.back", width)]]
                for t, bits in enumerate(itertools.product("01x", repeat=4)):
                    addr = "".join(bits)
                    expected.append([str(t), addr, read(front, addr), read(back, addr)])
                self.assertEqual(rows, expected)

    def test_literal_nibbles_and_delayed_rom(self):
        image = self.image("literal.hex", "1f 0A X3 b:1x001 # four entries\n@A 1x 0F\n@4 b:10xx0\n@F xX")
        table = ["11111", "01010", "x0011", "1x001", "10xx0", "10101", "10101", "10101",
                 "10101", "10101", "1xxxx", "01111", "10101", "10101", "10101", "xxxxx"]
        net = """input addr 0000
rom code addr {} after 2
at 3 addr 0001
at 4 addr 0010
at 8 addr 0011
at 11 addr 0100
at 15 addr 1010
at 19 addr 1011
at 23 addr 0110
at 26 addr 1111
at 29 addr 101x
expect 2 code 11111
expect 6 code x0011
expect 25 code 10101
probe addr code
until 34
"""
        self.equivalent("run", net.format("fill 16 10101"), net.format(" ".join(table)), [("code", image)])

    def test_rising_writes_and_simultaneous_memory_overlays(self):
        for width in (1, 7, 13, 63, 64):
            with self.subTest(width=width):
                text, patches = make_image(width, 900 + width)
                image = self.image("initial contents.hex", text)
                fill = ("x001" * width)[:width]
                table = overlay([fill] * 16, patches)
                words = " ".join(table)
                zero = "0" * width
                lines = ["clock tick 2", "input rd 0000", "input wr 0000", "input we 1",
                         "input data " + zero, "ram live rd wr data we tick init {}",
                         "ram slow rd wr data we tick init {} after 3", "rom frozen rd {}",
                         "dff prior live tick init " + zero, "probe tick rd live slow frozen prior",
                         f"expect 0 live {table[0]}", f"expect 2 prior {table[0]}",
                         f"expect 2 live {zero}", f"expect 2 frozen {table[0]}", "until 77"]
                # Visit the overlaid cells, holes, ambiguous addresses, and
                # simultaneous read/write collisions with uncertain enables.
                rng = random.Random(251 + width)
                for i in range(1, 19):
                    t = 2 + 4 * i
                    rd = f"{i % 16:04b}" if i < 16 else ("x010", "0x11", "xxxx")[i - 16]
                    wr = rd if i % 2 else "".join(rng.choices("0011x", k=4))
                    data = "".join(rng.choices("0011x", k=width))
                    lines.extend([f"at {t} rd {rd}", f"at {t} wr {wr}", f"at {t} data {data}",
                                  f"at {t} we {'01x'[i % 3]}"])
                net = "\n".join(lines) + "\n"
                loaded = net.format(*([f"fill 16 {fill}"] * 3))
                explicit = net.format(words, words, words)
                self.equivalent("run", loaded, explicit,
                                [("slow", image), ("frozen", image), ("live", image)])

    def test_reject_invalid_images(self):
        net = "input addr 0000\nrom y addr fill 16 00000\nprobe y\n"
        for text in ["@A 00 @a 01", "@10 00", "@F 01 02", "20", "0", "000", "0g", "b:1001"]:
            path = self.image("bad.hex", text)
            for command in ("check", "run", "truth"):
                with self.subTest(image=text, command=command):
                    self.cli(command, net, "--image", f"y={path}", code=2)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/images.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
