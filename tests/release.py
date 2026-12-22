"""Exercise the installed CLI and independently decode its scalar VCD output."""

import csv
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def read_vcd(text, horizon):
    """Reconstruct CSV rows while rejecting incomplete or redundant changes."""
    tokens = iter(text.split())
    names = {}
    scale = None
    depth = 0
    for directive in tokens:
        fields = []
        for word in tokens:
            if word == "$end":
                break
            fields.append(word)
        else:
            raise ValueError(f"unterminated {directive}")
        if directive == "$timescale":
            scale = "".join(fields)
        elif directive == "$scope":
            depth += 1
        elif directive == "$upscope":
            depth -= 1
        elif directive == "$var":
            kind, width, code, name = fields
            if kind not in ("wire", "reg", "logic") or width != "1" or depth < 1:
                raise ValueError(f"invalid scalar declaration {fields}")
            if code in names or not all(33 <= ord(c) <= 126 for c in code):
                raise ValueError(f"bad or repeated identifier {code}")
            names[code] = name
        elif directive == "$enddefinitions":
            break
        elif directive not in ("$comment", "$date", "$version"):
            raise ValueError(f"unexpected VCD directive {directive}")
    else:
        raise ValueError("missing $enddefinitions")
    if scale != "1ns" or depth or not names:
        raise ValueError("invalid timescale, scopes, or declarations")

    rows = [["time_ns", *names.values()]]
    values = {}
    changed = set()
    now = 0
    dumping = initialized = False
    for word in tokens:
        if word.startswith("#"):
            stamp = int(word[1:])
            if dumping or stamp < now or stamp > horizon:
                raise ValueError(f"bad timestamp {word} after {now}")
            if changed:
                rows.append([str(now), *[values[k] for k in names]])
                changed.clear()
            elif now and now != horizon:
                raise ValueError(f"empty timestamp at {now}")
            now = stamp
        elif word == "$dumpvars" and now == 0 and not (dumping or initialized):
            dumping = True
        elif word == "$end" and dumping:
            if values.keys() != names.keys():
                raise ValueError("incomplete initial dump")
            dumping = False
            initialized = True
        else:
            value, code = word[0].lower(), word[1:]
            if not (dumping or initialized) or value not in "01x" or code not in names:
                raise ValueError(f"unexpected VCD token {word!r}")
            if code in changed or values.get(code) == value:
                raise ValueError(f"repeated change of {names[code]} at {now}")
            changed.add(code)
            values[code] = value
    if not initialized or (not changed and now != horizon):
        raise ValueError("missing initial dump or empty nonterminal timestamp")
    if changed:
        rows.append([str(now), *[values[k] for k in names]])
    return rows


# At 5 and 15 ns, A and q move together. Their XOR must stay low in both traces.
CIRCUIT = """\
input A 0
clock clk 5
dff q A clk init 0
gate mix XOR A q
at 5 A 1
at 9 A x
at 14 A 1
at 15 A 0
at 17 A 1
probe mix q
until 20
"""


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="edgeweave release ")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.src = self.root / "input design.ew"
        self.src.write_text(CIRCUIT, encoding="ascii")
        self.vcd = self.root / "run trace.vcd"

    def cli(self, *args, code=0):
        result = subprocess.run([EXE, *args], cwd=self.root, capture_output=True,
                                text=True, timeout=10)
        self.assertEqual(result.returncode, code, f"{args!r}\n{result.stderr}\n{result.stdout}")
        if code:
            self.assertTrue(result.stderr.strip(), f"missing diagnostic for {args!r}")
        return result

    def test_usage_and_bad_arguments(self):
        for option in ("--help", "--version"):
            result = self.cli(option)
            self.assertTrue((result.stdout + result.stderr).strip())
        self.cli("check", self.src)
        for args in [(), ("unknown",), ("check",), ("run",), ("run", "missing.ew")]:
            with self.subTest(args=args):
                self.cli(*args, code=2)
        for options in [("--vcd",), ("--until",), ("--unknown",), ("extra.ew",),
                        ("--until", "-1"), ("--until", "5ns"), ("--until", "1.5"),
                        ("--until", "18446744073709551616")]:
            with self.subTest(options=options):
                self.cli("run", self.src, *options, code=2)

    def test_horizon_and_settled_traces(self):
        expected = [["time_ns", "mix", "q"], ["0", "0", "0"], ["5", "0", "1"],
                    ["9", "x", "1"], ["14", "0", "1"], ["15", "0", "0"],
                    ["17", "1", "0"], ["25", "0", "1"]]
        for end in (0, 15, 20, 26):
            with self.subTest(until=end):
                flags = [] if end == 20 else ["--until", str(end)]
                result = self.cli("run", self.src, "--vcd", self.vcd, *flags)
                rows = list(csv.reader(io.StringIO(result.stdout)))
                self.assertEqual(rows, expected[:1] + [r for r in expected[1:] if int(r[0]) <= end])
                self.assertEqual(read_vcd(self.vcd.read_text(), end), rows)
                second = self.root / "repeat.vcd"
                repeat = self.cli("run", self.src, *flags, "--quiet", "--stats", "--vcd", second)
                self.assertEqual(repeat.stdout, "")
                self.assertTrue(repeat.stderr.strip())
                self.assertEqual(second.read_bytes(), self.vcd.read_bytes())

    def test_wide_waveform(self):
        # More signals than there are single-character printable VCD identifiers.
        names = [f"pin{i}" for i in range(128)]
        lines = ["input A x"]
        for i, name in enumerate(names):
            gate = "NOT" if i % 2 else "BUF"
            lines.append(f"gate {name} {gate} A")
        lines.extend(["at 1 A 1", "at 2 A 1", "at 3 A 0", "at 4 A x",
                      "probe " + " ".join(reversed(names)), "until 4"])
        self.src.write_text("\n".join(lines) + "\n", encoding="ascii")
        result = self.cli("run", self.src, "--vcd", self.vcd)
        rows = list(csv.reader(io.StringIO(result.stdout)))
        self.assertEqual(rows, [["time_ns", *reversed(names)], ["0", *("x" * 128)],
                                ["1", *("01" * 64)], ["3", *("10" * 64)], ["4", *("x" * 128)]])
        self.assertEqual(read_vcd(self.vcd.read_text(), 4), rows)

    def test_safe_destination(self):
        via_symlink = self.root / "symlink.vcd"
        via_hardlink = self.root / "hardlink.vcd"
        via_symlink.symlink_to(self.src)
        os.link(self.src, via_hardlink)
        for target in (self.src, via_symlink, via_hardlink):
            with self.subTest(target=target):
                self.cli("run", self.src, "--vcd", target, code=2)
                self.assertEqual(self.src.read_text(), CIRCUIT)
                self.assertTrue(target.samefile(self.src))
        self.cli("run", self.src, "--vcd", self.root, code=2)
        self.cli("run", self.src, "--vcd", self.root / "absent" / "trace.vcd", code=2)
        self.vcd.write_text("previous trace\n")
        self.src.write_text("gate o NOT absent\nuntil 20\n")
        self.cli("run", self.src, "--vcd", self.vcd, code=2)
        self.assertEqual(self.vcd.read_text(), "previous trace\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/release.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
