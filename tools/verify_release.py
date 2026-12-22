#!/usr/bin/env python3
"""Extract the newly built archive and exercise only its own entry points."""
import argparse
from pathlib import Path, PurePosixPath
import json
import subprocess
import tarfile
import tempfile

from package import ARCHIVE, NAME, VERSION


def run(folder, *args, capture=False, timeout=180):
    print("+", *args, flush=True)
    return subprocess.run(args, cwd=folder, check=True, text=True, timeout=timeout,
                          stdout=subprocess.PIPE if capture else None).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all-probes", action="store_true", help="rerun all native probe searches")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="edgeweave clean ") as temp:
        root = Path(temp)
        with tarfile.open(ARCHIVE, "r:gz") as archive:
            for item in archive:
                path = PurePosixPath(item.name)
                if (not item.isfile() or path.parts[:1] != (NAME,) or ".." in path.parts
                        or path.suffix in (".vcd", ".pyc", ".o", ".d")):
                    raise ValueError(f"unexpected archive member: {item.name}")
                out = root / path
                out.parent.mkdir(parents=True, exist_ok=True)
                with out.open("xb") as target:
                    target.write(archive.extractfile(item).read())
        tree = root / NAME
        if (tree / "edgeweave").exists() or (tree / "build").exists():
            raise RuntimeError("archive must contain source only")
        run(tree, "make", "-j2")
        version = run(tree, "./edgeweave", "--version", capture=True)
        if version.strip() != "edgeweave " + VERSION:
            raise RuntimeError("wrong binary version")
        run(tree, "make", "test")
        run(tree, "make", "demo", capture=True)
        binary = tree / "edgeweave"
        serial = str(tree / "examples/serial6.ew")
        grid = ["--times", "0:20:4", "--until", "40", "--distinguish", "--require-unique"]
        diagnostic = run(root, str(binary), "campaign", serial, *grid,
                         "--signals", "serial,q[3:2]", capture=True)
        if (diagnostic != (tree / "examples/diagnosis_all.csv").read_text() or
                diagnostic != (tree / "build/locate.csv").read_text() or
                len(diagnostic.splitlines()) != 8):
            raise RuntimeError("fault localization plan changed")
        missing = subprocess.run([binary, "campaign", serial, *grid, "--signals", "serial,q[3]",
                                  "--stats"], cwd=root, capture_output=True, text=True, timeout=20)
        if (missing.returncode != 1 or "unresolved_pairs=5" not in missing.stderr or
                "first pair 0:q[2] and 4:q[1]" not in missing.stderr or
                missing.stdout != (tree / "build/ambiguous.csv").read_text()):
            raise RuntimeError("missing tap witness changed")
        for label, point in (("first", "0:q[0]"), ("second", "4:q[5]")):
            trace = f"merge-{label}.vcd"
            run(root, str(binary), "run", serial, "--until", "40", "--signals",
                "serial,q[3:2]", "--flip", point, "--quiet", "--vcd", trace)
            if (root / trace).read_bytes() != (tree / f"build/{trace}").read_bytes():
                raise RuntimeError("merging history trace changed")
        run(root, str(binary), "compare", "merge-first.vcd", "merge-second.vcd",
            "--from", "4", "--quiet", "--stats")
        plan = run(root, str(binary), "campaign", serial, "--times", "0:3",
                   "--minimum-samples", capture=True)
        if (plan != "time_ns,expect.serial\n31,1\n35,0\n" or
                plan != (tree / "build/plan.csv").read_text() or
                plan != (tree / "examples/serial6_plan.csv").read_text()):
            raise RuntimeError("minimum observation plan changed")
        for label, bit, status in (("good", [], 0), ("upset", ["--flip", "1:q[2]"], 1)):
            trace = f"serial-{label}.vcd"
            p = subprocess.run([binary, "run", serial, "--observe", "-", *bit, "--stats",
                                "--quiet", "--vcd", trace], input=plan, cwd=root, timeout=15,
                               capture_output=True, text=True)
            if (p.returncode != status or p.stdout or f"opposites={status}" not in p.stderr or
                    (status and "first_opposite_ns=31" not in p.stderr) or
                    (root / trace).read_bytes() != (tree / f"build/{trace}").read_bytes()):
                raise RuntimeError("passive observation replay changed")
        multi = run(root, str(binary), "campaign", serial, "--times", "0:248:4",
                    "--signals", "q[1:0]", "--until", "271", "--minimum-samples", capture=True)
        if (multi != (tree / "build/pair.csv").read_text() or
                multi != (tree / "examples/serial6_pair.csv").read_text()):
            raise RuntimeError("multi-probe schedule changed")
        guard = str(tree / "examples/guard8.ew")
        alarm = run(root, str(binary), "campaign", guard, "--state", "001000000",
                    "--bits", "q[5],ext", "--times", "0:4", "--until", "25",
                    "--signals", "alarm", "--detect-within", "5", capture=True)
        if (alarm != (tree / "build/alarm.csv").read_text() or len(alarm.splitlines()) != 11 or
                alarm.splitlines()[1] != "0,q[5],5,5,5,1,21,25,1,0,0,0" or
                alarm.splitlines()[-1] != "4,ext,5,1,5,1,21,25,1,0,0,0"):
            raise RuntimeError("alarm deadline report changed")
        for label, flip in (("data", "3:q[5]"), ("parity", "3:ext"), ("split", "5:q[5]")):
            trace = f"guard-{label}.vcd"
            run(root, str(binary), "run", guard, "--state", "001000000", "--flip", flip,
                "--vectors", str(tree / f"examples/guard_{label}.csv"), "--until", "25",
                "--vcd", trace, "--quiet")
            if (root / trace).read_bytes() != (tree / f"build/{trace}").read_bytes():
                raise RuntimeError("alarm trace changed")
        counter = str(tree / "examples/phase7.ew")
        for first, name, final in ((12, "early", "25,1010010,0010,000"), (13, "late", "25,1100011,0011,000")):
            data = run(root, str(binary), "run", counter, "--flip", f"{first}:q[4]",
                       "--flip", f"{first+2}:q[5]", "--until", "27", "--vectors",
                       str(tree / f"examples/spacing{first}.csv"), "--vcd", f"{name}.vcd", capture=True)
            if (data.splitlines()[-1] != final or
                    (root / f"{name}.vcd").read_bytes() != (tree / f"build/{name}.vcd").read_bytes()):
                raise RuntimeError("timed flip trace changed")
        snapshot = run(root, str(binary), "capture", counter, "--register", "q", "--signals",
                       "q,phase,syndrome,next", "--flip", "15:0100000", "--flip", "13:0010000",
                       "--from", "15", "--until", "15", capture=True)
        if snapshot != (tree / "build/flip-edge.csv").read_text():
            raise RuntimeError("timed flip edge changed")
        delayed = run(root, str(binary), "run", counter, "--flip", "12:q[4]", "--flip", "14:q[5]",
                      "--delay", "q=2", "--until", "27", capture=True)
        if ("16,0000001,0000,011\n17,1010010,0010,000\n" not in delayed or
                delayed != (tree / "build/delayed-upset.csv").read_text()):
            raise RuntimeError("timed flip transport changed")
        scanner = str(tree / "examples/scan4.ew")
        layout = run(root, str(binary), "check", scanner, "--storage", capture=True)
        pair = run(root, str(binary), "basins", scanner, "--replay-upset", "0001010:1001010",
                   capture=True)
        if (layout != (tree / "build/scan-map.csv").read_text() or "4,bank@2,0" not in layout or
                pair != (tree / "build/scan-pair.csv").read_text() or
                not pair.endswith("4,22,0001010,1001010,1\n")):
            raise RuntimeError("storage layout or event replay changed")
        for mode, state in (("clean", "0001010"), ("shift", "1001010"), ("fault", "0001110")):
            name = f"scan-{mode}.vcd"
            run(root, str(binary), "run", scanner, "--state", state, "--until", "27",
                "--vcd", name, "--quiet")
            if (root / name).read_bytes() != (tree / "build" / name).read_bytes():
                raise RuntimeError(f"{mode} scanner trace changed")
        run(root, str(binary), "equiv", scanner, scanner, "--clocked", "--left-state", "0001010",
            "--right-state", "1001010", "--signals", "echo", "--quiet")
        phase = str(tree / "examples/phase7.ew")
        for name, flags, expected in (
            ("single", ("--recover-within", "1"), "q[0],16,16,0,0,1,16"),
            ("double", ("--weight", "2"), "q[1]+q[0],16,0,16,0,,0"),
            ("parity", ("--details", "--image", "mask=" + str(tree / "examples/trust.hex")),
             "0000000,0,q[0],0000001,0000000,1010010,1,1,shifted"),
        ):
            trial = run(root, str(binary), "basins", phase, "--upsets", "initial", *flags, capture=True)
            if expected not in trial.splitlines() or trial != (tree / f"build/{name}.csv").read_text():
                raise RuntimeError(f"{name} recovery trials changed")
        run(root, str(binary), "run", phase, "--vectors", str(tree / "examples/phase7.csv"),
            "--until", "165", "--vcd", "phase7.vcd", "--quiet")
        if (root / "phase7.vcd").read_bytes() != (tree / "build/phase7.vcd").read_bytes():
            raise RuntimeError("counter replay changed")
        planar = str(tree / "examples/spiral.ew")
        basin = run(root, str(binary), "basins", planar, "--set", "gain=01000001", capture=True)
        if (basin != (tree / "build/spiral.csv").read_text() or
                not basin.endswith("0000000100000001,4,65025,8,433840,8\n")):
            raise RuntimeError("spiral basin partition changed")
        trajectory = run(root, str(binary), "run", planar, "--until", "23", "--vectors",
                         str(tree / "examples/spiral65.csv"), "--vcd", "spiral.vcd", capture=True)
        if (not trajectory.endswith("23,11111111,00000001\n") or
                (root / "spiral.vcd").read_bytes() != (tree / "build/spiral.vcd").read_bytes()):
            raise RuntimeError("spiral orbit replay changed")
        for mask, report, expected in (("output", "steady", ",106,81,82\n"),
                                       ("inputs", "burst", ",329,170,171\n")):
            burst = run(root, str(binary), "switching", str(tree / f"examples/mask_{mask}.ew"),
                        "--vectors", str(tree / "examples/mask_gray.csv"), "--gates", "--group", "total",
                        "--window", "1", "--reject-x", capture=True)
            if burst != (tree / f"build/{report}.csv").read_text() or not burst.endswith(expected):
                raise RuntimeError("sliding-window peak did not reproduce")
        activity = run(root, str(binary), "switching", str(tree / "examples/mask_inputs.ew"),
                       "--gates", "--group", "total", "--vectors", str(tree / "examples/mask_bursts.csv"),
                       "--reject-x", "--budget", "15076", capture=True)
        if (not activity.endswith("TOTAL,385,737,7538,7538,0,0,15076,30328,0\n")
                or activity != (tree / "build/mask.csv").read_text()):
            raise RuntimeError("switching report did not reproduce")
        for name, match in (("qproduct", "0,10000000,10000000,0100000000000000,10000000,01111111,01111111,01111111"),
                            ("serial_mul", "95,0,0101,1101,1,000,11100001,1")):
            trace = run(root, str(binary), "run", str(tree / f"examples/{name}.ew"),
                        "--vectors", str(tree / f"examples/{name}.csv"), "--vcd", f"{name}.vcd", capture=True)
            if (match not in trace.splitlines()
                    or (root / f"{name}.vcd").read_bytes() != (tree / f"build/{name}.vcd").read_bytes()):
                raise RuntimeError(f"{name} replay or waveform differed")
        midpoint = run(root, str(binary), "run", str(tree / "examples/midpoint.ew"),
                       "--vectors", str(tree / "examples/midpoint.csv"), "--vcd", "midpoint.vcd",
                       capture=True)
        if (not midpoint.endswith("3,x0000000,10000000,xx000000,xx000000,xx000000,xx000000,1x000000,x\n")
                or (root / "midpoint.vcd").read_bytes() != (tree / "build/midpoint.vcd").read_bytes()):
            raise RuntimeError("signed midpoint replay failed")
        memory = tree / "examples/button_memory.ew"
        for stay, name in ((15, "persistent"), (8, "fair")):
            flags = ["--image", f"freeze={tree / 'examples/wrap.hex'}"]
            if stay == 8:
                flags += ["--image", f"flip={tree / 'examples/fair.hex'}"]
            counts = run(root, str(binary), "histories", str(memory), "--depth", "32", *flags, capture=True)
            expected = 8*stay**31
            if (counts != (tree / "build" / f"{name}.csv").read_text() or
                    counts.splitlines()[-1] != f"32,315,{16**32},{16**32-expected},0,{expected},{expected}"):
                raise RuntimeError("history counts changed")
        majority = tree / "examples/serial_majority.ew"
        stream = run(root, str(binary), "verify", str(majority), "--cover", "--stats", capture=True)
        if stream != (tree / "build/stream.csv").read_text():
            raise RuntimeError("shortest stream is not reproducible")
        stream_replay = subprocess.run([binary, "run", majority, "--vectors", "-", "--until", "95",
                                        "--vcd", "stream.vcd", "--quiet", "--stats"], input=stream, cwd=root,
                                       capture_output=True, text=True, check=True, timeout=10)
        if ("checks=19 failures=0" not in stream_replay.stderr or
                (root / "stream.vcd").read_bytes() != (tree / "build/stream.vcd").read_bytes()):
            raise RuntimeError("window coverage replay changed")
        filter_path = tree / "examples/debounce.ew"
        patch = f"freeze={tree / 'examples/wrap.hex'}"
        failure = subprocess.run([binary, "verify", filter_path, "--image", patch, "--stats"],
                                 cwd=root, text=True, capture_output=True, timeout=15)
        if (failure.returncode != 1 or "result=violation depth=32 time_ns=315" not in failure.stderr
                or failure.stdout != (tree / "build/button.csv").read_text()):
            raise RuntimeError("the shortest button failure was not reproduced")
        replay = subprocess.run([binary, "run", filter_path, "--image", patch, "--vectors", "-",
                                 "--until", "315", "--stats", "--vcd", "button.vcd"],
                                input=failure.stdout, cwd=root, text=True, capture_output=True, timeout=15)
        if (replay.returncode != 1 or "checks=197 failures=1" not in replay.stderr or
                (root / "button.vcd").read_bytes() != (tree / "build/button.vcd").read_bytes()):
            raise RuntimeError("the failing button CSV did not replay exactly")
        hidden = run(root, str(tree / "edgeweave"), "capture", str(tree / "examples/transaction.ew"),
                     "--register", "word", "--only-hidden", capture=True)
        if "5,sample,1,0,1,10,00\n" not in hidden:
            raise RuntimeError("the payload was not sampled at the transfer edge")
        late = subprocess.run([str(tree / "edgeweave"), "run", str(tree / "examples/transaction.ew"),
                               "--delay", "arrived=3", "--stats", "--quiet"],
                              cwd=root, text=True, capture_output=True, timeout=15)
        if late.returncode != 1 or "checks=6 failures=4" not in late.stderr or late.stdout:
            raise RuntimeError("late transaction did not report the expected failures")
        clock = run(root, str(tree / "edgeweave"), "run", str(tree / "examples/clock_walk.ew"),
                    "--signals", "miss,seen", "--vcd", "walk.vcd", capture=True)
        if (clock != "time_ns,miss,seen\n0,0,0\n1058,0,1\n1158,0,0\n"
                or (root / "walk.vcd").read_bytes() != (tree / "build/clock_walk.vcd").read_bytes()):
            raise RuntimeError("clock waveform replay failed")
        run(tree, "make", "bench")
        run(tree, "make", "study", timeout=600)
        if options.all_probes:
            run(tree, "make", "probe-study", timeout=600)
        run(tree, "./edgeweave", "run", "examples/windows.ew", "--quiet")
        run(tree, "./edgeweave", "run", "examples/fifo.ew", "--stats", "--quiet")
        witness = run(tree, "./edgeweave", "reach", "examples/vending.ew", "--target", "vend=1",
                      "--target", "credit=000", capture=True)
        if not witness.endswith("25,10,1,000\n"):
            raise RuntimeError("expected a three-coin shortest path")
        (root / "payment.csv").write_text(witness, encoding="ascii")
        run(tree, "./edgeweave", "run", "examples/vending.ew", "--vectors", str(root / "payment.csv"),
            "--until", "25", "--quiet", "--stats")
        diff = subprocess.run(
            ["./edgeweave", "equiv", "examples/bcd.ew", "examples/bcd_rom.ew", "--clocked",
             "--right-image", "next=examples/bcd_fault.hex", "--replay"],
            cwd=tree, text=True, capture_output=True, timeout=20)
        if diff.returncode != 1 or not diff.stdout.endswith("38,1,0,0000\n"):
            raise RuntimeError("expected the decimal rollover counterexample")
        (root / "rollover.csv").write_text(diff.stdout, encoding="ascii")
        run(tree, "./edgeweave", "run", "examples/bcd.ew", "--vectors", str(root / "rollover.csv"),
            "--quiet", "--stats")
        votes = run(tree, "./edgeweave", "truth", "examples/majority.ew", "--ternary", capture=True)
        if len(votes.splitlines()) != 28:
            raise RuntimeError("expected 27 ternary vote cases")
        (root / "votes.csv").write_text(votes, encoding="ascii")
        run(tree, "./edgeweave", "run", "examples/majority.ew",
            "--vectors", str(root / "votes.csv"), "--quiet", "--stats")
        run(tree, "./edgeweave", "equiv", "examples/majority.ew",
            "examples/majority_mux.ew", "--quiet", "--stats")
        run(tree, "./edgeweave", "equiv", "examples/add8.ew", "examples/ripple8.ew",
            "--quiet", "--stats")
        tests = run(root, str(tree / "edgeweave"), "faults", str(tree / "examples/ripple8.ew"),
                    "--compact", "--stats", capture=True)
        if tests != (tree / "examples/ripple_tests.csv").read_text(encoding="ascii"):
            raise RuntimeError("four-row fault suite differs")
        if tests != (tree / "build/four.csv").read_text(encoding="ascii"):
            raise RuntimeError("demo generated different stuck-at vectors")
        run(root, str(tree / "edgeweave"), "run", str(tree / "examples/ripple8.ew"),
            "--vectors", str(tree / "build/four.csv"), "--quiet", "--stats")
        graded = run(root, str(tree / "edgeweave"), "faults", str(tree / "examples/ripple8.ew"),
                     "--vectors", str(tree / "build/kept.csv"), "--sites", "result[8],result[0]",
                     capture=True)
        if not graded.endswith("result[0],0,0,\nresult[0],1,2,21845\n"):
            raise RuntimeError("lost sparse fault observations or original times")
        minimum = run(root, str(tree / "edgeweave"), "faults", str(tree / "examples/ripple8.ew"),
                      "--signals", "result[8],result[4]", "--minimum", "--stats", capture=True)
        if minimum != (tree / "examples/nine.csv").read_text(encoding="ascii"):
            raise RuntimeError("minimum two-probe suite differs")
        if minimum != (tree / "build/nine.csv").read_text(encoding="ascii"):
            raise RuntimeError("demo generated different minimum suite")
        lib = tree / "examples/lib"
        added = run(root, str(tree / "edgeweave"), "run", str(tree / "examples/library_adder.ew"),
                    "--library", str(lib / "word.ew"), "--library", str(lib / "cell_or.ew"),
                    "--vcd", "library.vcd", capture=True)
        if added != "time_ns,result[4:0]\n0,10010\n":
            raise RuntimeError("library adder failed to produce 18")
        parallel = run(tree, "./edgeweave", "suite", "examples/shift.ew",
                       "examples/hold.csv", "examples/unknown.csv", "--jobs", "2", capture=True)
        serial = run(tree, "./edgeweave", "suite", "examples/shift.ew",
                     "examples/hold.csv", "examples/unknown.csv", capture=True)
        if serial != parallel or parallel.count(",pass,") != 2:
            raise RuntimeError("scenario summaries differ or failed")
        cpu = run(tree, "./edgeweave", "run", "examples/sum_cpu.ew", capture=True)
        if "197,1,101,11100000,00010101,00000000,1\n" not in cpu:
            raise RuntimeError("processor failed to halt with 21 in A")
        programmed = run(root, str(tree / "edgeweave"), "run", str(tree / "examples/cpu.ew"),
                         "--image", f"instruction={tree / 'examples/skip.hex'}",
                         "--vectors", str(tree / "examples/skip.csv"), capture=True)
        if "57,1,111,11100000,00000101,11111111,1\n" not in programmed:
            raise RuntimeError("programmable processor failed branch test")
        listing = run(tree, "./edgeweave", "disasm8", "build/triangle.hex", capture=True)
        (root / "roundtrip.asm").write_text(listing, encoding="ascii")
        assembled = run(root, str(tree / "edgeweave"), "asm8", "roundtrip.asm", capture=True)
        if assembled != (tree / "build/triangle.hex").read_text(encoding="ascii"):
            raise RuntimeError("disassembly failed to preserve CPU image")
        run(tree, "./edgeweave", "run", "examples/handshake.ew", "--quiet", "--stats")
        run(tree, "./edgeweave", "crossings", "examples/handshake.ew",
            "--min-stages", "2", "--quiet")
        run(tree, "./edgeweave", "timing", "examples/pipeline.ew", "--captures",
            "--signals", "out", "--budget", "9", "--quiet")
        hazard = run(tree, "./edgeweave", "run", "examples/hazard.ew", capture=True)
        observed = root / "observed.csv"
        observed.write_text(hazard, encoding="ascii")
        run(tree, "./edgeweave", "compare", "examples/hazard_ideal.csv", str(observed),
            "--signals", "stable", "--quiet")
        run(tree, "./edgeweave", "activity", str(observed), "--from", "4", "--until", "20",
            "--min-pulse", "3", "--reject-x", "--quiet")
        case = run(root, str(tree / "edgeweave"), "run", str(tree / "examples/mux_hazard.ew"),
                   "--delay", "mux=7", "--signals", "mux,sampled,guarded", "--vcd", "fixed.vcd", capture=True)
        if "49,0,1,1\n50,0,0,1\n56,1,0,1\n" not in case:
            raise RuntimeError("delay override failed to reproduce the low pulse")
        if (root / "fixed.vcd").read_bytes() != (tree / "build/handoff.vcd").read_bytes():
            raise RuntimeError("case 11560 differs from direct delay override")
        # Repeat the README entry point from outside the extracted directory.
        output = run(root, str(tree / "edgeweave"), "run", str(tree / "examples/counter.ew"),
                     "--vcd", "verify.vcd", capture=True)
        if "175,1,1,0,0,0,0\n" not in output:
            raise RuntimeError("counter failed to wrap")
        if (root / "verify.vcd").read_bytes() != (tree / "build/counter.vcd").read_bytes():
            raise RuntimeError("demo waveform differs across runs")
        csv_path = root / "verify.csv"
        csv_path.write_text(output, encoding="ascii")
        run(tree, "./edgeweave", "compare", str(csv_path), str(root / "verify.vcd"),
            "--quiet", "--stats")
        cone = json.loads(run(tree, "./edgeweave", "cone", "examples/counter.ew",
                              "--signals", "q1", "--format", "json", capture=True))
        if len(cone["nodes"]) != 6 or {"from":"d1", "to":"q1", "pin":"D"} not in cone["edges"]:
            raise RuntimeError("counter cone missing feedback")
        sampled = run(tree, "./edgeweave", "sample", "build/sum_cpu.vcd", "--clock", "tick",
                      "--from", "175", "--signals", "pc,a", "--before", capture=True)
        if not sampled.startswith("time_ns,pc[2:0],a[7:0]\n175,010,00010100\n"):
            raise RuntimeError("wrong processor state before boundary edge")
        chart = run(tree, "./edgeweave", "wave", "build/pulse.vcd", "--width", "10", capture=True)
        if "request   |_***_-*__|" not in chart:
            raise RuntimeError("compressed display lost the short pulses")
        run(tree, "./edgeweave", "activity", "build/sum_cpu.vcd", "--signals", "halted",
            "--from", "2", "--quiet", "--reject-x")
        run(tree, "make", "package")
        if (tree / "dist" / ARCHIVE.name).read_bytes() != ARCHIVE.read_bytes():
            raise RuntimeError("rebuilt archive differs")
        print("Clean build, CLI, tests, demos, benchmark and byte-for-byte repack passed.")


if __name__ == "__main__":
    main()
