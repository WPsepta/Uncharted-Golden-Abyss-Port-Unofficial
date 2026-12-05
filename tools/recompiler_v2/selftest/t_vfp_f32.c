typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
static u32 f2u(float f) { union { float f; u32 u; } v; v.f = f; return v.u; }
static float u2f(u32 u) { union { float f; u32 u; } v; v.u = u; return v.f; }
u32 compute(u32 seed) {
    u32 n = 0;
    float a = u2f(seed);
    float b = u2f(seed ^ 0x40800000u);
    OUT[1 + n++] = f2u(a + b);
    OUT[1 + n++] = f2u(a - b);
    OUT[1 + n++] = f2u(a * b);
    OUT[1 + n++] = f2u(a / b);
    OUT[1 + n++] = f2u(a * b + 1.5f);
    OUT[1 + n++] = f2u(a * b - 2.25f);
    OUT[1 + n++] = (a < b) ? 0x11111111u : 0x22222222u;
    OUT[1 + n++] = (a == b) ? 0x33333333u : 0x44444444u;
    OUT[1 + n++] = (u32)(a * 100.0f);
    OUT[1 + n++] = f2u((float)(int)(a * 1000.0f));
    OUT[0] = n;
    return n;
}
