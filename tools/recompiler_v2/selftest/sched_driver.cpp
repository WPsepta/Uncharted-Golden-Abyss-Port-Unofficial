// sched_driver.cpp — boot the guest image, run its entry on the scheduler and
// dump the result words left at 0x81020000.
#include "recomp.h"
#include "rc_sched.h"
#include <cstdio>
#include <cstdint>
int main(int argc, char** argv) {
    rc::Cpu cpu{};
    if (!rc::rc_boot(cpu)) return 1;
    if (!rc::rc_load_elf_data(cpu, argv[1])) return 2;
    rc::rc_sched_boot(cpu.mem, cpu.mem_size);
    rc::rc_sched_run_main(rc::rc_entry_pc | rc::rc_entry_thumb, 0);
    rc::rc_sched_join_all();
    uint32_t n = cpu.read32(0x81020000u);
    for (uint32_t i = 0; i <= n && i < 64; ++i)
        std::printf("%08x\n", cpu.read32(0x81020000u + i * 4u));
    rc::rc_sched_shutdown();
    rc::rc_shutdown(cpu);
    return 0;
}
