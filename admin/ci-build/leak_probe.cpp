#include <chrono>
#include <cstdio>
#include <sanitizer/lsan_interface.h>
#include <unistd.h>

int
main()
{
    using clock = std::chrono::steady_clock;
    const auto start = clock::now();
    const int leaks = __lsan_do_recoverable_leak_check();
    const auto elapsed =
        std::chrono::duration<double, std::milli>(clock::now() - start);
    std::printf("%.6f,%d\n", elapsed.count(), leaks);
    std::fflush(stdout);
    _exit(0);
}
