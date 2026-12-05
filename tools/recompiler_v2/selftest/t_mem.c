typedef unsigned int u32; typedef unsigned char u8; typedef unsigned short u16;
u32 compute(u32 seed) {
    u8 b[64]; u16 h[16];
    for (u32 i = 0; i < 64; i++) b[i] = (u8)(seed + i * 7u);
    u32 s = 0;
    for (u32 i = 0; i < 64; i++) s += b[i] ^ (u8)(seed >> (i & 7u));
    for (u32 i = 0; i < 16; i++) h[i] = (u16)(s + i * 0x101u);
    for (u32 i = 0; i < 16; i++) { s += h[i]; h[i] ^= (u16)(seed >> (i & 7u)); s ^= h[i]; }
    return s;
}
