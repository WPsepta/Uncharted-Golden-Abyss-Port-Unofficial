typedef unsigned int u32;
extern u32 compute(u32);
volatile u32 *const RESULT = (volatile u32 *)0x81030000u;
void _start(void) { *RESULT = compute(0x1234u); }
