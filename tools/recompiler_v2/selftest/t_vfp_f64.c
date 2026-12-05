typedef unsigned int u32;
typedef unsigned long long u64;
#define OUT ((volatile u32 *)0x81020000u)
static u32 lo(u64 v) { return (u32)v; }
static u32 hi(u64 v) { return (u32)(v >> 32); }
static u64 d2u(double d) { union { double d; u64 u; } v; v.d = d; return v.u; }
static double u2d(u32 a, u32 b) { union { double d; u64 u; } v; v.u = ((u64)b << 32) | a; return v.d; }
u32 compute(u32 seed) {
    u32 n = 0;
    double a = u2d(seed, 0x3fd00000u);
    double b = u2d(seed ^ 0x11111111u, 0x40040000u);
    u64 r;
    r = d2u(a + b); OUT[1 + n++] = lo(r); OUT[1 + n++] = hi(r);
    r = d2u(a * b); OUT[1 + n++] = lo(r); OUT[1 + n++] = hi(r);
    r = d2u(a / b); OUT[1 + n++] = lo(r); OUT[1 + n++] = hi(r);
    r = d2u((double)(a > b)); OUT[1 + n++] = lo(r);
    OUT[0] = n;
    return n;
}
