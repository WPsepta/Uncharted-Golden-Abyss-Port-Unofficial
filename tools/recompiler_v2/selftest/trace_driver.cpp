// trace_driver.cpp — dump per-block CPU state (one line per instruction) so a
// Python script can diff it against `qemu-arm -one-insn-per-tb -d cpu`.
#include "recomp.h"
#include <cstdio>
#include <cstdint>

int main(int argc, char** argv) {
    const char* elf = argc > 1 ? argv[1] : "guest.elf";
    rc::Cpu cpu{};
    if (!rc::rc_boot(cpu)) return 1;
    if (!rc::rc_load_elf_data(cpu, elf)) return 2;
    cpu.max_blocks = 50000000ull;
    while (cpu.running) {
        std::printf("R15=%08x R00=%08x R01=%08x R02=%08x R03=%08x R04=%08x R05=%08x "
                    "R06=%08x R07=%08x R08=%08x R09=%08x R11=%08x R12=%08x R13=%08x "
                    "R14=%08x PSR=%08x\n",
                    cpu.next_pc, cpu.r[0], cpu.r[1], cpu.r[2], cpu.r[3], cpu.r[4],
                    cpu.r[5], cpu.r[6], cpu.r[7], cpu.r[8], cpu.r[9], cpu.r[11],
                    cpu.r[12], cpu.r[13], cpu.r[14], cpu.cpsr);
        if (!cpu.step_block()) break;
    }
    rc::rc_shutdown(cpu);
    return 0;
}
