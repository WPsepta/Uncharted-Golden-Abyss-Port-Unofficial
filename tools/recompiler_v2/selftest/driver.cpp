#include "recomp.h"
#include <cstdio>
#include <cstdint>
int main(int argc, char** argv) {
    const char* elf = argc > 1 ? argv[1] : "guest.elf";
    rc::Cpu cpu{};
    if (!rc::rc_boot(cpu)) { std::fprintf(stderr, "boot failed\n"); return 1; }
    if (!rc::rc_load_elf_data(cpu, elf)) { std::fprintf(stderr, "load failed\n"); return 2; }
    cpu.max_blocks = 50000000ull;
    cpu.run();
    uint32_t got = cpu.read32(0x81030000u);
    std::printf("blocks=%llu faulted=%d stopped_pc=0x%08x result=0x%08x\n",
                (unsigned long long)cpu.blocks_run, cpu.faulted ? 1 : 0, cpu.next_pc, got);
    rc::rc_shutdown(cpu);
    return 0;
}
