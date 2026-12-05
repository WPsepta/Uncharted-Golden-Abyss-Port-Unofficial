typedef unsigned int u32;
u32 compute(u32 seed) {
    u32 acc = 0;
    for (u32 i = 0; i < 100; i++) acc = acc * 31u + (seed ^ i);
    return acc;
}
