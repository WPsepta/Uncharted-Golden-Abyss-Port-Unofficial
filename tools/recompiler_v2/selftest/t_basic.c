typedef unsigned int u32;
u32 compute(u32 seed) {
    u32 a = seed;
    a = a + 0x12345678u;
    a = a ^ 0xdeadbeefu;
    a = a * 3u;
    a = a - 17u;
    a = (a << 5) | (a >> 27);
    return a;
}
