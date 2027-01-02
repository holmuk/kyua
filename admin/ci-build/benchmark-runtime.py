"""Usage: benchmark-runtime.py CXX report-directory [rounds]"""

import csv
import os
import random
import signal
import subprocess
import sys
from pathlib import Path
from statistics import median
from time import perf_counter_ns

SOURCE = Path(__file__).resolve().parent


def timeout(signum, frame):
    raise TimeoutError("Probe exceeded 15 seconds")


def measure(binary, env):
    # Blocking wait4 preserves per-child CPU counters without polling.
    start = perf_counter_ns()
    pid = os.posix_spawn(binary, [binary], env)
    signal.alarm(15)
    try:
        _, status, usage = os.wait4(pid, 0)
    except TimeoutError:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        raise
    finally:
        signal.alarm(0)
    wall = (perf_counter_ns() - start) / 1e6
    if status:
        raise RuntimeError(f"{binary} exited with {os.waitstatus_to_exitcode(status)}")
    return wall, usage.ru_utime * 1000, usage.ru_stime * 1000


def benchmark(cxx, out, rounds):
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for key in ("ASAN_OPTIONS", "LSAN_OPTIONS", "UBSAN_OPTIONS"):
        env.pop(key, None)

    with (out / "compiler.log").open("w") as log:
        for option in ("--version", "-print-resource-dir"):
            subprocess.run([cxx, option], stdout=log, check=True, timeout=30)
        for name, source in (
            ("plain", "exit"),
            ("asan", "exit"),
            ("check", "leak"),
            ("maps", "maps"),
        ):
            binary = out / name
            cmd = [cxx, "-std=c++17", "-O2", "-g", "-fno-omit-frame-pointer"]
            if name in ("asan", "check"):
                cmd.append("-fsanitize=address")
            cmd.extend([str(SOURCE / f"{source}_probe.cpp"), "-o", str(binary)])
            print(*cmd, file=log, flush=True)
            deps = ["otool", "-L"] if sys.platform == "darwin" else ["ldd"]
            for command in (cmd, [*deps, binary]):
                subprocess.run(
                    command,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=True,
                    timeout=90,
                )

    signal.signal(signal.SIGALRM, timeout)
    active = {
        "plain": (out / "plain", env),
        "asan": (out / "asan", dict(env, ASAN_OPTIONS="detect_leaks=0")),
        "asan_lsan": (out / "asan", dict(env, ASAN_OPTIONS="detect_leaks=1")),
    }
    rng = random.Random(466)
    samples = {name: [] for name in active}
    metrics = ("wall_ms", "user_ms", "sys_ms")
    failed = False
    with (out / "samples.csv").open("w", newline="") as raw:
        writer = csv.writer(raw)
        writer.writerow(("round", "variant", *metrics))
        for index in range(rounds + 1):
            order = list(active)
            rng.shuffle(order)
            for name in order:
                try:
                    values = measure(*active[name])
                except (TimeoutError, RuntimeError) as error:
                    print(name, error, flush=True)
                    del active[name]
                    failed = True
                    continue
                if index:  # Exclude first launch and dyld cache warmup.
                    writer.writerow((index, name, *values))
                    raw.flush()
                    samples[name].append(values)

    with (out / "medians.csv").open("w", newline="") as summary:
        writer = csv.writer(summary)
        writer.writerow(("variant", "count", *metrics))
        for name, rows in samples.items():
            if rows:
                writer.writerow((name, len(rows), *map(median, zip(*rows))))

    for name in ("maps", "check"):
        with (out / f"{name}.csv").open("w") as output:
            try:
                subprocess.run(
                    [out / name],
                    stdout=output,
                    check=True,
                    timeout=45,
                    env=dict(env, ASAN_OPTIONS="detect_leaks=1:leak_check_at_exit=0"),
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                print(error, flush=True)
                failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(
        benchmark(
            sys.argv[1],
            Path(sys.argv[2]).resolve(),
            int(sys.argv[3]) if len(sys.argv) > 3 else 10,
        )
    )
