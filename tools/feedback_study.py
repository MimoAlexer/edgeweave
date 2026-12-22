#!/usr/bin/env python3
"""Exact fixed-point feedback maps for signed byte gains and planar rotations."""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MODES = {"nearest_even": "00", "toward_zero": "01", "floor": "10"}


def signed(x):
    return x - 256 if x >= 128 else x


def code(x):
    return format(x % 256, "08b")


def scale(x, gain, mode="nearest_even"):
    product = x * gain
    if mode == "toward_zero":
        return (1 if product >= 0 else -1) * (abs(product) // 128)
    if mode == "floor":
        return product // 128
    # Compare integer distances to the adjacent codes. On a tie the
    # code with even parity wins. Works for negative products too.
    q, r = divmod(product, 128)
    return q + int(r > 64 or (r == 64 and q % 2 != 0))


def bound(gain):
    magnitude = abs(gain)
    return 0 if magnitude <= 64 else 64 // (128 - magnitude)


def graph(exe, example, gain, *args, mode=None):
    cmd = [exe, "basins", ROOT / f"examples/{example}.ew", "--set", "gain=" + code(gain), *args]
    if mode:
        cmd += ["--set", "mode=" + MODES[mode]]
    p = subprocess.run(cmd, text=True, capture_output=True, timeout=30, check=True)
    return csv.DictReader(io.StringIO(p.stdout))


def scalar(exe):
    result = []
    for mode in MODES:
        for gain in range(-127, 128):
            successor = [scale(signed(x), gain, mode) % 256 for x in range(256)]
            parts = {}
            counts = Counter()
            total = longest = 0
            for x, row in enumerate(graph(exe, "fade", gain, "--states", mode=mode)):
                # Follow each orbit independently. No graph decomposition
                # or simulated gate values are used in this reference.
                seen = {}
                y = x
                while y not in seen:
                    seen[y] = len(seen)
                    y = successor[y]
                distance = seen[y]
                cycle = list(seen)[distance:]
                leader = min(cycle)
                expected = [code(x), code(successor[x]), code(leader), str(distance), code(y)]
                if list(row.values()) != expected:
                    raise ValueError(f"scalar orbit disagrees at gain {gain}, {mode}, state {x}")
                counts[leader] += 1
                parts[leader] = len(cycle)
                total += distance
                longest = max(longest, distance)
            if sum(counts.values()) != 256:
                raise ValueError("missing starting states")
            # Exactly k magnitudes survive one multiplication in magnitude.
            if mode == "nearest_even":
                k = bound(gain)
                expected = {1: 1+2*k} if gain >= 0 else {1: 1, 2: k}
                expected = {period: n for period, n in expected.items() if n}
            elif mode == "floor" and gain > 0:
                expected = {1: 1 + 127 // (128-gain)}
            else:
                expected = {1: 1}
            if dict(Counter(parts.values())) != expected:
                raise ValueError(f"cycle formula disagrees at {mode} {gain}")
            result.append(dict(policy=mode, gain=gain, fixed_points=expected[1],
                               pairs=expected.get(2, 0), zero_basin=counts[0],
                               max_distance=longest, total_distance=total))
    return result


def quarter(x, y, steps=1):
    return ((x, y), (-y, x), (-x, -y), (y, -x))[steps % 4]


def pack(x, y):
    return code(x) + code(y)


def leader(x, y):
    return min(pack(*quarter(x, y, i)) for i in range(4))


def advance(x, y, gain):
    return scale(-y, gain), scale(x, gain)


def axes(gain, k):
    # Without the quarter turns each axis independently shrinks to
    # the closest recurrent code. Group codes sharing an end and delay.
    results = {}
    for start in range(-128, 128):
        value, distance = start, 0
        while value != scale(value, gain):
            value = scale(value, gain)
            distance += 1
            if distance > 128:
                raise ValueError("axis did not converge")
        if value != min(k, max(-k, start)):
            raise ValueError("axis disagrees with closed form")
        results[start] = (value, distance)
    return results


def check_states(exe, gain, axis):
    total = 0
    for state, row in enumerate(graph(exe, "spiral", gain, "--states")):
        x, y = signed(state >> 8), signed(state % 256)
        (u, a), (v, b) = axis[x], axis[y]
        distance = max(a, b)
        expected = [pack(x, y), pack(*advance(x, y, gain)), leader(u, v), str(distance),
                    pack(*quarter(u, v, distance))]
        if list(row.values()) != expected:
            raise ValueError(f"planar state disagrees at {gain}, ({x}, {y})")
        total += 1
    if total != 65536:
        raise ValueError("incomplete state table")


def planar(exe):
    result = []
    for gain in range(128):
        k = bound(gain)
        axis = axes(gain, k)
        groups = Counter(axis.values())
        expected = {}
        for (x, dx), nx in groups.items():
            for (y, dy), ny in groups.items():
                d, weight = max(dx, dy), nx * ny
                name = leader(x, y)
                stats = expected.setdefault(name, [1 if x == y == 0 else 4, 0, 0, 0, ""])
                stats[1] += weight
                stats[2] = max(stats[2], d)
                stats[3] += d * weight
        (x, dx), (y, dy) = axis[-128], axis[64]
        expected[leader(x, y)][4] = str(max(dx, dy))
        # Each distinct cycle has a unique minimum packed word.
        rows = list(graph(exe, "spiral", gain))
        words = [[name, *map(str, stats)] for name, stats in sorted(expected.items())]
        if [list(row.values()) for row in rows] != words or len(rows) != 1 + k*(k+1):
            raise ValueError(f"cycle partition disagrees at gain {gain}")
        if gain in (64, 65, 127):
            check_states(exe, gain, axis)
        result.append(dict(gain=gain, radius=k, recurrent=(2*k+1)**2, loops=len(rows)-1,
                           origin=expected[pack(0, 0)][1],
                           axes=sum(a[1] for name, a in expected.items()
                                    if (name[:8] == code(0)) != (name[8:] == code(0))),
                           off_axes=sum(a[1] for name, a in expected.items()
                                        if code(0) not in (name[:8], name[8:])),
                           max_distance=max(a[2] for a in expected.values()),
                           total_distance=sum(a[3] for a in expected.values())))
    return result


def vectors(exe, gain):
    x, y = -128, 64
    trace = []
    path = []
    for step in range(13):
        t = max(0, 2*step - 1)
        trace.append({"time_ns": t, "gain": code(gain), "expect.x": code(x), "expect.y": code(y)})
        path.append((x, y))
        x, y = advance(x, y, gain)
    orbit = list(graph(exe, "spiral", gain, "--orbit", "initial"))
    seen = set()
    for i, (x, y) in enumerate(path):
        if (orbit[i]["state"] != pack(x, y) or int(orbit[i]["time_ns"]) != trace[i]["time_ns"]):
            raise ValueError("orbit differs from arithmetic model")
        if (x, y) in seen:
            if len(orbit) != i+1:
                raise ValueError("wrong orbit length")
            break
        seen.add((x, y))
    else:
        raise ValueError("missing repeat")
    return trace, path


def table(rows):
    dest = io.StringIO()
    writer = csv.DictWriter(dest, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return dest.getvalue()


def main():
    from spiral_chart import chart
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    exe = args.binary.resolve()
    line = scalar(exe)
    plane = planar(exe)
    files = {"docs/feedback-scalar.csv": table(line), "docs/spiral-study.csv": table(plane)}
    paths = {}
    for gain in (64, 65):
        trace, paths[gain] = vectors(exe, gain)
        files[f"examples/spiral{gain}.csv"] = table(trace)
    files["docs/spiral-study.svg"] = chart(plane, paths)
    for name, data in files.items():
        path = ROOT / name
        if args.write:
            path.write_bytes(data.encode())
        elif path.read_bytes() != data.encode():
            raise ValueError(f"rebuild {name} with --write")
    for gain in paths:
        subprocess.run([exe, "run", ROOT / "examples/spiral.ew", "--vectors",
                        ROOT / f"examples/spiral{gain}.csv", "--until", "23", "--quiet"],
                       timeout=30, check=True)
    print(f"Feedback: {len(line)*256:,} scalar states, {len(plane)*65536:,} planar states, "
          "three full planar maps and two clocked replays passed.")


if __name__ == "__main__":
    main()
