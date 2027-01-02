#include <sys/resource.h>

#include <chrono>
#include <cstdio>
#ifdef __APPLE__
#include <mach/mach.h>
#endif

static int
walk()
{
    int regions = 0;
#ifdef __APPLE__
    // Match the depth and info flavor in Darwin LSan.
    vm_address_t address = 0;
    for (;;) {
        vm_size_t size = 0;
        unsigned depth = 1;
        struct vm_region_submap_info_64 info{};
        mach_msg_type_number_t count = VM_REGION_SUBMAP_INFO_COUNT_64;
        const auto result = vm_region_recurse_64(
            mach_task_self(), &address, &size, &depth,
            reinterpret_cast<vm_region_info_t>(&info), &count);
        if (result == KERN_INVALID_ADDRESS)
            break;
        if (result != KERN_SUCCESS || address + size <= address)
            return -1;
        address += size;
        ++regions;
    }
#else
    FILE* maps = std::fopen("/proc/self/maps", "r");
    if (!maps)
        return -1;
    for (int c; (c = std::getc(maps)) != EOF;)
        if (c == '\n')
            ++regions;
    if (std::ferror(maps))
        regions = -1;
    std::fclose(maps);
#endif
    return regions;
}

static long long
micros(timeval t)
{
    return t.tv_sec * 1000000LL + t.tv_usec;
}

int
main()
{
    using clock = std::chrono::steady_clock;
    std::puts("round,regions,wall_ms,user_us,sys_us,ns_per_region");
    for (int i = 0; i < 10; ++i) {
        rusage before{}, after{};
        if (getrusage(RUSAGE_SELF, &before))
            return 2;
        const auto start = clock::now();
        const int regions = walk();
        const auto elapsed =
            std::chrono::duration<double, std::milli>(clock::now() - start);
        if (regions <= 0 || getrusage(RUSAGE_SELF, &after))
            return 1;
        std::printf("%d,%d,%.6f,%lld,%lld,%.3f\n", i, regions, elapsed.count(),
                    micros(after.ru_utime) - micros(before.ru_utime),
                    micros(after.ru_stime) - micros(before.ru_stime),
                    elapsed.count() * 1e6 / regions);
        std::fflush(stdout);
    }
}
