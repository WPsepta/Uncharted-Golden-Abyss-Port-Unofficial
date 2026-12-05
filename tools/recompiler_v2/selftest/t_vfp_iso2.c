typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
static u32 f2u(float f) { union { float f; u32 u; } v; v.f = f; return v.u; }
u32 compute(u32 seed) {
    u32 n = 0;
    volatile float x = (float)seed * 0.001f + 2.0f, y = -1.25f, z = 5.5f;
    float r;
    r = z;
    asm volatile("vnmls.f32 %0, %1, %2" : "+t"(r) : "t"(x), "t"(y));
    OUT[1 + n++] = f2u(r);
    r = z;
    asm volatile("vnmla.f32 %0, %1, %2" : "+t"(r) : "t"(x), "t"(y));
    OUT[1 + n++] = f2u(r);
    asm volatile("vnmul.f32 %0, %1, %2" : "=t"(r) : "t"(x), "t"(y));
    OUT[1 + n++] = f2u(r);
    r = z;
    asm volatile("vmla.f32 %0, %1, %2" : "+t"(r) : "t"(x), "t"(y));
    OUT[1 + n++] = f2u(r);
    r = z;
    asm volatile("vmls.f32 %0, %1, %2" : "+t"(r) : "t"(x), "t"(y));
    OUT[1 + n++] = f2u(r);
    OUT[0] = n;
    return n;
}
