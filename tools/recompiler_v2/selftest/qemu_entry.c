typedef unsigned int u32;
extern u32 compute(u32);
u32 out_buf;
void _start(void) {
    out_buf = compute(0x1234u);
    register u32 r0 asm("r0") = 1;
    register u32 r1 asm("r1") = (u32)&out_buf;
    register u32 r2 asm("r2") = 4;
    register u32 r7 asm("r7") = 4;
    asm volatile("svc 0" : : "r"(r0), "r"(r1), "r"(r2), "r"(r7) : "memory");
    register u32 e0 asm("r0") = 0;
    register u32 e7 asm("r7") = 1;
    asm volatile("svc 0" : : "r"(e0), "r"(e7) : "memory");
}
