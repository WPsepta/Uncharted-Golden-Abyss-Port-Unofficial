typedef unsigned int u32;
u32 compute(u32 seed) {
    union { u32 u; float f; } a, b, r;
    a.u = seed; b.u = seed ^ 0x3f800000u;
    r.f = a.f * b.f + 1.5f;
    if (r.f > 100.0f) r.f = r.f / 3.0f;
    return r.u;
}
