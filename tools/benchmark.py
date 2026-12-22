#!/usr/bin/env python3
"""Time complete native runs with assertions and reproducible workloads."""
import argparse
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import time


def sparse():
    # Only the inverted feedback net changes, the other 25,000 gates are idle.
    design = ["clock tick 1", "input hold 0", "dff q next tick init 0", "gate next NOT q"]
    design += [f"gate quiet{i} NOT hold" for i in range(25_000)]
    design += ["expect 499997 q 1", "expect 500000 q 0", "until 500000"]
    return design, dict(slots=500_001, gate_evals=275_001, captures=250_000, checks=2)


def counter():
    design = ["clock tick 1", "input one 1"]
    carry = "one"
    for i in range(16):
        design += [f"dff q{i} d{i} tick init 0", f"gate d{i} XOR q{i} {carry}"]
        if i != 15:
            design += [f"gate carry{i} AND q{i} {carry}"]
            carry = f"carry{i}"
        design += [f"expect 200000 q{i} {(100_000 >> i) & 1}"]
    design += ["until 200000"]
    return design, dict(slots=200_001, captures=1_600_000, checks=16)


def bank():
    # 256 x 16 bank. Four complete sweeps write each row's address in both
    # bytes. Disabling writes then lets the pointer sweep twelve more times.
    design = ["clock tick 1", "input we 1", "input one 00000001",
              "gate next ADD addr one", "dff addr next tick init 00000000",
              "gate data CAT addr addr",
              "ram q addr addr data we tick init " + " ".join(["x" * 16] * 256),
              "at 2048 we 0", "expect 510 q xxxxxxxxxxxxxxxx",
              "expect 512 q 0000000000000000", "expect 8158 q 1110111111101111",
              "expect 8192 q 0000000000000000", "until 8192"]
    return design, dict(slots=8193, captures=(4096 + 8) * 4096, ram_samples=16 * 1024, checks=64)


def measure(exe, case, repeats, temp):
    design, required = case()
    path = Path(temp) / f"{case.__name__}.ew"
    path.write_text("\n".join(design) + "\n", encoding="ascii")
    samples = []
    for _ in range(repeats + 1):
        start = time.perf_counter_ns()
        proc = subprocess.run([exe, "run", path, "--quiet", "--stats"], text=True,
                              capture_output=True, timeout=30)
        samples.append((time.perf_counter_ns() - start) / 1e6)
        if proc.returncode != 0 or proc.stdout:
            raise SystemExit(f"bad simulation output: {proc.stdout[:100]!r} {proc.stderr}")
        stats = {k: int(v) for k, v in (field.split("=") for field in proc.stderr.split())}
        if any(stats.get(k) != v for k, v in required.items()):
            raise SystemExit(f"unexpected work counters: {stats} expected {required}")
    print(f"{case.__name__:8s} median={median(samples[1:]):.2f} ms "
          f"range={min(samples[1:]):.2f}..{max(samples[1:]):.2f} ms "
          f"slots={stats['slots']:,} evals={stats['gate_evals']:,} captures={stats['captures']:,} "
          f"ram_samples={stats['ram_samples']:,}")


def state_search(exe, repeats, temp):
    # Any ten-bit word is reachable in one addition. No accumulation of
    # known binary words can introduce x. Closing all states checks that.
    width = 10
    zero = "0" * width
    path = Path(temp) / "accumulator.ew"
    path.write_text(f"clock c 1\ninput d {zero}\ngate s ADD q d\ndff q s c init {zero}\n")
    states = 2**width
    count = states**2
    samples = []
    for _ in range(repeats + 1):
        start = time.perf_counter_ns()
        proc = subprocess.run([exe, "reach", path, "--target", "q=" + "x"*width,
                               "--max-transitions", str(count), "--quiet", "--stats"],
                              text=True, capture_output=True, timeout=30)
        samples.append((time.perf_counter_ns() - start) / 1e6)
        if proc.returncode != 1 or proc.stdout or "result=exhausted " not in proc.stderr:
            raise SystemExit(f"unexpected reachability result: {proc.stderr}")
        if f"states={states} transitions={count} " not in proc.stderr:
            raise SystemExit(f"unexpected state count: {proc.stderr}")
    print(f"reach    median={median(samples[1:]):.2f} ms "
          f"range={min(samples[1:]):.2f}..{max(samples[1:]):.2f} ms "
          f"states={states:,} transitions={count:,}")


def basin_search(exe, repeats, temp):
    # This functional graph has one fixed point under a chain of
    # 1,048,575 transient states. The total distance exceeds 32 bits.
    n = 2**20
    zero = "0" * 20
    path = Path(temp) / "down.ew"
    path.write_text(f"clock c 1\nconst zero {zero}\nconst one {zero[1:]}1\n"
                    f"gate stop EQ q zero\ngate enable NOT stop\ngate next SUB q one\n"
                    f"dff q next c init {'1'*20} enable enable\n")
    elapsed = []
    for _ in range(repeats + 1):
        start = time.perf_counter_ns()
        proc = subprocess.run([exe, "basins", path, "--max-states", str(n), "--converge", zero],
                              text=True, capture_output=True, timeout=30, check=True)
        elapsed.append((time.perf_counter_ns() - start) / 1e6)
        if proc.stdout.splitlines()[1:] != [f"{zero},1,{n},{n-1},{n*(n-1)//2},{n-1}"]:
            raise SystemExit(f"unexpected basin summary: {proc.stdout!r}")
    print(f"basins   median={median(elapsed[1:]):.2f} ms "
          f"range={min(elapsed[1:]):.2f}..{max(elapsed[1:]):.2f} ms states={n:,} longest={n-1:,}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", default=Path("./edgeweave"))
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    print(f"One warm-up, then {args.repeats} measured CLI runs per design.")
    with tempfile.TemporaryDirectory(prefix="edgeweave-bench-") as temp:
        for case in (sparse, counter, bank):
            measure(args.binary.resolve(strict=True), case, args.repeats, temp)
        state_search(args.binary.resolve(strict=True), args.repeats, temp)
        basin_search(args.binary.resolve(strict=True), args.repeats, temp)


if __name__ == "__main__":
    main()
