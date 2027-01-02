#!/usr/bin/env bash
# Run after benchmark-runtime.py. Keep profiling separate from timing samples.
set -euo pipefail
cd "$1"
mode=$2
mkdir -p "$mode-profile"
out="$PWD/$mode-profile"
unset LSAN_OPTIONS UBSAN_OPTIONS
case "$mode" in
    asan)
        export ASAN_OPTIONS=detect_leaks=0
        # A fresh exec is required to exercise pre-main initialization.
        command=(/bin/bash -ec 'while (( SECONDS < 30 )); do "$1"; done' bash "$PWD/asan")
        ;;
    lsan)
        export ASAN_OPTIONS=detect_leaks=1:leak_check_at_exit=0
        command=("$PWD/check" profile)
        ;;
    *) exit 2 ;;
esac

if [[ $(uname) == Darwin ]]; then
    if [[ $mode == lsan ]]; then
        "${command[@]}" &
        pid=$!
        trap 'kill "$pid" 2>/dev/null || true' EXIT
        sample "$pid" 20 1 -file "$out/sample.txt"
        wait "$pid"
        trap - EXIT
    else
        # Attach-by-PID would miss short-lived children. Record all processes
        # and filter by the asan executable when inspecting the trace.
        xcrun xctrace record --template 'Time Profiler' --all-processes \
            --time-limit 15s --output "$out/startup.trace" --no-prompt &
        recorder=$!
        "${command[@]}"
        wait "$recorder"
        xcrun xctrace export --input "$out/startup.trace" --toc > "$out/toc.xml"
        xcrun xctrace export --input "$out/startup.trace" \
            --xpath '/trace-toc/run[@number="1"]/data/table[@schema="time-profile"]' \
            > "$out/stacks.xml"
        test -s "$out/stacks.xml"
    fi
else
    perf=${PERF:-perf}
    "$perf" record -e cpu-clock -F 199 --call-graph dwarf,8192 \
        -o "$out/perf.data" -- "${command[@]}"
    "$perf" report -i "$out/perf.data" --stdio --children --percent-limit 0.1 \
        > "$out/callgraph.txt"
    "$perf" script -i "$out/perf.data" > "$out/stacks.txt"
    test -s "$out/stacks.txt"
fi
