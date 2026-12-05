typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
u32 compute(u32 seed) {
    volatile float x = (float)seed * 0.001f + 2.0f, y = -1.25f, z = 5.5f;
    volatile float r = -(x * y) - z;
    OUT[1] = *(u32 *)&r; OUT[0] = 1; return 1;
}
