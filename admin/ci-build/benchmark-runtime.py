"""Замеры в отдельных процессах. Запуск: benchmark-runtime.py CXX каталог [раунды]"""

import csv
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter_ns

SOURCE = Path(__file__).resolve().parent
METRICS = (
    "wall_ms",
    "user_ms",
    "sys_ms",
    "maxrss_bytes",
    "minor_faults",
    "major_faults",
    "voluntary_cs",
    "involuntary_cs",
    "check_ms",
    "leaks",
)


def variants():
    yield "plain", "plain", "", ""
    yield "plain_exit", "plain", "", ""
    yield "asan", "asan", "detect_leaks=0", ""
    yield "asan_exit", "asan", "detect_leaks=0", ""
    for option in (
        "malloc_context_size=0",
        "quarantine_size_mb=0",
        "fast_unwind_on_malloc=0",
        "fast_unwind_on_malloc=1",
    ):
        yield option, "asan", f"detect_leaks=0:{option}", ""

    yield "lsan", "asan", "detect_leaks=1", ""
    yield "lsan_exit", "asan", "detect_leaks=1", ""
    yield "no_check", "asan", "detect_leaks=1", "leak_check_at_exit=0"
    yield "explicit", "check", "detect_leaks=1", "leak_check_at_exit=0"
    for root in ("stacks", "registers", "tls", "globals"):
        option = f"use_{root}=0"
        yield option, "check", "detect_leaks=1", f"leak_check_at_exit=0:{option}"


def run_once(binary, args, env, log, output):
    output.seek(0)
    output.truncate()
    redirects = [
        (os.POSIX_SPAWN_DUP2, log.fileno(), 2),
        (os.POSIX_SPAWN_DUP2, output.fileno(), 1),
    ]

    start = perf_counter_ns()
    pid = os.posix_spawn(binary, [binary, *args], env, file_actions=redirects)
    _, status, usage = os.wait4(pid, 0)
    wall_ms = (perf_counter_ns() - start) / 1e6
    if status:
        raise RuntimeError(f"Код завершения {os.waitstatus_to_exitcode(status)}")

    check = ("", "")
    if binary.name == "check":
        output.seek(0)
        elapsed, leaks = output.read().split(b",")
        check = (float(elapsed), int(leaks))

    rss = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    return (
        wall_ms,
        usage.ru_utime * 1000,
        usage.ru_stime * 1000,
        rss,
        usage.ru_minflt,
        usage.ru_majflt,
        usage.ru_nvcsw,
        usage.ru_nivcsw,
        *check,
    )


def benchmark(cxx, out, work, rounds):
    out.mkdir(parents=True)
    env = dict(os.environ)
    for key in ("ASAN_OPTIONS", "LSAN_OPTIONS", "UBSAN_OPTIONS"):
        env.pop(key, None)

    with (out / "compiler.log").open("w") as log:
        for option in ("--version", "-print-resource-dir"):
            subprocess.run([cxx, option], stdout=log, check=True)
        for name in ("plain", "asan", "check"):
            src = SOURCE / ("leak_probe.cpp" if name == "check" else "exit_probe.cpp")
            flags = [] if name == "plain" else ["-fsanitize=address"]
            cmd = [cxx, "-std=c++17", "-O2", *flags, str(src), "-o", str(work / name)]
            print(*cmd, file=log, flush=True)
            result = subprocess.run(cmd, stdout=log, stderr=log)
            if result.returncode:
                if name == "check":
                    continue
                result.check_returncode()
            if sys.platform == "darwin":
                subprocess.run(["otool", "-L", work / name], stdout=log, check=True)

    active = {}
    failed = False
    apple = cxx == "/usr/bin/clang++"
    for name, target, asan, lsan in variants():
        binary = work / target
        args = ["quick"] if name.endswith("_exit") else []
        settings = dict(env, ASAN_OPTIONS=asan, LSAN_OPTIONS=lsan)
        path = out / f"{name}.log"
        with path.open("w") as log:
            print(target, args, asan, lsan, file=log, flush=True)
            if not binary.exists():
                print("Нет интерфейса LSan", file=log)
                failed |= not apple
                continue
            verbose = (
                dict(settings, ASAN_OPTIONS=f"verbosity=1:{asan}") if asan else settings
            )
            cmd = [binary, *args]
            if sys.platform == "darwin":
                cmd = ["/usr/bin/time", "-l", *cmd]
            result = subprocess.run(cmd, env=verbose, stdout=log, stderr=log)
        diagnostics = path.read_text(errors="replace").lower()
        if (
            result.returncode
            or "unrecognized flag" in diagnostics
            or "not supported" in diagnostics
        ):
            print(f"Пропуск {name}, см. {path}")
            failed |= not (
                apple
                and ("detect_leaks=1" in asan or target == "check")
                and "not supported" in diagnostics
            )
            continue
        active[name] = (binary, args, settings)

    rng = random.Random(466)
    samples = {name: [] for name in active}
    with (
        (out / "samples.csv").open("w", newline="") as raw,
        tempfile.TemporaryFile() as output,
    ):
        writer = csv.writer(raw)
        writer.writerow(("round", "variant", *METRICS))
        for index in range(rounds):
            order = list(active)
            rng.shuffle(order)
            for name in order:
                with (out / f"{name}.log").open("a") as log:
                    try:
                        values = run_once(*active[name], log, output)
                    except (RuntimeError, ValueError) as error:
                        print(error, file=log)
                        failed = True
                        continue
                writer.writerow((index, name, *values))
                samples[name].append(values)
            raw.flush()

    with (out / "medians.csv").open("w", newline="") as summary:
        writer = csv.writer(summary)
        writer.writerow(("variant", "count", *METRICS))
        for name, rows in samples.items():
            if rows:
                values = [median(col) if col[0] != "" else "" for col in zip(*rows)]
                writer.writerow((name, len(rows), *values))
                print(f"{name}: {len(rows)}, {values[0]:.3f} мс")
    return int(failed)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        sys.exit(
            benchmark(
                sys.argv[1],
                Path(sys.argv[2]),
                Path(tmp),
                int(sys.argv[3]) if len(sys.argv) > 3 else 10,
            )
        )
