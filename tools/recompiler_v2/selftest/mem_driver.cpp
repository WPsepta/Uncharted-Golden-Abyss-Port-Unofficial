// mem_driver.cpp — run the recompiled guest and dump the result words the
// guest left at 0x81020000 (same layout qemu writes to stdout).
#include "recomp.h"
#include <cstdio>
#include <cstdint>
int main(int argc, char** argv) {
    rc::Cpu cpu{};
    if (!rc::rc_boot(cpu)) return 1;
    if (!rc::rc_load_elf_data(cpu, argv[1])) return 2;
    cpu.max_blocks = 50000000ull;
    cpu.run();
    uint32_t n = cpu.read32(0x81020000u);
    for (uint32_t i = 0; i <= n && i < 4096; ++i)
        std::printf("%08x\n", cpu.read32(0x81020000u + i * 4u));
    rc::rc_shutdown(cpu);
    return 0;
}
