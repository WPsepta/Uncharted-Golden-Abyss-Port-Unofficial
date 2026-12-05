typedef unsigned int u32; typedef unsigned long long u64;
u32 compute(u32 seed) {
    u64 w = ((u64)seed << 32) | (seed ^ 0x9e3779b9u);
    w = w * 0x5851f42d4c957f2dULL + 0x14057b7ef767814fULL;
    u32 a = (u32)(w >> 32) ^ (u32)w;
    u64 z = (u64)seed * 0x9e3779b97f4a7c15ULL;
    return a ^ (u32)(z >> 29);
}
