// Test double for the stock DPI calls. Count writes even when the bytes repeat.
#include "Vmemory_test__Dpi.h"
#include <cstdint>
#include <cstdlib>
#include <cstring>

static uint8_t data[512];
static int wide, narrow;

extern "C" int count_writes(int bytes) { return bytes == 64 ? wide : narrow; }

extern "C" void tb_memory_read(long long addr, int len, const svOpenArrayHandle buf) {
    if (addr < 0 || addr + len > 512 || addr % len) std::abort();
    std::memcpy(svGetArrayPtr(buf), data + addr, len);
}

extern "C" void tb_memory_write(long long addr, int len, const svOpenArrayHandle buf,
                                const svOpenArrayHandle mask) {
    if (addr < 0 || addr + len > 512 || addr % len) std::abort();
    auto *bytes = static_cast<const uint8_t *>(svGetArrayPtr(buf));
    auto *strobes = static_cast<const uint8_t *>(svGetArrayPtr(mask));
    for (int i = 0; i < len; ++i)
        if (strobes[i]) data[addr + i] = bytes[i];
    if (len == 64) ++wide;
    else ++narrow;
}
