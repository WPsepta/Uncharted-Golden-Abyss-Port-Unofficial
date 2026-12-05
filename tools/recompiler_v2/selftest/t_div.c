typedef unsigned int u32;
u32 compute(u32 seed) {
    int s = (int)(seed ^ 0x80000000u);
    int q = (s / 7) + (s % 7);
    u32 d = (u32)q;
    d += seed / 251u;
    d ^= seed % 251u;
    return d;
}
