"""Check sampled assertions against a dense pre-commit circuit model."""

from pathlib import Path
import random
import subprocess
import sys
import unittest


EDGES = {"stage": ("tick", "01"), "late": ("tick", "01"), "opposite": ("tick", "10"),
         "aligned": ("ext", "01"), "inverse": ("ext", "10")}


def xor(a, b):
    return "x" if "x" in (a, b) else str(int(a != b))


def mux(select, low, high):
    return low if low == high or select == "0" else high if select == "1" else "x"


def fixture(seed):
    rng = random.Random(5220 + seed)
    low, high = rng.sample(range(2, 7), 2)
    period = low + high
    first = rng.randint(3, 8)
    delay = (high, period, 2 * period + 1)[seed % 3]
    end = first + 7 * period + (high if seed % 2 else 0)
    lines = [f"clock tick {low}/{high} first {first}", "input din 1x0", "input ext x",
             "input en x", "input rst 0", "input mode x",
             "dff stage din tick init x01 enable en reset rst 101",
             f"dff late stage tick init 010 after {delay}",
             "dff opposite mix tick init 11x edge falling", "dff aligned mix ext init 100",
             "dff inverse stage ext init 000 edge falling", "gate mix XOR din stage",
             "gate guard XOR stage[1] mode", "gate cross XOR late opposite", f"until {end}"]
    samples = {q: [] for q in EDGES}
    state = {"stage": "x01", "late": "010", "opposite": "11x", "aligned": "100",
             "inverse": "000"}
    inputs = {"din": "1x0", "ext": "x", "en": "x", "rst": "0", "mode": "x"}
    launched = {}
    previous = {"tick": "0", "ext": "x"}
    for t in range(end + 1):
        if t == 1:
            changes = {"ext": "0"}
        elif t == first:
            changes = {"ext": "1", "din": "111", "en": "0", "rst": "1"}
        elif t == first + high:
            changes = {"ext": "0", "mode": "0", "rst": "0"}
        elif t > first + high:
            changes = {"ext": rng.choice("0011x"), "din": "".join(rng.choices("0011x", k=3)),
                       "en": rng.choice("0011x"), "rst": rng.choice("000001x"),
                       "mode": rng.choice("011x")}
        else:
            changes = {}
        inputs.update(changes)
        lines.extend(f"at {t} {name} {value}" for name, value in changes.items())
        tick = str(int(t >= first and (t - first) % period < high))
        state["late"] = launched.get(t - delay, state["late"])
        frame = dict(inputs, tick=tick, **state)
        frame["mix"] = "".join(map(xor, inputs["din"], state["stage"]))
        frame["guard"] = xor(state["stage"][1], inputs["mode"])
        frame["cross"] = "".join(map(xor, state["late"], state["opposite"]))
        # Every active register gets exactly the same immutable view of this time.
        for q, (clock, edge) in EDGES.items():
            if not t or previous[clock] + frame[clock] != edge:
                continue
            samples[q].append((t, frame))
            if q == "stage":
                state[q] = "".join(mux(frame["rst"], mux(frame["en"], old, d), reset)
                                   for old, d, reset in zip(frame["stage"], frame["din"], "101"))
            elif q == "late":
                launched[t] = frame["stage"]
            elif q == "inverse":
                state[q] = frame["stage"]
            else:
                state[q] = frame["mix"]
        previous = frame
    return lines, samples


def read(frame, ref):
    if "[" not in ref:
        return frame[ref]
    name, bounds = ref[:-1].split("[")
    ends = list(map(int, bounds.split(":")))
    return "".join(frame[name][-1 - i] for i in range(ends[0], ends[-1] - 1, -1))


def rules(samples, seed):
    rng = random.Random(520 + seed)
    targets = ("din", "mix[2:1]", "stage", "stage[1:0]", "late", "opposite", "aligned[1]",
               "inverse", "en", "rst", "mode", "guard", "cross", "tick", "ext")
    guards = (None, "guard", "mode", "en", "rst", "stage[0]", "late[2]", "mix[1]", "ext")
    for name, events in samples.items():
        clock, edge = EDGES[name]
        yield f"sampled {name} {clock} {edge[-1]}", len(events), 0
        for i in range(9):
            register = name + ("", "[2:1]", "[0]")[i % 3]
            target, guard = rng.choice(targets), guards[i]
            example = read(rng.choice(events)[1], target)
            if (seed + i) % 3:
                pattern = "".join("?" if rng.randrange(3) == 0 else s for s in example)
                statement = f"sampled {register} {target} {pattern}"
            else:
                pattern = None
                statement = f"sample_known {register} {target}"
            if guard:
                statement += " when " + guard
            passed = []
            for _, frame in events:
                value = read(frame, target)
                condition = read(frame, guard) if guard else "1"
                if condition == "0":
                    continue
                match = "x" not in value if pattern is None else all(
                    p == "?" or p == bit for p, bit in zip(pattern, value))
                passed.append(condition == "1" and match)
            yield statement, len(passed) or 1, passed.count(False) if passed else 1


class SampleRules(unittest.TestCase):
    def verify(self, lines, assertions):
        net = "\n".join(lines + [rule for rule, _, _ in assertions]) + "\n"
        checks = sum(count for _, count, _ in assertions)
        failures = sum(failed for _, _, failed in assertions)
        p = subprocess.run([EXE, "run", "-", "--stats", "--quiet"], input=net,
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, int(failures > 0), p.stderr)
        self.assertEqual(p.stdout, "")
        self.assertRegex(p.stderr, rf"\bchecks={checks}\b")
        self.assertRegex(p.stderr, rf"\bfailures={failures}\b")

    def test_disabled_reset_hidden_and_missing_samples(self):
        lines = """clock tick 2
input data 0
input guard x
input off 0
input clear 1
dff launch data tick init 0
gate pulse XOR data launch
dff sink pulse tick init 0 enable off reset clear 0
dff idle data off init 0
at 2 data 1
at 6 data 0
at 6 guard 0
at 10 data 1
until 10""".splitlines()
        # pulse is 1 at every sample and 0 after each launch commits.
        good = [("sampled sink pulse 1", 3, 0), ("sampled sink launch ? when pulse", 3, 0),
                ("sampled sink sink 0", 3, 0), ("always 0 10 pulse 0", 1, 0)]
        self.verify(lines, good)
        for assertion in [("sampled sink pulse 0", 3, 3),
                          ("sample_known sink pulse when off", 1, 1),
                          ("sample_known idle pulse", 1, 1),
                          ("sampled launch pulse ? when guard", 1, 1),
                          ("sampled sink guard x", 3, 2),
                          ("sample_known sink guard", 3, 1)]:
            with self.subTest(rule=assertion[0]):
                self.verify(lines, [assertion])

    def test_random_precommit_samples(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                lines, samples = fixture(seed)
                assertions = list(rules(samples, seed))
                self.verify(lines, [rule for rule in assertions if rule[2] == 0])
                self.verify(lines, assertions)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 tests/sample_rules_oracle.py ./edgeweave")
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
