typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
u32 compute(u32 seed) {
    u32 n = 0;
    volatile float a = (float)seed * 0.001f + 1.0f, b = 2.5f, c = -1.25f;
    volatile float r;
    r = a + b * c;  OUT[1 + n++] = *(u32 *)&r;
    r = a - b * c;  OUT[1 + n++] = *(u32 *)&r;
    r = -(b * c) + a; OUT[1 + n++] = *(u32 *)&r;
    r = -(b * c) - a; OUT[1 + n++] = *(u32 *)&r;
    r = -(b * c);   OUT[1 + n++] = *(u32 *)&r;
    r = __builtin_sqrtf(a > 0 ? a : -a); OUT[1 + n++] = *(u32 *)&r;
    OUT[0] = n;
    return n;
}
