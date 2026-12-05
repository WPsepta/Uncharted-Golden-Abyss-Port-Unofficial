typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
u32 compute(u32 seed) {
    u32 n = 0;
    volatile float x = (float)seed * 0.001f + 2.0f, y = -1.25f, z = 5.5f;
    volatile float r;
    r = -(x * y) + z; OUT[1 + n++] = *(u32 *)&r;
    r = -(x * y) - z; OUT[1 + n++] = *(u32 *)&r;
    r = -(x * y);     OUT[1 + n++] = *(u32 *)&r;
    r = x + y * z;    OUT[1 + n++] = *(u32 *)&r;
    r = x - y * z;    OUT[1 + n++] = *(u32 *)&r;
    OUT[0] = n;
    return n;
}
