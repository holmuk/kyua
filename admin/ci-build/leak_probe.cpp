#include <sys/resource.h>

#include <chrono>
#include <cstdio>
#include <sanitizer/lsan_interface.h>
#include <unistd.h>

static long long
micros(timeval t)
{
    return t.tv_sec * 1000000LL + t.tv_usec;
}

int
main(int argc, char**)
{
    using clock = std::chrono::steady_clock;
    const auto deadline = clock::now() + std::chrono::seconds(30);
    const bool profile = argc > 1;
    if (!profile)
        std::puts("check,wall_ms,user_us,sys_us,leaks");
    for (int i = 0; profile ? clock::now() < deadline : i < 10; ++i) {
        if (profile) {
            if (__lsan_do_recoverable_leak_check())
                _exit(1);
            continue;
        }
        rusage before{}, after{};
        if (getrusage(RUSAGE_SELF, &before))
            return 2;
        const auto start = clock::now();
        const int leaks = __lsan_do_recoverable_leak_check();
        const auto elapsed =
            std::chrono::duration<double, std::milli>(clock::now() - start);
        if (getrusage(RUSAGE_SELF, &after))
            return 2;
        std::printf("%d,%.6f,%lld,%lld,%d\n", i, elapsed.count(),
                    micros(after.ru_utime) - micros(before.ru_utime),
                    micros(after.ru_stime) - micros(before.ru_stime), leaks);
        std::fflush(stdout);
        if (leaks)
            return 1;
    }
    _exit(0);
}
