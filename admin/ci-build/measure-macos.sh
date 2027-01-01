#!/bin/bash
# Run from the workspace with one fresh build directory per compiler mode.
set -euo pipefail
: "${PROJECT_SRCDIR:?}" "${PREFIX:?}" "${CXX:?}"
mode=$1
out="$PWD/reports/$mode"
mkdir -p "$out" "build-$mode"
cd "build-$mode"
export PATH="$PREFIX/bin:$PATH" PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig"
export KYUA_STOREDIR="$PROJECT_SRCDIR/store"
ci="$PROJECT_SRCDIR/admin/ci-build"
programs=(model/context_test utils/text/exceptions_test utils/process/child_test)
case "$mode" in
    plain) flags=() ;;
    full) flags=(--enable-asan --enable-lsan --enable-ubsan) ;;
    asan) flags=(--enable-asan) ;;
    ubsan) flags=(--enable-ubsan) ;;
    *) exit 2 ;;
esac

"$PROJECT_SRCDIR/configure" --enable-atf --enable-developer --prefix="$PREFIX" \
    --disable-dependency-tracking ${flags[@]+"${flags[@]}"} > "$out/configure.log" 2>&1 ||
    { cp config.log "$out"; exit 1; }
make -j3 V=1 kyua "${programs[@]}" utils/process/helpers > "$out/build.log" 2>&1 ||
    { tail -50 "$out/build.log"; exit 1; }
read -ra san <<< "$(sed -n 's/^pc_cxxflags = //p' Makefile)"
"$CXX" -O2 ${san[@]+"${san[@]}"} "$ci/exit_probe.cpp" -o probe
if command -v otool >/dev/null; then
    otool -L ./kyua ./probe "${programs[@]}" > "$out/libraries.txt"
else
    ldd ./kyua ./probe "${programs[@]}" > "$out/libraries.txt"
fi

echo "syntax(2)" > Kyuafile
for program in "${programs[@]}"; do
    dir=${program%/*}
    printf 'include("%s/Kyuafile")\n' "$dir" >> Kyuafile
    printf 'syntax(2)\ntest_suite("kyua")\natf_test_program{name="%s"}\n' \
        "${program##*/}" > "$dir/Kyuafile"
done

export LSAN_OPTIONS="suppressions=$ci/lsan-macos.supp:print_suppressions=0"
export UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1:report_error_type=1
export ASAN_OPTIONS=allocator_may_return_null=1:detect_leaks=0
failed=0
measure() {
    local name=$1 jobs=${2:-4} file="$out/$1"
    echo "$mode $name $jobs $ASAN_OPTIONS $LSAN_OPTIONS $UBSAN_OPTIONS" | tee "$file.options"
    printf 'syntax(2)\nparallelism = %s\n' "$jobs" > config.lua
    for _ in {1..10}; do
        { time ./probe; } 2>> "$file.return.time"
        { time ./probe quick; } 2>> "$file.exit.time"
    done
    { time ./kyua --logfile="$file.kyua.log" --config=config.lua test --kyuafile=Kyuafile \
        --build-root=. --results-file="$file.db" "${programs[@]}"; } \
        > "$file.log" 2>&1 || failed=1
    if [[ -s "$file.db" ]]; then
        python3 "$ci/summarize-macos.py" "$file.db" || failed=1
    else
        failed=1
    fi
    tail -8 "$file.log"
}

TIMEFORMAT='%3R %3U %3S'
if [[ $mode == full ]]; then
    export ASAN_OPTIONS=allocator_may_return_null=1:detect_leaks=1
fi
measure default
case "$mode" in
    plain) measure serial 1 ;;
    full)
        measure serial 1
        LSAN_OPTIONS="$LSAN_OPTIONS:leak_check_at_exit=0" measure no_exit_check
        ASAN_OPTIONS="$ASAN_OPTIONS:symbolize=0" measure no_symbols
        ASAN_OPTIONS=allocator_may_return_null=1:detect_leaks=0 measure no_leaks
        measure repeat
        ;;
    asan)
        ASAN_OPTIONS="$ASAN_OPTIONS:detect_stack_use_after_return=0" measure stack_off
        ASAN_OPTIONS="$ASAN_OPTIONS:detect_stack_use_after_return=1" measure stack_on
        ;;
    ubsan)
        UBSAN_OPTIONS=print_stacktrace=0:halt_on_error=1:report_error_type=1 measure no_trace
        ;;
esac
exit "$failed"
