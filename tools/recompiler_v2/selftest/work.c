typedef unsigned int u32;
typedef unsigned char u8;
typedef unsigned short u16;

static u32 rotl(u32 v, u32 n) { return (v << n) | (v >> (32u - n)); }

u32 compute(u32 seed) {
    u32 a = seed, b = 0x9e3779b9u, c = 0xdeadbeefu, d = 0u;
    for (u32 i = 0; i < 37u; i++) {
        a = a + (b ^ (c >> 3));
        b = b * 0x01000193u + i;
        c = rotl(c, (i & 15u) + 1u) ^ a;
        d += (a >> 7) ^ (b << 5);
        if ((i & 1u) == 0u) d ^= 0x55555555u; else d += 0x01234567u;
    }
    if (a > b) d ^= a; else d ^= b;
    if (c == 0u) d = 0xffffffffu; else d += c;

    switch (d & 7u) {
      case 0: d += 3u; break;
      case 1: d += 9u; break;
      case 2: d *= 3u; break;
      case 3: d ^= 0xdeadc0deu; break;
      case 4: d -= 7u; break;
      case 5: d |= 0x8000u; break;
      case 6: d &= 0x0f0f0f0fu; break;
      default: d = ~d; break;
    }

    u32 div = (b % 251u) + 1u;
    d += (a / div) + (a % div);

    int s = (int)(d ^ 0x80000000u);
    int q = (s / 7) + (s % 7);
    d ^= (u32)q;

    u8 buf[64];
    for (u32 i = 0; i < 64u; i++) buf[i] = (u8)(a + i * 7u);
    u32 sum = 0u;
    for (u32 i = 0; i < 64u; i++) sum += buf[i] ^ (u8)(b >> (i & 15u));

    u16 h[16];
    for (u32 i = 0; i < 16u; i++) h[i] = (u16)(sum + i * 0x101u);
    for (u32 i = 0; i < 16u; i++) { sum += h[i]; h[i] ^= (u16)(d >> (i & 7u)); sum ^= h[i]; }

    unsigned long long w = ((unsigned long long)a << 32) | b;
    w = w * 0x5851f42d4c957f2dULL + 0x14057b7ef767814fULL;
    d ^= (u32)(w >> 32) ^ (u32)w;
    return d + sum;
}
