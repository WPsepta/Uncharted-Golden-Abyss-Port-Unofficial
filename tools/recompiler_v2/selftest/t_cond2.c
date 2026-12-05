typedef unsigned int u32;
u32 compute(u32 seed) {
    u32 d = 0;
    for (u32 i = 0; i < 50; i++) { if ((i & 1u) == 0u) d ^= (seed + i); else d += (seed * i); }
    return d;
}
